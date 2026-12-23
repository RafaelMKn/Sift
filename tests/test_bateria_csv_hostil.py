"""Bateria do Beta (#323): nenhuma coluna da exportação vira fórmula nem quebra a linha do CSV.

Os testes de `exportar` conferem o prefixo e algumas colunas. Aqui o valor hostil entra em toda coluna
de texto livre do `resultado.json` e o CSV é lido de volta pela rota. Só dados sintéticos, sem rede.
"""

import csv
import io
import json

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from raio_x.exportar import COLUNAS  # noqa: E402
from raio_x.web.app import criar_app  # noqa: E402

PREFIXOS = ("=", "+", "-", "@", "\t", "\r")
# O texto destas vem de uma lista fechada ou de um número calculado: não há por onde entrar texto livre.
FECHADAS = {"status", "potencial", "dimensoes_liberadas"}
# O domínio é o host da URL: só aceita os prefixos que cabem num host.
PREFIXOS_DE_HOST = ("=", "+", "-")
CAUDA = '1+1;"aspas";outra\r\nlinha;=2+2'


def _registro(prefixo: str) -> tuple[dict, dict[str, str]]:
    """Um Lead com valor hostil em toda coluna de texto livre, e o texto que cada coluna recebeu."""
    colunas = [c for c in COLUNAS if c not in FECHADAS | {"dominio"}]
    texto = {c: f"{prefixo}{c}{CAUDA}" for c in colunas}
    registro = {
        "id": texto["id"],
        "url_bruta": texto["url_bruta"],
        "status_coleta": "nao_acessada",
        "pendencia": texto["motivo_status"],
        "tentativas": [{"url_final": texto["url_final"], "status": 0}],
        "analise": {
            "tipo_negocio": texto["tipo_negocio"],
            "segmento_porte": {"segmento": texto["segmento"], "porte": texto["porte"]},
        },
        "contatos": {
            "telefones": [
                {
                    "numero": texto["telefones"],
                    "e164": texto["whatsapps"],
                    "whatsapp": "sim",
                }
            ],
            "emails": [{"email": texto["emails"]}],
        },
        "fit": [{"produto": texto["top_fit"], "estado": "pontuado", "nota": 7}],
        "pendencias": [{"dimensao": texto["pendencias"], "motivo": "x"}],
    }
    texto["top_fit"] += " (7)"
    texto["pendencias"] += ": x"
    return registro, texto


def _exportar(pasta, *registros) -> list[list[str]]:
    (pasta / "resultado.json").write_text(json.dumps(registros), encoding="utf-8")
    with TestClient(criar_app(pasta, dist=pasta / "sem-dist")) as cliente:
        resposta = cliente.get("/api/fila/exportar.csv")
    assert resposta.status_code == 200, resposta.text
    # `newline=""`: a quebra de linha dentro da célula chega como foi gravada.
    texto = io.StringIO(resposta.content.decode("utf-8-sig"), newline="")
    return list(csv.reader(texto, delimiter=";", strict=True))


@pytest.mark.parametrize("prefixo", PREFIXOS, ids=repr)
def test_valor_hostil_em_toda_coluna_volta_como_texto_na_mesma_celula(
    tmp_path, prefixo
):
    hostil, texto = _registro(prefixo)

    cabecalho, *linhas = _exportar(
        tmp_path, hostil, {"id": "zz", "status_coleta": "duplicada"}
    )

    assert tuple(cabecalho) == COLUNAS
    assert [len(linha) for linha in linhas] == [len(COLUNAS)] * 2
    por_id = {linha[0]: dict(zip(COLUNAS, linha, strict=True)) for linha in linhas}
    assert por_id["zz"]["status"] == "duplicada"  # o vizinho não foi deslocado.
    celulas = por_id["'" + texto["id"]]
    for coluna, valor in texto.items():
        assert celulas[coluna] == "'" + valor, coluna
    assert not [v for linha in linhas for v in linha if v.startswith(PREFIXOS)]


@pytest.mark.parametrize("prefixo", PREFIXOS_DE_HOST)
def test_host_hostil_nao_vira_formula_na_coluna_do_dominio(tmp_path, prefixo):
    registro = {
        "id": "1",
        "url_limpa": f"https://{prefixo}1+1.example/",
        "status_coleta": "nao_acessada",
    }

    _, linha = _exportar(tmp_path, registro)

    assert linha[COLUNAS.index("dominio")] == f"'{prefixo}1+1.example"


def test_toda_coluna_da_exportacao_esta_na_bateria():
    """Coluna nova na exportação precisa entrar aqui, com valor hostil ou como lista fechada."""
    _, texto = _registro("=")
    assert set(texto) | FECHADAS | {"dominio"} == set(COLUNAS)
