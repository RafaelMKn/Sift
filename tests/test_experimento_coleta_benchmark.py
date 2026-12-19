"""Benchmark de coleta sobre a fixture sintética, pelo comando real (experiments/scrapers).

Precisa do extra `experimentos` (extruct + lxml): sem ele o módulo é pulado.
Rode `uv sync --frozen --extra web --extra db --extra dev --extra experimentos`.
"""

import json
import os
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

import pytest

pytest.importorskip("extruct", reason="extra opcional `experimentos` ausente")
pytest.importorskip("lxml", reason="extra opcional `experimentos` ausente")

from scrapers import cli  # noqa: E402
from scrapers.campos import CAMPOS, ExtracaoFalhou, comparar  # noqa: E402
from scrapers.extracao import extrair  # noqa: E402
from scrapers.sintetico import (  # noqa: E402
    ServidorSintetico,
    escrever_amostra,
    sites_sinteticos,
)

RAIZ = Path(cli.RAIZ_REPOSITORIO)
URL = "http://loja.example.com/"
PERFIS = ["ecommerce", "b2b_servicos", "clinica", "saas", "outro"]


# ------------------------------------------------------------------ extração (lxml + Extruct)
def _html(cabeca="", corpo="", titulo="<title> Loja   Alfa </title>"):
    return f"<!doctype html><html><head>{titulo}{cabeca}</head><body>{corpo}</body></html>".encode()


CASOS_EXTRACAO = [
    (
        "json-ld",
        _html(
            '<meta name="description" content=" Descrição   sintética ">'
            '<script type="application/ld+json">{"@context":"https://schema.org","@type":"Organization",'
            '"name":"Loja Alfa","email":"contato@loja.example.com","telephone":"(11) 5550-0100"}</script>'
        ),
        {
            "titulo": ["Loja Alfa"],
            "descricao": ["Descrição sintética"],
            "nome": ["Loja Alfa"],
            "email": ["contato@loja.example.com"],
            "telefone": ["(11) 5550-0100"],
            "tipo_schema": ["Organization"],
            "nome_og": [],
        },
    ),
    (
        "microdados",
        _html(
            corpo='<div itemscope itemtype="https://schema.org/Dentist"><b itemprop="name">Odonto</b>'
            '<span itemprop="telephone">(11) 5550-0101</span></div>'
        ),
        {
            "titulo": ["Loja Alfa"],
            "descricao": [],
            "nome": ["Odonto"],
            "email": [],
            "telefone": ["(11) 5550-0101"],
            "tipo_schema": ["Dentist"],
            "nome_og": [],
        },
    ),
    (
        "json-ld em @graph e aninhado",
        _html(
            '<script type="application/ld+json">{"@context":"https://schema.org","@graph":'
            '[{"@type":"LocalBusiness","name":"Beta","contactPoint":{"@type":"ContactPoint",'
            '"telephone":"(11) 5550-0102"}}]}</script>'
        ),
        {
            "titulo": ["Loja Alfa"],
            "descricao": [],
            "nome": ["Beta"],
            "email": [],
            "telefone": ["(11) 5550-0102"],
            "tipo_schema": ["LocalBusiness", "ContactPoint"],
            "nome_og": [],
        },
    ),
    (
        "Open Graph",
        _html('<meta property="og:site_name" content="Gama OG">'),
        {
            "titulo": ["Loja Alfa"],
            "descricao": [],
            "nome": [],
            "email": [],
            "telefone": [],
            "tipo_schema": [],
            "nome_og": ["Gama OG"],
        },
    ),
    (
        "JSON-LD inválido é ignorado",
        _html('<script type="application/ld+json">{nao e json</script>'),
        {
            c: []
            for c in (
                "descricao",
                "nome",
                "email",
                "telefone",
                "tipo_schema",
                "nome_og",
            )
        }
        | {"titulo": ["Loja Alfa"]},
    ),
    (
        "sem título",
        _html(titulo=""),
        {
            c: []
            for c in (
                "titulo",
                "descricao",
                "nome",
                "email",
                "telefone",
                "tipo_schema",
                "nome_og",
            )
        },
    ),
    (
        "valores repetidos viram um",
        _html(
            '<script type="application/ld+json">[{"@type":"Organization","name":"Dup"},'
            '{"@type":"Organization","name":"Dup"}]</script>'
        ),
        {
            "titulo": ["Loja Alfa"],
            "descricao": [],
            "nome": ["Dup"],
            "email": [],
            "telefone": [],
            "tipo_schema": ["Organization"],
            "nome_og": [],
        },
    ),
]


@pytest.mark.parametrize(
    ("corpo", "esperado"),
    [c[1:] for c in CASOS_EXTRACAO],
    ids=[c[0] for c in CASOS_EXTRACAO],
)
def test_extracao_matriz(corpo, esperado):
    assert extrair(corpo, "text/html; charset=utf-8", URL) == esperado


def test_extracao_respeita_o_charset_declarado_e_cai_em_utf8_se_for_desconhecido():
    corpo = _html(titulo="<title>Clínica Épsilon</title>").decode().encode("latin-1")
    assert extrair(corpo, "text/html; charset=iso-8859-1", URL)["titulo"] == [
        "Clínica Épsilon"
    ]
    utf8 = _html(titulo="<title>Clínica Épsilon</title>")
    assert extrair(utf8, "text/html; charset=nao-existe", URL)["titulo"] == [
        "Clínica Épsilon"
    ]


@pytest.mark.parametrize("corpo", [b"", b"   "])
def test_extracao_de_corpo_vazio_ou_ilegivel_falha_com_o_motivo(corpo):
    with pytest.raises(ExtracaoFalhou, match="ParserError"):
        extrair(corpo, "text/html", URL)


def test_extracao_de_binario_sem_html_devolve_campos_vazios_sem_inventar():
    esperado = {c: [] for c in CAMPOS}
    assert extrair(b"\x00\x00", "text/html", URL) == esperado


@pytest.mark.parametrize(
    ("extraido", "gabarito", "esperado"),
    [
        ({"nome": ["Alfa"]}, {"nome": ["alfa "]}, (1, 1, 1)),  # sem caixa nem espaços
        ({"nome": ["Alfa", "Produto"]}, {"nome": ["Alfa"]}, (1, 2, 1)),  # precisão cai
        (
            {"nome": ["Alfa"]},
            {"nome": ["Alfa"], "email": ["a@x.example.com"]},
            (1, 1, 2),
        ),  # cobertura cai
        (
            {"nome": ["Alfa"], "titulo": ["Fora"]},
            {"nome": ["Alfa"]},
            (1, 1, 1),
        ),  # campo fora do gabarito
        ({}, {"nome": ["Alfa"]}, (0, 0, 1)),
        ({"nome": ["Beta"]}, {"nome": ["Alfa"]}, (0, 1, 1)),
        (
            {"email": ["Alfa"]},
            {"nome": ["Alfa"]},
            (0, 0, 1),
        ),  # valor certo no campo errado
    ],
)
def test_comparar_com_o_gabarito(extraido, gabarito, esperado):
    assert comparar(extraido, gabarito) == esperado


# ------------------------------------------------------------------ o comando real sobre a fixture sintética
@pytest.fixture(scope="module")
def execucao(tmp_path_factory):
    saida = tmp_path_factory.mktemp("benchmark") / "saida"
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(RAIZ / "experiments")}
    processo = subprocess.run(  # noqa: S603 — interpretador do próprio teste, sem shell.
        [sys.executable, "-m", "scrapers", "sintetico", "--saida", str(saida)],
        cwd=saida.parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    return processo, saida


def _jsonl(caminho):
    return [
        json.loads(linha) for linha in caminho.read_text(encoding="utf-8").splitlines()
    ]


@pytest.mark.integracao
def test_comando_gera_o_relatorio_agregado_com_todas_as_rodadas(execucao):
    processo, saida = execucao
    assert processo.returncode == 0, processo.stderr
    relatorio = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))
    linhas = relatorio["linhas"]
    assert relatorio["workers"] == [1, 2, 4]
    assert relatorio["perfis_sem_candidatos"] == []
    assert [(x["perfil"], x["workers"], x["cache"]) for x in linhas] == [
        (p, w, c) for p in PERFIS for w in (1, 2, 4) for c in ("frio", "quente")
    ]
    assert (saida / "relatorio.md").read_text(encoding="utf-8") in processo.stdout


@pytest.mark.integracao
def test_metricas_por_perfil_e_workers_estao_todas_presentes(execucao):
    _, saida = execucao
    linhas = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[
        "linhas"
    ]
    for linha in linhas:
        for campo in (
            "cpu_s",
            "rss_pico_kb",
            "disco_bytes",
            "duracao_s",
            "p50_s",
            "p95_s",
        ):
            assert linha[campo] is not None, (linha["perfil"], campo)
        assert linha["rss_pico_kb"] > 0
        assert linha["disco_bytes"] > 0
        assert 0 <= linha["p50_s"] <= linha["p95_s"]
        assert linha["cpu_s"] >= 0
        if linha["cache"] == "frio":
            assert linha["cpu_s"] > 0
            assert (
                linha["requisicoes"] > 0
                and linha["bytes_rede"] > 0
                and linha["bytes_cache"] == 0
            )
        else:
            assert (
                linha["requisicoes"] == 0
                and linha["bytes_rede"] == 0
                and linha["bytes_cache"] > 0
            )
        assert (
            linha["candidatos"]
            == linha["coletados"] + linha["nao_testaveis"] + linha["falhas"]
        )


@pytest.mark.integracao
def test_precisao_e_cobertura_batem_com_o_gabarito_da_fixture(execucao):
    _, saida = execucao
    linhas = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[
        "linhas"
    ]
    esperado = {
        "ecommerce": (
            0.875,
            1.0,
        ),  # um item extra (nome do produto e tipo Product) em 16 extraídos
        "b2b_servicos": (
            1.0,
            0.9286,
        ),  # um telefone fora dos dados estruturados em 14 esperados
        "clinica": (1.0, 1.0),
        "saas": (1.0, 1.0),
        "outro": (1.0, 1.0),
    }
    for linha in linhas:
        assert (linha["precisao"], linha["cobertura"]) == esperado[linha["perfil"]], (
            linha["perfil"]
        )


@pytest.mark.integracao
def test_candidatos_recusados_ficam_marcados_com_o_motivo(execucao):
    _, saida = execucao
    linhas = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[
        "linhas"
    ]
    outro = next(
        x
        for x in linhas
        if (x["perfil"], x["workers"], x["cache"]) == ("outro", 1, "frio")
    )
    assert (
        outro["candidatos"],
        outro["coletados"],
        outro["nao_testaveis"],
        outro["falhas"],
    ) == (10, 2, 7, 1)
    assert outro["motivos"] == {
        "bloqueio_http_403": 1,
        "captcha": 1,
        "crawl_delay_acima_do_limite": 1,
        "http_404": 1,
        "redirecionamento_externo": 1,
        "robots_bloqueado": 1,
        "robots_indisponivel": 1,
        "robots_proibe": 1,
    }
    esperado = {s.host: s.esperado for s in sites_sinteticos()}
    registros = _jsonl(saida / "por-site.jsonl")
    assert len(registros) == len(esperado) * 3 * 2  # sites x workers x (frio, quente)
    for registro in registros:
        host = registro["url"].split("/")[2]
        assert (registro["status"], registro["motivo"]) == esperado[host], (
            host,
            registro["cache"],
        )


@pytest.mark.integracao
def test_o_relatorio_agregado_e_toda_a_saida_do_comando_nao_trazem_site(execucao):
    processo, saida = execucao
    hosts = [s.host for s in sites_sinteticos()]
    agregados = {
        "stdout": processo.stdout,
        "stderr": processo.stderr,
        "relatorio.json": (saida / "relatorio.json").read_text(encoding="utf-8"),
        "relatorio.md": (saida / "relatorio.md").read_text(encoding="utf-8"),
    }
    for nome, texto in agregados.items():
        assert "://" not in texto, nome
        assert not [h for h in hosts if h in texto], nome
    por_site = (saida / "por-site.jsonl").read_text(encoding="utf-8")
    assert all(
        h in por_site for h in hosts
    )  # o detalhe por site existe, só que fora do agregado


@pytest.mark.integracao
def test_resultados_por_site_ficam_fora_do_repositorio(execucao):
    processo, saida = execucao
    assert processo.returncode == 0
    assert not saida.resolve().is_relative_to(RAIZ)
    assert (saida / "por-site.jsonl").is_file()


@pytest.mark.integracao
def test_so_loopback_foi_chamado_em_todas_as_rodadas(execucao):
    _, saida = execucao
    destinos = defaultdict(int)
    for registro in saida.glob("rodadas/*/conexoes.jsonl"):
        for item in _jsonl(registro):
            assert item["permitido"] is True, registro
            destinos[item["destino"]] += 1
    assert set(destinos) == {"127.0.0.1"}
    assert destinos["127.0.0.1"] > 0
    for quente in saida.glob("rodadas/*-quente"):
        assert not (quente / "conexoes.jsonl").exists(), quente
    recebidas = _jsonl(saida / "servidor-requisicoes.jsonl")
    assert recebidas
    assert sum(destinos.values()) == len(recebidas)
    assert {r["host"] for r in recebidas} <= {s.host for s in sites_sinteticos()}


@pytest.mark.integracao
def test_1_req_por_segundo_por_dominio_em_todo_o_comando_inclusive_entre_rodadas(
    execucao,
):
    _, saida = execucao
    por_host = defaultdict(list)
    for r in _jsonl(saida / "servidor-requisicoes.jsonl"):
        por_host[r["host"]].append(r["ts"])
    assert por_host
    for host, instantes in por_host.items():
        instantes.sort()
        minimo = 1.95 if host == "associacao-iota.example.net" else 0.95
        menor = min(
            (b - a for a, b in zip(instantes, instantes[1:], strict=False)),
            default=None,
        )
        assert menor is None or menor >= minimo, (host, menor)
    # Cada site coletado foi buscado 3 vezes (uma por contagem de workers, cache frio), 2 pedidos cada.
    assert len(por_host["loja-alfa.example.com"]) == 6
    assert len(por_host["bloqueio-robots.example.com"]) == 3  # só o robots.txt


# ------------------------------------------------------------------ `rodar`: amostra e gabarito em arquivos
def _rodar_cli(tmp_path, porta, amostra, saida, *extras):
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(RAIZ / "experiments")}
    comando = [sys.executable, "-m", "scrapers", "rodar", "--amostra", str(amostra)]
    comando += [
        "--saida",
        str(saida),
        "--workers",
        "1",
        "--loopback-porta",
        str(porta),
        *extras,
    ]
    return subprocess.run(  # noqa: S603 — interpretador do próprio teste, sem shell.
        comando,
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


@pytest.mark.integracao
@pytest.mark.allow_hosts(["127.0.0.1"])
def test_rodar_com_amostra_e_gabarito_em_arquivos(tmp_path):
    sites = sites_sinteticos()[:2]  # ecommerce: Loja Alfa (precisão 7/9) e Mercado Beta
    amostra, gabarito = escrever_amostra(sites, tmp_path / "entrada")
    saida = tmp_path / "saida"
    with ServidorSintetico(sites) as servidor:
        processo = _rodar_cli(
            tmp_path, servidor.porta, amostra, saida, "--gabarito", str(gabarito)
        )
    assert processo.returncode == 0, processo.stderr
    linhas = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[
        "linhas"
    ]
    assert [(x["perfil"], x["cache"], x["coletados"]) for x in linhas] == [
        ("ecommerce", "frio", 2),
        ("ecommerce", "quente", 2),
    ]
    assert {(x["precisao"], x["cobertura"]) for x in linhas} == {(0.875, 1.0)}
    assert json.loads((saida / "relatorio.json").read_text())[
        "perfis_sem_candidatos"
    ] == [
        "b2b_servicos",
        "clinica",
        "saas",
        "outro",
    ]
    assert (
        len(servidor.requisicoes) == 4
    )  # frio: 2 x (robots.txt + página); quente: nenhuma


@pytest.mark.integracao
@pytest.mark.allow_hosts(["127.0.0.1"])
def test_rodar_sem_gabarito_nao_inventa_precisao_nem_cobertura(tmp_path):
    sites = sites_sinteticos()[:1]
    amostra, _ = escrever_amostra(sites, tmp_path / "entrada")
    saida = tmp_path / "saida"
    with ServidorSintetico(sites) as servidor:
        processo = _rodar_cli(tmp_path, servidor.porta, amostra, saida)
    assert processo.returncode == 0, processo.stderr
    linhas = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[
        "linhas"
    ]
    assert all(x["precisao"] is None and x["cobertura"] is None for x in linhas)
    assert all(x["coletados"] == 1 for x in linhas)
