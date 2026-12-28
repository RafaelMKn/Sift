"""O processo morre no meio de uma etapa; o app religado termina sem repetir o pronto (#56)."""

import json
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import jornada_completa_suporte as suporte
import pytest
from etapa_interrompida import PARADAS

from raio_x.db.sqlite import pasta_do_banco
from raio_x.execucao import eventos

pytestmark = [pytest.mark.integracao, pytest.mark.enable_socket]

FILHO = Path(__file__).with_name("etapa_interrompida.py")
BOA, SEGUNDA, TERCEIRA = (suporte.DOMINIO[n] for n in suporte.EMPRESAS)
LEITURA_DA_PRIMEIRA = [(BOA, "/robots.txt"), (BOA, "/")]
LEITURA_DA_SEGUNDA = [(SEGUNDA, "/robots.txt"), (SEGUNDA, "/")]
LEITURA_DA_TERCEIRA = [
    (TERCEIRA, c) for c in ("/robots.txt", "/", "/sobre", "/contato")
]
LEITURAS = LEITURA_DA_PRIMEIRA + LEITURA_DA_SEGUNDA + LEITURA_DA_TERCEIRA
ANALISE = ["fit", "proposta"]  # as duas chamadas de IA de uma empresa

# O que saiu antes da queda e depois dela. Só a etapa que estava em andamento se repete:
# a leitura da 2ª empresa, num caso, e o Fit dela, no outro (chamada que não voltou).
ESPERADO = {
    "leitura": {
        "antes": (LEITURA_DA_PRIMEIRA + LEITURA_DA_SEGUNDA, []),
        "depois": (LEITURA_DA_SEGUNDA + LEITURA_DA_TERCEIRA, ANALISE * 3),
    },
    "fit": {
        "antes": (LEITURAS, ANALISE),
        "depois": ([], ANALISE * 2),
    },
}
# A fila da vez no orçamento é passageira: quantas linhas sobram depende do instante.
PASSAGEIRA = "sift.orcamento_vez"
# A mais que a jornada direta: a cobrança do que estava reservado para a chamada sem resposta.
LINHAS_A_MAIS = {"leitura": {}, "fit": {"sift.orcamento_gasto": 1}}


def _resultado(c: Any, p: str) -> list[dict[str, Any]]:
    """Por empresa: estado, gasto, passos da análise e gates."""
    feitas = []
    for item in suporte.investigacoes(c, p)["itens"]:
        dados = item["investigacao"]
        gasto = {d: dados["orcamento"][d]["gasto"] for d in ("acoes", "bytes")}
        feitas.append(
            {
                "empresa": dados["candidato"]["identidade"],
                "estado": item["estado_execucao"],
                "gasto": gasto,
                "tokens": dados["orcamento"]["tokens"]["gasto"],
                "passos": [
                    (x["passo"], x["estado"]) for x in dados["analise"]["passos"]
                ],
                "gates": [
                    (g["gate"], g["resultado"])
                    for g in dados["qualificacao"]["ofertas"][0]["gates"]
                ],
            }
        )
    return feitas


def _investigar(
    fora: suporte.Mundo, saida: Path, p: str, *, confirmar: bool
) -> list[dict[str, Any]]:
    with suporte.app(fora, saida) as c:
        if confirmar:
            suporte.confirmar_investigacao(c, p)
        suporte.esperar_investigacoes(c, fora, p)
        return _resultado(c, p)


@pytest.fixture(scope="module")
def base(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """A pasta com as empresas selecionadas e o resultado de investigar sem queda."""
    pasta = tmp_path_factory.mktemp("queda")
    selecionada = pasta / "selecionada"
    selecionada.mkdir()
    with suporte.mundo(pasta) as fora:
        with suporte.app(fora, selecionada) as c:
            suporte.configurar(c)
            p = suporte.prospectar(c)
            suporte.selecionar(c, p)
        direta = suporte.copiar(selecionada, pasta / "direta")
        feitas = _investigar(fora, direta, p, confirmar=True)
        assert fora.pedidos == LEITURAS
        assert [t for t, _ in fora.ia.pedidos] == ANALISE * 3
        return {
            "selecionada": selecionada,
            "catalogo": fora.catalogo,
            "p": p,
            "feitas": feitas,
            "linhas": suporte.contagens(direta),
        }


def _derrubar_no_meio(etapa: str, base: dict[str, Any], pasta: Path) -> dict[str, Any]:
    """Mata o processo quando ele chega à parada; devolve o que já tinha saído."""
    marca = pasta / "parou.json"
    argumentos = [etapa, pasta, base["catalogo"], pasta / "saida", base["p"], marca]
    log = pasta / "filho.log"
    with log.open("w") as saida_do_filho:
        filho = subprocess.Popen(  # noqa: S603 — o script é deste repositório
            [sys.executable, str(FILHO), *map(str, argumentos)],
            stdout=saida_do_filho,
            stderr=subprocess.STDOUT,
        )
        try:
            limite = time.monotonic() + suporte.PRAZO_DE_SEGURANCA
            while not marca.exists():
                assert filho.poll() is None and time.monotonic() < limite, (
                    log.read_text()
                )
                time.sleep(0.02)
        finally:
            filho.kill()
            filho.wait()
    return json.loads(marca.read_text(encoding="utf-8"))


def _tokens_reservados(saida: Path) -> int:
    """O que ficou reservado para uma chamada de IA sem resposta. Só leitura."""
    (arquivo,) = Path(pasta_do_banco(saida)).glob("sift*.sqlite3")
    with closing(sqlite3.connect(f"file:{arquivo}?mode=ro", uri=True)) as banco:
        sql = "SELECT coalesce(sum(estimativa_tokens), 0) FROM orcamento_reserva"
        return banco.execute(sql).fetchone()[0]


class _Datas(type):
    """O `isinstance(valor, datetime)` do módulo trocado continua valendo."""

    def __instancecheck__(cls, valor: object) -> bool:
        return isinstance(valor, datetime)


class _UmaHoraDepois(datetime, metaclass=_Datas):
    """A posse de quem morreu só vence com o tempo: aqui ele anda sem espera."""

    @classmethod
    def now(cls, tz=None):
        return datetime.now(tz) + timedelta(hours=1)


@pytest.mark.parametrize("etapa", PARADAS)
def test_issue_56_queda_no_meio_da_etapa_retoma_sem_repetir_o_pronto(
    etapa: str,
    base: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    saida = suporte.copiar(base["selecionada"], tmp_path / "saida")
    antes = _derrubar_no_meio(etapa, base, tmp_path)
    reservados = _tokens_reservados(saida)

    monkeypatch.setattr(eventos, "datetime", _UmaHoraDepois)
    assert eventos.agora_utc() > datetime.now(UTC) + timedelta(minutes=59)
    with suporte.mundo(tmp_path, base["catalogo"]) as fora:
        feitas = _investigar(fora, saida, base["p"], confirmar=False)
        depois = (list(fora.pedidos), [t for t, _ in fora.ia.pedidos])
        assert fora.externas == []

    pedidos, ia = ESPERADO[etapa]["antes"]
    assert antes == {"pedidos": [list(x) for x in pedidos], "ia": ia}
    assert depois == ESPERADO[etapa]["depois"]

    # Mesmo resultado por empresa. O gasto de tokens só difere pelo que ficou reservado
    # para a chamada sem resposta, que pode ter sido cobrada pelo provedor.
    assert (reservados > 0) == (etapa == "fit")
    direta = base["feitas"]
    assert [_sem_tokens(f) for f in feitas] == [_sem_tokens(f) for f in direta]
    assert max(f["tokens"] for f in feitas) == (
        max(f["tokens"] for f in direta) + reservados
    )
    linhas = suporte.contagens(saida)
    mudou = {
        t: linhas.get(t, 0) - base["linhas"].get(t, 0)
        for t in (linhas | base["linhas"]).keys() - {PASSAGEIRA}
        if linhas.get(t, 0) != base["linhas"].get(t, 0)
    }
    assert mudou == LINHAS_A_MAIS[etapa]


def _sem_tokens(feita: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in feita.items() if k != "tokens"}
