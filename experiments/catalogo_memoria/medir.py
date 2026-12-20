"""Mede a memória anônima (`RssAnon`) de cada etapa de `raio-x catalogo importar` (#184).

Roda a CLI real (`raio_x.catalogo.comandos.executar`) sobre entradas sintéticas e anota,
por etapa (`leitura_rfb`, `leitura_osm`, `publicacao`), a memória antes, o pico durante e
depois da etapa. Nenhum dado real: as entradas vêm de `sintetico.py`.

```
python experiments/catalogo_memoria/medir.py comparar --pasta /tmp/m184 \
    --rfb-recorte 200000 --rfb-fora 800000 --osm-pontos 5000 --osm-fora 100000
```

`comparar` mede a entrada simples e a dobrada (o dobro de linhas e de objetos de fora, com
o mesmo recorte), cada uma num processo novo, e imprime o pico de cada etapa nas duas.
`--recorte-dobrado` dobra também o recorte. O processo mede a si mesmo e para se a memória
disponível do servidor cair abaixo de 1 GiB (`--minimo-disponivel-mib`).

Nada que já exista é apagado nem sobrescrito: `--pasta` tem de não existir ou estar vazia
(senão a execução é recusada com saída 2, antes de qualquer efeito), e as pastas `simples`
e `dobrada` são criadas por ela. `--osm-relacoes-externas` acrescenta relações da lista
inteiramente fora da caixa, com ids de via espalhados por todo o espaço de ids do OSM real
(dobra na entrada dobrada, como o resto do que está de fora).
"""

from __future__ import annotations

import argparse
import contextlib
import gc
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

MIB = 1024 * 1024
ETAPAS = ("leitura_rfb", "leitura_osm", "publicacao")
SAIDA_ABORTADO = 75
SAIDA_RECUSADA = 2


def _campo_kib(arquivo: str, campo: str) -> int:
    with open(arquivo, encoding="ascii") as aberto:  # noqa: PTH123
        for linha in aberto:
            if linha.startswith(campo + ":"):
                return int(linha.split()[1])
    return 0


def rss_anonimo_mib() -> float:
    return _campo_kib("/proc/self/status", "RssAnon") / 1024


def rss_total_mib() -> float:
    return _campo_kib("/proc/self/status", "VmRSS") / 1024


def disponivel_mib() -> float:
    return _campo_kib("/proc/meminfo", "MemAvailable") / 1024


class Vigia:
    """Amostra a memória em outra thread e guarda o pico da etapa em curso."""

    def __init__(self, minimo_disponivel_mib: float, intervalo: float = 0.02) -> None:
        self.minimo = minimo_disponivel_mib
        self.intervalo = intervalo
        self.etapa: str | None = None
        self.picos: dict[str, dict[str, float]] = {}
        self.menor_disponivel = disponivel_mib()
        self._parar = threading.Event()
        self._fio = threading.Thread(target=self._rodar, daemon=True)

    def iniciar(self) -> None:
        self._fio.start()

    def parar(self) -> None:
        self._parar.set()
        self._fio.join()

    def _rodar(self) -> None:
        while not self._parar.wait(self.intervalo):
            anonima, total, livre = (
                rss_anonimo_mib(),
                rss_total_mib(),
                disponivel_mib(),
            )
            self.menor_disponivel = min(self.menor_disponivel, livre)
            if livre < self.minimo:
                sys.stderr.write(
                    f"PARADO: MemAvailable {livre:.0f} MiB < {self.minimo:.0f} MiB "
                    f"(RssAnon {anonima:.0f} MiB, etapa {self.etapa})\n"
                )
                sys.stderr.flush()
                os._exit(SAIDA_ABORTADO)
            if self.etapa is not None:
                pico = self.picos[self.etapa]
                pico["pico_anonima_mib"] = max(pico["pico_anonima_mib"], anonima)
                pico["pico_total_mib"] = max(pico["pico_total_mib"], total)

    @contextlib.contextmanager
    def medir(self, nome: str) -> Iterator[None]:
        gc.collect()
        antes = rss_anonimo_mib()
        self.picos[nome] = {
            "antes_mib": antes,
            "pico_anonima_mib": antes,
            "pico_total_mib": rss_total_mib(),
        }
        inicio = time.perf_counter()
        self.etapa = nome
        try:
            yield
        finally:
            self.etapa = None
            self.picos[nome]["duracao_s"] = time.perf_counter() - inicio
            self.picos[nome]["depois_mib"] = rss_anonimo_mib()
            gc.collect()
            self.picos[nome]["depois_gc_mib"] = rss_anonimo_mib()


def _instrumentar(vigia: Vigia) -> None:
    """Faz a `Metrica` da CLI abrir uma medição em cada etapa que ela cronometra."""
    from raio_x.catalogo import comandos

    original = comandos.Metrica.etapa

    @contextlib.contextmanager
    def etapa(self: Any, nome: str) -> Iterator[None]:
        if nome not in ETAPAS:
            with original(self, nome):
                yield
            return
        with vigia.medir(nome), original(self, nome):
            yield

    comandos.Metrica.etapa = etapa


def rodar(args: argparse.Namespace) -> int:
    from raio_x.catalogo.comandos import executar

    pasta = Path(args.pasta)
    destino = Path(args.saida)
    for existente in (destino, pasta / "catalogo"):
        if existente.exists() or existente.is_symlink():
            return _recusar(f"{existente} já existe; `rodar` não sobrescreve.")
    vigia = Vigia(args.minimo_disponivel_mib)
    _instrumentar(vigia)
    raiz = pasta / "catalogo"
    argv = [
        "importar",
        "--raiz",
        str(raiz),
        "--rfb",
        str(pasta / "rfb"),
        "--osm",
        str(pasta / "extrato.osm"),
        "--versao-rfb",
        "2026-11",
        "--versao-osm",
        "2026-12-01",
    ]
    inicio_anonima = rss_anonimo_mib()
    vigia.iniciar()
    inicio = time.perf_counter()
    try:
        saida = executar(argv)
    finally:
        vigia.parar()
    resultado = {
        "saida": saida,
        "inicio_anonima_mib": inicio_anonima,
        "fim_anonima_mib": rss_anonimo_mib(),
        "duracao_s": time.perf_counter() - inicio,
        "menor_disponivel_mib": vigia.menor_disponivel,
        "etapas": vigia.picos,
    }
    destino.write_text(
        json.dumps(resultado, indent=1, sort_keys=True), encoding="utf-8"
    )
    return saida


def _recusar(motivo: str) -> int:
    sys.stderr.write(f"recusado: {motivo}\n")
    return SAIDA_RECUSADA


def gerar(args: argparse.Namespace) -> int:
    from catalogo_memoria.sintetico import escrever_osm, escrever_rfb

    pasta = Path(args.pasta)
    for nome in ("rfb", "extrato.osm"):
        if (pasta / nome).exists() or (pasta / nome).is_symlink():
            return _recusar(f"{pasta / nome} já existe; `gerar` não sobrescreve.")
    escrever_rfb(pasta / "rfb", recorte=args.rfb_recorte, fora=args.rfb_fora)
    escrever_osm(
        pasta / "extrato.osm",
        pontos=args.osm_pontos,
        fora=args.osm_fora,
        vias_espalhadas=args.osm_vias_espalhadas,
        relacoes_externas=args.osm_relacoes_externas,
    )
    return 0


def _filho(comando: str, args: argparse.Namespace, pasta: Path, **extra: Any) -> int:
    chamada = [
        sys.executable,
        str(Path(__file__).resolve()),
        comando,
        "--pasta",
        str(pasta),
    ]
    ignorar = {"comando", "pasta", "funcao", "recorte_dobrado", "guardar_entradas"}
    for nome, valor in {**vars(args), **extra}.items():
        if nome in ignorar or (nome == "saida" and comando != "rodar"):
            continue
        chamada += [f"--{nome.replace('_', '-')}", str(valor)]
    raiz = Path(__file__).resolve().parents[2]
    caminho = os.pathsep.join([str(raiz / "src"), str(raiz / "experiments")])
    ambiente = {**os.environ, "PYTHONPATH": caminho}
    return subprocess.run(chamada, check=False, env=ambiente).returncode  # noqa: S603


def _cenario(args: argparse.Namespace, nome: str, fator: int) -> dict[str, Any] | None:
    pasta = Path(args.pasta) / nome
    pasta.mkdir()  # `comparar` já conferiu que `--pasta` está vazia: a pasta é nova
    recorte = args.rfb_recorte * (fator if args.recorte_dobrado else 1)
    fora = (args.rfb_recorte + args.rfb_fora) * fator - recorte
    pontos = args.osm_pontos * (fator if args.recorte_dobrado else 1)
    codigo = _filho(
        "gerar",
        args,
        pasta,
        rfb_recorte=recorte,
        rfb_fora=fora,
        osm_pontos=pontos,
        osm_fora=args.osm_fora * fator,
        osm_relacoes_externas=args.osm_relacoes_externas * fator,
    )
    if codigo != 0:
        return None
    saida = pasta / "medida.json"
    codigo = _filho("rodar", args, pasta, saida=saida)
    if codigo != 0 or not saida.is_file():
        return None
    return {"fator": fator, "recorte": recorte, **json.loads(saida.read_text("utf-8"))}


def _pasta_livre(pasta: Path) -> str | None:
    """Motivo da recusa se `pasta` não pode receber a execução; `None` se pode."""
    if pasta.is_symlink() or (pasta.exists() and not pasta.is_dir()):
        return f"{pasta} existe e não é uma pasta."
    if pasta.is_dir() and any(pasta.iterdir()):
        return f"{pasta} já tem conteúdo; use uma pasta nova ou vazia."
    return None


def comparar(args: argparse.Namespace) -> int:
    pasta = Path(args.pasta)
    motivo = _pasta_livre(pasta)
    if motivo is not None:
        return _recusar(motivo)
    pasta.mkdir(parents=True, exist_ok=True)
    resultados = []
    for nome, fator in (("simples", 1), ("dobrada", 2)):
        medida = _cenario(args, nome, fator)
        if medida is None:
            sys.stderr.write(f"cenário {nome}: sem medida (falha ou parada)\n")
            return 1
        resultados.append(medida)
        if not args.guardar_entradas:
            shutil.rmtree(Path(args.pasta) / nome / "rfb", ignore_errors=True)
            (Path(args.pasta) / nome / "extrato.osm").unlink(missing_ok=True)
    simples, dobrada = resultados
    print(
        json.dumps({"simples": simples, "dobrada": dobrada}, indent=1, sort_keys=True)
    )
    print("\netapa | pico anônimo simples | dobrada | razão | antes | depois (gc)")
    for etapa in ETAPAS:
        a, b = simples["etapas"][etapa], dobrada["etapas"][etapa]
        razao = b["pico_anonima_mib"] / a["pico_anonima_mib"]
        print(
            f"{etapa} | {a['pico_anonima_mib']:.0f} | {b['pico_anonima_mib']:.0f} | "
            f"{razao:.2f} | {a['antes_mib']:.0f}->{b['antes_mib']:.0f} | "
            f"{a['depois_gc_mib']:.0f}->{b['depois_gc_mib']:.0f}"
        )
    return 0


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="comando", required=True)
    for nome, funcao in (("gerar", gerar), ("rodar", rodar), ("comparar", comparar)):
        s = sub.add_parser(nome)
        s.set_defaults(funcao=funcao)
        s.add_argument("--pasta", required=True)
        s.add_argument("--rfb-recorte", type=int, default=20_000)
        s.add_argument("--rfb-fora", type=int, default=80_000)
        s.add_argument("--osm-pontos", type=int, default=1_000)
        s.add_argument("--osm-fora", type=int, default=10_000)
        s.add_argument("--osm-vias-espalhadas", type=int, default=0)
        s.add_argument("--osm-relacoes-externas", type=int, default=0)
        s.add_argument("--minimo-disponivel-mib", type=float, default=1024)
        if nome == "rodar":
            s.add_argument("--saida", required=True)
        if nome == "comparar":
            s.add_argument("--recorte-dobrado", action="store_true")
            s.add_argument("--guardar-entradas", action="store_true")
    return p


if __name__ == "__main__":
    argumentos = _parser().parse_args()
    sys.exit(argumentos.funcao(argumentos))
