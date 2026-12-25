"""CLI do catálogo: importar, reverter, situacao e consultar (#115).

Todos os dados são sintéticos (`catalogo_cli_sintetico`). Pelo executável real
(`python -m raio_x`) rodam só a prova de cada subcomando e uma recusa por tipo, porque
cada subprocesso custa cerca de 2,4 s e o job `python` tem 10 min (L-042). A matriz
completa de recusas roda em processo, por `cli.main`, que é o mesmo caminho.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, fields
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from catalogo_cli_sintetico import (
    SENTINELA,
    VERSAO_OSM,
    VERSAO_RFB,
    argumentos_importar,
    entradas,
    metricas,
)
from catalogo_sintetico import arvore, estabelecimento, ponto_osm

from raio_x import cli
from raio_x.catalogo import abrir, comandos, listar_versoes, publicacao, versao_atual
from raio_x.catalogo.erros import CatalogoIndisponivel, ErroCatalogo, LoteRecusado
from raio_x.catalogo.osm import RelatorioOsm, ler_pontos
from raio_x.catalogo.rfb import ler_recorte_rfb

PREFIXO = "Execução recusada: "


def _rodar(
    capsys: pytest.CaptureFixture[str], *argumentos: str
) -> tuple[int, str, str]:
    codigo = cli.main(["catalogo", *argumentos])
    captura = capsys.readouterr()
    return codigo, captura.out, captura.err


def _foto(raiz: Path) -> dict[str, str]:
    """SHA-256 de cada arquivo, sem as travas de uso: todo leitor cria a sua (`uso/`)."""
    return {c: h for c, h in arvore(raiz).items() if "/uso/" not in f"/{c}"}


def _recusas(stderr: str) -> list[str]:
    return [linha for linha in stderr.splitlines() if linha.startswith(PREFIXO)]


def _processo(
    tmp_path: Path, *argumentos: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 — interpretador do próprio teste, sem shell.
        [sys.executable, "-m", "raio_x", "catalogo", *argumentos],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        cwd=tmp_path,
        env=env,
    )


@pytest.fixture
def publicado(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> dict[str, Path]:
    """Catálogo com uma versão publicada pela própria CLI, mais as entradas usadas."""
    rfb, osm = entradas(tmp_path / "entradas")
    raiz = tmp_path / "catalogo"
    assert cli.main(argumentos_importar(raiz, rfb, osm)) == 0
    capsys.readouterr()
    return {"raiz": raiz, "rfb": rfb, "osm": osm}


# ------------------------------------------- critério 1: cada subcomando, pela CLI real


def test_importar_publica_uma_versao_so_com_as_duas_fontes_pelo_executavel(
    tmp_path: Path,
) -> None:
    rfb, osm = entradas(tmp_path / "entradas")
    raiz = tmp_path / "catalogo"

    proc = _processo(tmp_path, *argumentos_importar(raiz, rfb, osm)[1:])

    assert proc.returncode == 0, proc.stderr
    resultado = json.loads(proc.stdout)
    assert resultado["gravou"] is True
    assert resultado["versao_anterior"] is None
    assert listar_versoes(raiz) == [resultado["versao"]] == [versao_atual(raiz)]
    with abrir(raiz) as catalogo:
        tabelas = catalogo.manifesto["tabelas"]
    assert tabelas["estabelecimento"]["herdada_de"] is None
    assert tabelas["estabelecimento"]["versao_fonte"] == VERSAO_RFB
    assert tabelas["ponto_osm"]["herdada_de"] is None
    assert tabelas["ponto_osm"]["versao_fonte"] == VERSAO_OSM
    assert resultado["linhas"] == {
        "estabelecimento": tabelas["estabelecimento"]["linhas"],
        "ponto_osm": tabelas["ponto_osm"]["linhas"],
    }
    assert "Traceback" not in proc.stderr


def test_situacao_mostra_versao_atual_fontes_e_contagens_pelo_executavel(
    publicado: dict[str, Path], tmp_path: Path
) -> None:
    proc = _processo(tmp_path, "situacao", "--raiz", str(publicado["raiz"]))

    assert proc.returncode == 0, proc.stderr
    situacao = json.loads(proc.stdout)
    assert situacao["versao"] == versao_atual(publicado["raiz"])
    rfb, osm = situacao["tabelas"]["estabelecimento"], situacao["tabelas"]["ponto_osm"]
    assert rfb["fonte"].startswith("Receita Federal")
    assert rfb["versao_fonte"] == VERSAO_RFB
    assert rfb["linhas"] == len(
        ler_recorte_rfb(**_arquivos(publicado["rfb"])).estabelecimentos
    )
    assert osm["licenca"].startswith("ODbL") or "ODbL" in osm["licenca"]
    assert osm["linhas"] == len(ler_pontos(publicado["osm"]))
    assert str(tmp_path) not in proc.stdout


def test_consultar_filtra_pagina_e_devolve_a_mesma_resposta_em_duas_execucoes(
    publicado: dict[str, Path], tmp_path: Path
) -> None:
    comando = (
        "consultar",
        "--raiz",
        str(publicado["raiz"]),
        "--uf",
        "RJ",
        "--limite",
        "2",
    )

    primeira = _processo(tmp_path, *comando)
    segunda = _processo(tmp_path, *comando)

    assert primeira.returncode == segunda.returncode == 0, primeira.stderr
    assert primeira.stdout == segunda.stdout  # critério 3: mesma versão, mesma resposta
    pagina = json.loads(primeira.stdout)
    assert len(pagina["itens"]) == 2
    assert pagina["proximo"] == pagina["itens"][-1]["cnpj"]
    assert pagina["versao"] == versao_atual(publicado["raiz"])


def test_reverter_volta_para_a_versao_anterior_pelo_executavel(
    publicado: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    primeira = versao_atual(publicado["raiz"])
    nova = argumentos_importar(
        publicado["raiz"], publicado["rfb"], publicado["osm"], versao_osm="2026-12-02"
    )
    assert cli.main(nova) == 0
    capsys.readouterr()
    segunda = versao_atual(publicado["raiz"])
    assert segunda != primeira

    proc = _processo(tmp_path, "reverter", "--raiz", str(publicado["raiz"]))

    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == {"versao": primeira, "revertida": segunda}
    assert versao_atual(publicado["raiz"]) == primeira
    assert segunda in listar_versoes(publicado["raiz"])  # nada é apagado


@pytest.mark.parametrize(
    ("argumentos", "trecho"),
    [
        (["situacao", f"--{SENTINELA}", SENTINELA], "uso inválido"),
        (["situacao", "--raiz", "vazio"], "não há versão publicada neste catálogo."),
        (
            ["importar", "--raiz", "c", "--rfb", "sem-rfb", "--osm", "x.osm"]
            + ["--versao-rfb", "1", "--versao-osm", "1"],
            "o extrato do OSM não existe",
        ),
        # Texto numérico acima do limite de dígitos do `int()` do Python (4300): a
        # recusa vem antes da conversão (L-012).
        (
            ["consultar", "--raiz", "vazio", "--limite", "9" * 5000],
            "--limite deve ser um inteiro de 1 a 10000",
        ),
    ],
    ids=["uso", "sem-versao", "entrada", "limite-numerico-enorme"],
)
def test_recusa_pelo_executavel_tem_prefixo_codigo_1_e_nenhum_traceback(
    tmp_path: Path, argumentos: list[str], trecho: str
) -> None:
    proc = _processo(tmp_path, *argumentos)

    assert proc.returncode == 1 and proc.stdout == ""
    recusas = [r for r in proc.stderr.splitlines() if r.startswith(PREFIXO)]
    assert len(recusas) == 1 and trecho in recusas[0]
    assert "Traceback" not in proc.stderr
    assert SENTINELA not in proc.stderr and str(tmp_path) not in proc.stderr
    assert "9" * 12 not in proc.stderr  # o texto numérico recusado não volta
    assert list(tmp_path.iterdir()) == []  # a recusa não cria pasta nem arquivo


def _arquivos(pasta: Path) -> dict[str, Path]:
    return {
        grupo: pasta / f"{grupo}.csv"
        for grupo in (
            "empresas",
            "estabelecimentos",
            "cnaes",
            "municipios",
            "naturezas",
        )
    }


# ------------------------------------------------ importar: uma versão, metrica, efeitos


def test_importar_igual_ao_vigente_nao_grava_outra_versao(
    publicado: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    antes = _foto(publicado["raiz"])

    codigo, saida, _ = _rodar(
        capsys,
        *argumentos_importar(publicado["raiz"], publicado["rfb"], publicado["osm"])[1:],
    )

    assert codigo == 0
    assert json.loads(saida)["gravou"] is False
    assert _foto(publicado["raiz"]) == antes


def test_importar_mostra_so_as_contagens_das_relacoes_do_osm(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from test_catalogo_osm_recorte import (
        DENTRO,
        FORA,
        escrever_com,
        quebrada,
        varias_dentro,
    )

    rfb, _ = entradas(tmp_path / "entradas")
    # 100 relações tocam o recorte e 1 está incompleta (1%, o teto); a incompleta de
    # fora do recorte (e a 401 do extrato base) é ignorada.
    osm = escrever_com(
        tmp_path / "entradas",
        varias_dentro(2000, 98),
        quebrada(1000, "anel_aberto", DENTRO),
        quebrada(1100, "anel_aberto", FORA),
        nome="com-relacoes.osm",
    )

    codigo, saida, erro = _rodar(
        capsys, *argumentos_importar(tmp_path / "catalogo", rfb, osm)[1:]
    )

    assert codigo == 0, erro
    resultado = json.loads(saida)
    assert resultado["relatorio_osm"] == {
        "pontos_com_site": 0,
        "sites_descartados": 0,
        "pontos_com_sites_divergentes": 0,
        "pontos_sem_municipio": resultado["linhas"]["ponto_osm"],
        "relacoes_descartadas_incompletas": 1,
        "relacoes_ignoradas_fora_do_recorte": 2,
    }
    # Só contagens: nada do conteúdo do extrato (nome, etiqueta, id de relação) sai.
    for texto in (saida, erro):
        assert "Livraria" not in texto
        assert "dentist" not in texto
        # O id inteiro, não como pedaço de outro número: a duração de uma etapa (`0.1020`,
        # `1020.5`) pode trazer esses dígitos sem vazar nada do extrato.
        assert not re.search(r"(?<![0-9.])1020(?![0-9]|\.[0-9])", texto)
        assert not re.search(r"(?<![0-9.])1120(?![0-9]|\.[0-9])", texto)


def test_importar_recusa_o_extrato_quando_as_descartadas_passam_do_teto(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from test_catalogo_osm_recorte import DENTRO, escrever_com, quebrada

    rfb, _ = entradas(tmp_path / "entradas")
    osm = escrever_com(
        tmp_path / "entradas",
        quebrada(1000, "anel_aberto", DENTRO),
        nome="cortado.osm",
    )

    codigo, saida, erro = _rodar(
        capsys, *argumentos_importar(tmp_path / "catalogo", rfb, osm)[1:]
    )

    assert codigo == 1 and saida == ""
    assert _recusas(erro) == [
        f"{PREFIXO}Extrato do OSM recusado: geometria_incompleta."
    ]
    assert not (tmp_path / "catalogo").exists()


def test_importar_emite_uma_metrica_com_etapas_e_linhas_lidas_aceitas_e_recusadas(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rfb, osm = entradas(tmp_path / "entradas")
    esperado_rfb = ler_recorte_rfb(**_arquivos(rfb))

    codigo, _, erro = _rodar(
        capsys, *argumentos_importar(tmp_path / "catalogo", rfb, osm)[1:]
    )

    assert codigo == 0
    (metrica,) = metricas(erro)
    assert metrica["comando"] == "importar" and metrica["resultado"] == "ok"
    assert metrica["recusa"] is None
    assert set(metrica["etapas_s"]) == {"leitura_rfb", "leitura_osm", "publicacao"}
    assert all(isinstance(s, float) and s >= 0 for s in metrica["etapas_s"].values())
    assert metrica["linhas"]["rfb"] == {
        "lidas": esperado_rfb.estabelecimentos_lidos,
        "aceitas": len(esperado_rfb.estabelecimentos),
        "recusadas": 0,
        "problemas": 0,
        "recusadas_por_motivo": {},
        "diagnosticos_na_amostra": 0,
    }
    # O leitor do OSM só devolve o que aceita: o total lido fica `null`, nunca estimado.
    assert metrica["linhas"]["osm"] == {
        "lidas": None,
        "aceitas": len(ler_pontos(osm)),
        "recusadas": 0,
        "problemas": 0,
        "recusadas_por_motivo": {},
        "diagnosticos_na_amostra": 0,
    }
    assert esperado_rfb.estabelecimentos_lidos > len(esperado_rfb.estabelecimentos) > 0


def _truncar_estabelecimentos(rfb: Path) -> None:
    arquivo = rfb / "estabelecimentos.csv"
    arquivo.write_bytes(arquivo.read_bytes()[:-40])


def _municipio_desconhecido(rfb: Path) -> None:
    arquivo = rfb / "estabelecimentos.csv"
    texto = arquivo.read_bytes().replace(b'"9001"', b'"0000"')
    arquivo.write_bytes(texto)


@pytest.mark.parametrize(
    ("estragar", "motivo"),
    [
        (_truncar_estabelecimentos, "colunas_inesperadas"),
        (_municipio_desconhecido, "municipio_desconhecido"),
    ],
    ids=["arquivo-truncado", "municipio-fora-da-tabela"],
)
def test_recusa_da_rfb_conta_as_linhas_recusadas_por_motivo(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    estragar: Any,
    motivo: str,
) -> None:
    rfb, osm = entradas(tmp_path / "entradas")
    estragar(rfb)

    codigo, saida, erro = _rodar(
        capsys, *argumentos_importar(tmp_path / "catalogo", rfb, osm)[1:]
    )

    assert (codigo, saida) == (1, "")
    assert len(_recusas(erro)) == 1 and motivo in _recusas(erro)[0]
    (metrica,) = metricas(erro)
    assert metrica["resultado"] == "recusada" and metrica["recusa"] == "lote_recusado"
    por_motivo = metrica["linhas"]["rfb"]["recusadas_por_motivo"]
    assert set(por_motivo) == {motivo} and por_motivo[motivo] >= 1
    # A unidade de cada campo é uma só: problemas somam os motivos; linhas são as recusadas.
    assert metrica["linhas"]["rfb"]["problemas"] == sum(por_motivo.values())
    assert "osm" not in metrica["linhas"]  # nada foi lido do OSM depois da recusa
    assert not (tmp_path / "catalogo").exists()


# ------------------------------------------------------ critério 2: toda recusa, em processo


def _sem_pasta_rfb(base: dict[str, Path]) -> list[str]:
    return [
        "importar",
        *_importar_com(base, rfb=str(base["rfb"].parent / "nao-existe")),
    ]


def _importar_com(base: dict[str, Path], **troca: str) -> list[str]:
    valores = {
        "raiz": str(base["raiz"]),
        "rfb": str(base["rfb"]),
        "osm": str(base["osm"]),
        "versao-rfb": VERSAO_RFB,
        "versao-osm": VERSAO_OSM,
        **{k.replace("_", "-"): v for k, v in troca.items()},
    }
    return [
        parte for chave, valor in valores.items() for parte in (f"--{chave}", valor)
    ]


def _sem_opcao(comando: str, opcao: str) -> Any:
    def montar(base: dict[str, Path]) -> list[str]:
        if comando == "importar":
            argumentos = _importar_com(base)
        else:
            argumentos = ["--raiz", str(base["raiz"])]
        indice = argumentos.index(opcao)
        return [comando, *argumentos[:indice], *argumentos[indice + 2 :]]

    return montar


def _consultar(*extra: str) -> Any:
    return lambda base: ["consultar", "--raiz", str(base["raiz"]), *extra]


def _importar_ajustado(**troca: str) -> Any:
    return lambda base: ["importar", *_importar_com(base, **troca)]


RECUSAS_DE_USO = {
    "sem-subcomando": lambda base: [],
    "subcomando-desconhecido": lambda base: [SENTINELA],
    "opcao-desconhecida": lambda base: ["situacao", f"--{SENTINELA}", SENTINELA],
    "opcao-sem-valor": lambda base: ["situacao", "--raiz"],
    "argumento-solto": lambda base: [
        "situacao",
        "--raiz",
        str(base["raiz"]),
        SENTINELA,
    ],
    "importar-sem-raiz": _sem_opcao("importar", "--raiz"),
    "importar-sem-rfb": _sem_opcao("importar", "--rfb"),
    "importar-sem-osm": _sem_opcao("importar", "--osm"),
    "importar-sem-versao-rfb": _sem_opcao("importar", "--versao-rfb"),
    "importar-sem-versao-osm": _sem_opcao("importar", "--versao-osm"),
    "reverter-sem-raiz": lambda base: ["reverter"],
    "situacao-sem-raiz": lambda base: ["situacao"],
    "consultar-sem-raiz": lambda base: ["consultar"],
    "raiz-vazia": lambda base: ["situacao", "--raiz", " "],
}
RECUSAS_DE_ENTRADA = {
    "pasta-da-rfb-ausente": _sem_pasta_rfb,
    "versao-da-rfb-vazia": _importar_ajustado(versao_rfb=" "),
    "versao-do-osm-vazia": _importar_ajustado(versao_osm=" "),
    "extrato-ausente": _importar_ajustado(osm=f"/nao/existe/{SENTINELA}.osm"),
    "limite-nao-numerico": _consultar("--limite", SENTINELA),
    "limite-zero": _consultar("--limite", "0"),
    "limite-acima-do-maximo": _consultar("--limite", "10001"),
    "limite-negativo": _consultar("--limite", "-3"),
    "limite-numerico-enorme": _consultar("--limite", "9" * 5000),
    "limite-enorme-com-zeros-a-esquerda": _consultar("--limite", "0" * 40 + "9" * 5000),
    "limite-com-4301-digitos": _consultar("--limite", "9" * 4301),
    "limite-com-digitos-nao-ascii": _consultar("--limite", "٣"),
    "limite-com-espaco": _consultar("--limite", " 5"),
    "situacao-fora-do-vocabulario": _consultar("--situacao-cadastral", SENTINELA),
    "tipo-de-negocio-fora-dos-cinco": _consultar("--tipo-negocio", SENTINELA),
    "cnae-fora-do-mapa": _consultar("--cnae", "0000000"),
    "uf-vazia": _consultar("--uf", " "),
    "cursor-invalido": _consultar("--apos", SENTINELA),
}


@pytest.mark.parametrize(
    "montar",
    [*RECUSAS_DE_USO.values(), *RECUSAS_DE_ENTRADA.values()],
    ids=[*RECUSAS_DE_USO, *RECUSAS_DE_ENTRADA],
)
def test_toda_recusa_sai_com_prefixo_codigo_1_sem_traceback_sem_eco_e_sem_caminho(
    publicado: dict[str, Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    montar: Any,
) -> None:
    antes = _foto(tmp_path)

    codigo, saida, erro = _rodar(capsys, *montar(publicado))

    assert codigo == 1 and saida == ""
    assert len(_recusas(erro)) == 1 and not erro.startswith("Traceback")
    assert "Traceback" not in erro and 'File "' not in erro
    assert SENTINELA not in erro and str(tmp_path) not in erro
    assert (
        "9" * 12 not in erro and "٣" not in erro
    )  # o texto numérico recusado não volta
    (metrica,) = metricas(erro)
    assert metrica["resultado"] == "recusada" and metrica["recusa"]
    assert _foto(tmp_path) == antes  # nada foi gravado nem apagado


def test_recusas_de_uso_e_de_entrada_citam_o_motivo_certo(
    publicado: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    esperado = {
        "sem-subcomando": "uso inválido",
        "importar-sem-raiz": "--raiz é obrigatório",
        "importar-sem-versao-osm": "--versao-osm é obrigatório",
        "pasta-da-rfb-ausente": "a pasta da RFB não existe",
        "extrato-ausente": "o extrato do OSM não existe",
        "limite-zero": "--limite deve ser um inteiro de 1 a 10000",
        "situacao-fora-do-vocabulario": "--situacao-cadastral deve ser nula, ativa",
        "tipo-de-negocio-fora-dos-cinco": "`tipo_negocio`",
        "cnae-fora-do-mapa": "CNAE do filtro",
        "uf-vazia": "`uf`",
        "cursor-invalido": "`apos`",
    }
    todas = {**RECUSAS_DE_USO, **RECUSAS_DE_ENTRADA}
    for nome, trecho in esperado.items():
        codigo, _, erro = _rodar(capsys, *todas[nome](publicado))
        assert codigo == 1, nome
        assert trecho in _recusas(erro)[0], nome


def test_pasta_da_rfb_sem_um_grupo_de_arquivos_e_recusada_pelo_nome_do_grupo(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rfb, osm = entradas(tmp_path / "entradas")
    (rfb / "naturezas.csv").unlink()

    codigo, _, erro = _rodar(capsys, *argumentos_importar(tmp_path / "c", rfb, osm)[1:])

    assert codigo == 1
    assert _recusas(erro) == [f"{PREFIXO}a pasta da RFB não traz arquivo de naturezas."]
    assert not (tmp_path / "c").exists()


def test_arquivo_da_rfb_que_e_link_e_recusado_e_o_quadro_de_socios_nao_e_aberto(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rfb, osm = entradas(tmp_path / "entradas")
    (rfb / "socios0.csv").write_bytes(b"\x00 nao deve ser lido")
    (rfb / "empresas-anteriores.csv").write_bytes(b"\x00 fora do padrao de nome")
    (rfb / "LEIAME.txt").write_text("outra extensão", encoding="utf-8")
    alvo = tmp_path / "alvo.csv"
    alvo.write_bytes((rfb / "cnaes.csv").read_bytes())
    (rfb / "cnaes.csv").unlink()
    (rfb / "cnaes.csv").symlink_to(alvo)

    codigo, _, erro = _rodar(capsys, *argumentos_importar(tmp_path / "c", rfb, osm)[1:])

    assert codigo == 1
    assert _recusas(erro) == [
        f"{PREFIXO}arquivo de cnaes da RFB é um link ou não é um arquivo comum."
    ]
    (rfb / "cnaes.csv").unlink()
    alvo.rename(rfb / "cnaes.csv")
    codigo, _, _ = _rodar(capsys, *argumentos_importar(tmp_path / "c", rfb, osm)[1:])
    assert (
        codigo == 0
    )  # `socios0.csv` e o nome fora do padrão são ignorados, não abertos


def test_pasta_da_rfb_aceita_partes_numeradas_e_zip(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import zipfile

    rfb, osm = entradas(tmp_path / "entradas")
    for grupo in ("Empresas0", "Estabelecimentos0", "Cnaes", "Municipios", "Naturezas"):
        origem = rfb / f"{grupo.rstrip('0').lower()}.csv"
        with zipfile.ZipFile(rfb / f"{grupo}.ZIP", "w") as pacote:
            pacote.write(origem, "dados.csv")
        origem.unlink()

    codigo, saida, erro = _rodar(
        capsys, *argumentos_importar(tmp_path / "c", rfb, osm)[1:]
    )

    assert codigo == 0, erro
    assert json.loads(saida)["linhas"]["estabelecimento"] > 0


@pytest.mark.parametrize(
    "estragar",
    ["extrato-ilegivel", "extrato-sem-fronteira", "rfb-truncada"],
)
def test_importar_recusado_preserva_o_catalogo_vigente_byte_a_byte(
    publicado: dict[str, Path],
    capsys: pytest.CaptureFixture[str],
    estragar: str,
) -> None:
    rfb, osm = publicado["rfb"], publicado["osm"]
    if estragar == "extrato-ilegivel":
        osm = osm.with_name("lixo.osm.pbf")
        osm.write_bytes(b"isto nao e um extrato")
    elif estragar == "extrato-sem-fronteira":
        osm = escrever_sem_fronteira(osm.parent)
    else:
        _truncar_estabelecimentos(rfb)
    antes, vigente = _foto(publicado["raiz"]), versao_atual(publicado["raiz"])

    codigo, saida, erro = _rodar(
        capsys,
        *argumentos_importar(publicado["raiz"], rfb, osm, versao_osm="2026-12-09")[1:],
    )

    assert (codigo, saida) == (1, "")
    assert len(_recusas(erro)) == 1
    assert _foto(publicado["raiz"]) == antes
    assert versao_atual(publicado["raiz"]) == vigente


def escrever_sem_fronteira(pasta: Path) -> Path:
    from test_catalogo_osm import escrever

    return escrever(pasta, "sem-fronteira.osm", fronteira=False)


def test_extrato_recusado_conta_o_motivo_na_metrica(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rfb, _ = entradas(tmp_path / "entradas")
    osm = escrever_sem_fronteira(tmp_path)

    codigo, _, erro = _rodar(capsys, *argumentos_importar(tmp_path / "c", rfb, osm)[1:])

    assert codigo == 1
    assert _recusas(erro) == [
        f"{PREFIXO}Extrato do OSM recusado: fronteira_da_uf_ausente."
    ]
    (metrica,) = metricas(erro)
    assert metrica["linhas"]["osm"]["recusadas_por_motivo"] == {
        "fronteira_da_uf_ausente": 1
    }
    # O extrato inteiro é um problema só, sem linha: nenhuma linha recusada.
    osm_recusado = metrica["linhas"]["osm"]
    assert (osm_recusado["problemas"], osm_recusado["recusadas"]) == (1, 0)
    assert set(metrica["etapas_s"]) == {"leitura_rfb", "leitura_osm"}


def test_falha_da_publicacao_nao_mostra_a_causa_nem_caminho(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from raio_x.catalogo.erros import PublicacaoFalhou

    def publicar_falha(*_: Any, **__: Any) -> None:
        raise PublicacaoFalhou(
            "gravacao",
            OSError(f"disco cheio em {tmp_path}/{SENTINELA}"),
            (tmp_path / "resto-a", tmp_path / "resto-b"),
        )

    monkeypatch.setattr(comandos, "publicar", publicar_falha)
    rfb, osm = entradas(tmp_path / "entradas")

    codigo, _, erro = _rodar(capsys, *argumentos_importar(tmp_path / "c", rfb, osm)[1:])

    assert codigo == 1
    assert _recusas(erro) == [
        f"{PREFIXO}a publicação falhou na etapa gravacao; o ATUAL anterior foi "
        "preservado. 2 item(ns) criado(s) por ela não puderam ser removidos."
    ]
    assert SENTINELA not in erro and str(tmp_path) not in erro


@pytest.mark.parametrize(
    ("falha", "motivo", "codigo_da_metrica"),
    [
        (
            ErroCatalogo(f"detalhe interno em /srv/{SENTINELA}"),
            "o catálogo recusou a operação.",
            "catalogo_recusou",
        ),
        (
            OSError(13, f"sem permissão em /srv/{SENTINELA}"),
            "falha de leitura ou escrita ao acessar o catálogo.",
            "erro_de_es",
        ),
        (
            CatalogoIndisponivel(f"sem flock em /srv/{SENTINELA}"),
            "esta plataforma não oferece a trava de arquivo (fcntl.flock) que a escrita exige.",
            "catalogo_indisponivel",
        ),
    ],
    ids=["erro-do-catalogo", "erro-de-es", "sem-flock"],
)
def test_falha_nao_prevista_do_catalogo_vira_recusa_com_texto_fixo(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    falha: Exception,
    motivo: str,
    codigo_da_metrica: str,
) -> None:
    def lancar(*_: Any, **__: Any) -> None:
        raise falha

    monkeypatch.setattr(comandos, "publicar", lancar)
    rfb, osm = entradas(tmp_path / "entradas")

    codigo, saida, erro = _rodar(
        capsys, *argumentos_importar(tmp_path / "c", rfb, osm)[1:]
    )

    assert (codigo, saida) == (1, "")
    assert _recusas(erro) == [f"{PREFIXO}{motivo}"]
    assert SENTINELA not in erro and "/srv" not in erro
    assert metricas(erro)[0]["recusa"] == codigo_da_metrica


def test_erro_de_programacao_nao_vira_recusa_e_a_metrica_diz_que_falhou(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def quebrar(*_: Any, **__: Any) -> None:
        raise RuntimeError("defeito")

    monkeypatch.setattr(comandos, "publicar", quebrar)
    rfb, osm = entradas(tmp_path / "entradas")

    with pytest.raises(RuntimeError):
        cli.main(argumentos_importar(tmp_path / "c", rfb, osm))

    (metrica,) = metricas(capsys.readouterr().err)
    assert (metrica["resultado"], metrica["recusa"]) == ("falhou", "RuntimeError")


def test_raiz_que_e_um_arquivo_e_recusada_sem_mostrar_o_caminho(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rfb, osm = entradas(tmp_path / "entradas")
    raiz = tmp_path / f"arquivo-{SENTINELA}"
    raiz.write_text("não é uma pasta", encoding="utf-8")

    codigo, _, erro = _rodar(capsys, *argumentos_importar(raiz, rfb, osm)[1:])

    assert codigo == 1 and len(_recusas(erro)) == 1
    assert SENTINELA not in erro and str(tmp_path) not in erro
    assert raiz.read_text(encoding="utf-8") == "não é uma pasta"


# ----------------------------------------------- reverter e situacao: efeitos e recusas


def test_reverter_em_processo_aponta_o_atual_para_a_anterior_e_mede_a_etapa(
    publicado: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    primeira = versao_atual(publicado["raiz"])
    nova = argumentos_importar(
        publicado["raiz"], publicado["rfb"], publicado["osm"], versao_osm="2026-12-02"
    )
    assert cli.main(nova) == 0
    segunda = versao_atual(publicado["raiz"])
    capsys.readouterr()

    codigo, saida, erro = _rodar(capsys, "reverter", "--raiz", str(publicado["raiz"]))

    assert codigo == 0
    assert json.loads(saida) == {"versao": primeira, "revertida": segunda}
    assert versao_atual(publicado["raiz"]) == primeira
    (metrica,) = metricas(erro)
    assert metrica["comando"] == "reverter" and set(metrica["etapas_s"]) == {"reversao"}


def test_reverter_sem_anterior_valida_recusa_e_a_vigente_continua_consultavel(
    publicado: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    vigente, antes = versao_atual(publicado["raiz"]), _foto(publicado["raiz"])

    codigo, saida, erro = _rodar(capsys, "reverter", "--raiz", str(publicado["raiz"]))

    assert (codigo, saida) == (1, "")
    assert _recusas(erro) == [
        f"{PREFIXO}não há versão anterior válida para reverter; a vigente continua valendo."
    ]
    assert versao_atual(publicado["raiz"]) == vigente
    assert _foto(publicado["raiz"]) == antes
    assert _rodar(capsys, "situacao", "--raiz", str(publicado["raiz"]))[0] == 0


@pytest.mark.parametrize("comando", ["reverter", "situacao", "consultar"])
def test_catalogo_sem_versao_publicada_e_recusado_sem_criar_nada(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], comando: str
) -> None:
    raiz = tmp_path / "vazio"

    codigo, saida, erro = _rodar(capsys, comando, "--raiz", str(raiz))

    assert (codigo, saida) == (1, "")
    assert _recusas(erro) == [f"{PREFIXO}não há versão publicada neste catálogo."]
    assert not raiz.exists()
    (metrica,) = metricas(erro)
    assert metrica["recusa"] == "sem_versao_atual"


@pytest.mark.parametrize("comando", ["situacao", "consultar"])
def test_versao_adulterada_e_recusada_sem_resultado_parcial(
    publicado: dict[str, Path], capsys: pytest.CaptureFixture[str], comando: str
) -> None:
    versao = publicado["raiz"] / "versoes" / (versao_atual(publicado["raiz"]) or "")
    parquet = sorted(versao.rglob("*.parquet"))[0]
    parquet.write_bytes(parquet.read_bytes() + b"\x00")

    codigo, saida, erro = _rodar(capsys, comando, "--raiz", str(publicado["raiz"]))

    assert (codigo, saida) == (1, "")
    assert _recusas(erro) == [
        f"{PREFIXO}a versão do catálogo não passou na conferência do manifesto."
    ]
    assert str(publicado["raiz"]) not in erro


def test_situacao_traz_versao_anterior_tabelas_e_fontes_em_json_ordenado(
    publicado: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    codigo, saida, erro = _rodar(capsys, "situacao", "--raiz", str(publicado["raiz"]))

    assert codigo == 0
    situacao = json.loads(saida)
    assert list(situacao) == sorted(situacao)
    assert situacao["versao_anterior"] is None
    assert set(situacao["tabelas"]) == {"estabelecimento", "ponto_osm"}
    for tabela in situacao["tabelas"].values():
        assert tabela["linhas"] > 0 and tabela["atribuicao"] and tabela["licenca"]
    (metrica,) = metricas(erro)
    assert metrica["comando"] == "situacao" and set(metrica["etapas_s"]) == {"leitura"}


# ------------------------------------------------------------ consultar: filtros e paginas


def _itens(saida: str) -> list[dict[str, Any]]:
    itens: list[dict[str, Any]] = json.loads(saida)["itens"]
    return itens


def _todos_os_itens(
    raiz: Path, capsys: pytest.CaptureFixture[str]
) -> list[dict[str, Any]]:
    codigo, saida, _ = _rodar(capsys, "consultar", "--raiz", str(raiz))
    assert codigo == 0
    return _itens(saida)


def _pela_biblioteca(raiz: Path, **filtros: str) -> list[dict[str, Any]]:
    """Resposta esperada: a consulta da biblioteca (já testada) com os mesmos filtros."""
    with abrir(raiz) as catalogo:
        pagina = catalogo.estabelecimentos(limite=10_000, **filtros)
    itens: list[dict[str, Any]] = json.loads(
        json.dumps([asdict(i) for i in pagina.itens])
    )
    return itens


def test_consultar_filtra_por_uf_municipio_cnae_tipo_e_situacao(
    publicado: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    raiz = publicado["raiz"]
    todos = _todos_os_itens(raiz, capsys)
    assert len(todos) > 3 and any(e["situacao_cadastral"] == "baixada" for e in todos)
    e = todos[0]
    casos: list[tuple[list[str], dict[str, str]]] = [
        (["--uf", "RJ"], {"uf": "RJ"}),
        (["--uf", "SP"], {"uf": "SP"}),
        (["--municipio", e["municipio_codigo"]], {"municipio_codigo": e["municipio_codigo"]}),
        (["--cnae", e["cnae_principal"]], {"cnae": e["cnae_principal"]}),
        (
            ["--tipo-negocio", e["tipo_negocio_esperado"]],
            {"tipo_negocio": e["tipo_negocio_esperado"]},
        ),
        (
            ["--situacao-cadastral", e["situacao_cadastral"]],
            {"situacao_cadastral": e["situacao_cadastral"]},
        ),
        (["--situacao-cadastral", "baixada"], {"situacao_cadastral": "baixada"}),
        (["--situacao-cadastral", "ativa"], {"situacao_cadastral": "ativa"}),
        (
            [
                "--uf", "RJ",
                "--municipio", e["municipio_codigo"],
                "--tipo-negocio", e["tipo_negocio_esperado"],
                "--situacao-cadastral", e["situacao_cadastral"],
            ],
            {
                "uf": "RJ",
                "municipio_codigo": e["municipio_codigo"],
                "tipo_negocio": e["tipo_negocio_esperado"],
                "situacao_cadastral": e["situacao_cadastral"],
            },
        ),
    ]  # fmt: skip
    achados = []
    for argumentos, filtros in casos:
        codigo, saida, _ = _rodar(capsys, "consultar", "--raiz", str(raiz), *argumentos)
        assert codigo == 0, argumentos
        assert _itens(saida) == _pela_biblioteca(raiz, **filtros), argumentos
        achados.append(len(_itens(saida)))
    # Cada filtro tira linhas ou ao menos devolve algo: o cenário exercita os dois lados.
    assert (
        achados[1] == 0 and 0 < achados[6] < len(todos) and 0 < achados[7] < len(todos)
    )
    assert 0 < achados[2] < len(todos) and achados[0] == len(todos)


def test_municipio_inexistente_devolve_zero_itens_e_nao_e_recusa(
    publicado: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    codigo, saida, _ = _rodar(
        capsys, "consultar", "--raiz", str(publicado["raiz"]), "--municipio", "0000"
    )

    assert codigo == 0
    assert _itens(saida) == [] and json.loads(saida)["proximo"] is None


def test_consultar_pagina_pelo_cursor_sem_perder_nem_repetir(
    publicado: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    raiz = str(publicado["raiz"])
    todos = _todos_os_itens(publicado["raiz"], capsys)
    colhidos: list[dict[str, Any]] = []
    cursor: str | None = None
    paginas = 0
    while True:
        extra = ["--apos", cursor] if cursor else []
        codigo, saida, _ = _rodar(
            capsys, "consultar", "--raiz", raiz, "--limite", "3", *extra
        )
        assert codigo == 0
        pagina = json.loads(saida)
        assert len(pagina["itens"]) <= 3
        colhidos += pagina["itens"]
        paginas += 1
        cursor = pagina["proximo"]
        if cursor is None:
            break
    assert colhidos == todos and paginas == -(-len(todos) // 3)
    assert [e["cnpj"] for e in colhidos] == sorted(e["cnpj"] for e in colhidos)


def test_consultar_repete_a_mesma_resposta_na_mesma_versao_e_muda_na_versao_nova(
    publicado: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    raiz = str(publicado["raiz"])
    comando = ("consultar", "--raiz", raiz, "--uf", "RJ", "--limite", "4")
    primeira, segunda = _rodar(capsys, *comando), _rodar(capsys, *comando)

    assert primeira[:2] == segunda[:2] and primeira[0] == 0
    (metrica,) = metricas(primeira[2])
    assert metrica["linhas"]["rfb"]["devolvidas"] == 4
    assert set(metrica["etapas_s"]) == {"consulta"}

    nova = argumentos_importar(
        publicado["raiz"], publicado["rfb"], publicado["osm"], versao_osm="2026-12-02"
    )
    assert cli.main(nova) == 0
    capsys.readouterr()
    depois = _rodar(capsys, *comando)
    assert json.loads(depois[1])["versao"] != json.loads(primeira[1])["versao"]


def test_consultar_so_devolve_as_colunas_do_modelo_e_nenhum_cpf_sem_mascara(
    publicado: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    from raio_x.catalogo import Estabelecimento

    codigo, saida, _ = _rodar(capsys, "consultar", "--raiz", str(publicado["raiz"]))

    assert codigo == 0
    colunas = {campo.name for campo in fields(Estabelecimento)}
    assert all(set(item) == colunas for item in _itens(saida))
    # CNPJ tem 14 dígitos; uma sequência de exatamente 11 seria um CPF sem máscara.
    assert re.search(r"(?<!\d)\d{11}(?!\d)", saida) is None


def test_ajuda_lista_os_quatro_subcomandos(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as saiu:
        cli.main(["catalogo", "--help"])

    assert saiu.value.code == 0
    ajuda = capsys.readouterr().out
    for nome in ("importar", "reverter", "situacao", "consultar"):
        assert nome in ajuda


# ------------------------------------------------ rodada 2 do QA (#149): limite, nível, lote, trava


def test_limite_com_zeros_a_esquerda_vale_pelo_valor_sem_converter_texto_longo(
    publicado: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    codigo, saida, _ = _rodar(
        capsys,
        "consultar",
        "--raiz",
        str(publicado["raiz"]),
        "--limite",
        "0" * 5000 + "2",
    )

    assert codigo == 0 and len(_itens(saida)) == 2


@pytest.mark.parametrize("nivel", ["DEBUG", "INFO", "WARNING", "ERROR"])
def test_metrica_sai_uma_vez_em_todo_nivel_de_log_no_sucesso_e_na_recusa(
    publicado: dict[str, Path],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    nivel: str,
) -> None:
    monkeypatch.setenv("SIFT_LOG_NIVEL", nivel)

    codigo, _, erro = _rodar(capsys, "situacao", "--raiz", str(publicado["raiz"]))
    (ok,) = metricas(erro)
    assert codigo == 0 and ok["resultado"] == "ok" and ok["nivel"] == "INFO"

    codigo, _, erro = _rodar(
        capsys, "situacao", "--raiz", str(publicado["raiz"]) + "-sem"
    )
    (recusada,) = metricas(erro)
    assert codigo == 1 and len(_recusas(erro)) == 1
    assert (
        recusada["resultado"] == "recusada" and recusada["recusa"] == "sem_versao_atual"
    )


def test_metrica_sai_em_nivel_warning_pelo_executavel_na_recusa(tmp_path: Path) -> None:
    ambiente = {**os.environ, "SIFT_LOG_NIVEL": "WARNING"}

    proc = _processo(tmp_path, "situacao", "--raiz", "vazio", env=ambiente)

    assert proc.returncode == 1 and proc.stdout == ""
    assert len(_recusas(proc.stderr)) == 1 and "Traceback" not in proc.stderr
    (metrica,) = metricas(proc.stderr)
    assert metrica["comando"] == "situacao" and metrica["recusa"] == "sem_versao_atual"


def _importar_com_lote_defeituoso(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    estabelecimentos: list[dict[str, Any]],
    pontos: list[dict[str, Any]],
) -> None:
    """Importa com os leitores trocados, para a validação do lote ver os registros defeituosos."""
    rfb, osm = entradas(tmp_path / "entradas")
    lido = SimpleNamespace(
        total=len(estabelecimentos),
        estabelecimentos_lidos=len(estabelecimentos),
        registros=lambda: iter(estabelecimentos),
    )

    @contextmanager
    def recorte(**_: object) -> Iterator[SimpleNamespace]:
        yield lido

    monkeypatch.setattr(comandos, "recorte_rfb_em_disco", recorte)
    leitura = SimpleNamespace(pontos=pontos, relatorio=RelatorioOsm(0, 0))

    def ler_defeituoso(
        _extrato: Path, *, estabelecimentos: Iterator[dict[str, Any]]
    ) -> SimpleNamespace:
        assert list(estabelecimentos) == list(lido.registros())
        return leitura

    monkeypatch.setattr(comandos, "ler_extrato", ler_defeituoso)
    assert cli.main(argumentos_importar(tmp_path / "catalogo", rfb, osm)) == 1


def test_total_do_lote_recusado_e_contado_por_fonte_e_por_unidade(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # RFB: uma linha com dois problemas. OSM: uma linha com um problema.
    _importar_com_lote_defeituoso(
        tmp_path,
        monkeypatch,
        [estabelecimento(1, uf="SP", municipio_nome=None)],
        [ponto_osm(1, tipo_objeto="xx")],
    )

    (metrica,) = metricas(capsys.readouterr().err)
    rfb, osm = metrica["linhas"]["rfb"], metrica["linhas"]["osm"]
    assert (rfb["problemas"], rfb["recusadas"]) == (2, 1)
    assert rfb["recusadas_por_motivo"] == {
        "campo_obrigatorio_ausente": 1,
        "uf_fora_do_recorte": 1,
    }
    assert (osm["problemas"], osm["recusadas"]) == (1, 1)
    assert osm["recusadas_por_motivo"] == {"valor_fora_do_dominio": 1}
    # A amostra de diagnósticos tem todos os problemas, pois são poucos.
    assert (rfb["diagnosticos_na_amostra"], osm["diagnosticos_na_amostra"]) == (2, 1)


def test_contagem_completa_passa_do_limite_da_amostra_de_diagnosticos(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 79 linhas da RFB fora do recorte enchem a amostra (50); os 3 pontos do OSM ficam fora dela.
    _importar_com_lote_defeituoso(
        tmp_path,
        monkeypatch,
        [estabelecimento(n, uf="SP") for n in range(1, 80)],
        [ponto_osm(n, tipo_objeto="xx") for n in range(1, 4)],
    )

    (metrica,) = metricas(capsys.readouterr().err)
    rfb, osm = metrica["linhas"]["rfb"], metrica["linhas"]["osm"]
    assert (rfb["problemas"], rfb["recusadas"]) == (79, 79)
    assert rfb["recusadas_por_motivo"] == {"uf_fora_do_recorte": 79}
    assert (osm["problemas"], osm["recusadas"]) == (3, 3)
    assert osm["recusadas_por_motivo"] == {"valor_fora_do_dominio": 3}
    assert rfb["diagnosticos_na_amostra"] == LoteRecusado.MAX_PROBLEMAS
    assert osm["diagnosticos_na_amostra"] == 0


def test_reverter_informa_a_versao_retirada_lida_sob_a_trava(
    publicado: dict[str, Path],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raiz = publicado["raiz"]
    primeira = versao_atual(raiz)
    segunda_args = argumentos_importar(
        raiz, publicado["rfb"], publicado["osm"], versao_osm="2026-12-02"
    )
    assert cli.main(segunda_args) == 0
    segunda = versao_atual(raiz)
    terceira_args = argumentos_importar(
        raiz, publicado["rfb"], publicado["osm"], versao_osm="2026-12-03"
    )
    original = publicacao.trava_publicacao
    intercalou: list[str] = []

    @contextmanager
    def trava_depois_de_outra_publicacao(pasta: Path) -> Iterator[None]:
        # Uma publicação real entra antes de a reversão pegar a trava.
        if not intercalou:
            intercalou.append("publicou")
            assert cli.main(terceira_args) == 0
        with original(pasta):
            yield

    monkeypatch.setattr(
        publicacao, "trava_publicacao", trava_depois_de_outra_publicacao
    )
    capsys.readouterr()

    codigo, saida, _ = _rodar(capsys, "reverter", "--raiz", str(raiz))

    terceira = next(v for v in listar_versoes(raiz) if v not in {primeira, segunda})
    assert codigo == 0 and intercalou == ["publicou"]
    # Retirada é a que estava vigente sob a trava (a terceira); ativada, a anterior dela.
    assert json.loads(saida.splitlines()[-1]) == {
        "versao": segunda,
        "revertida": terceira,
    }
    assert versao_atual(raiz) == segunda
