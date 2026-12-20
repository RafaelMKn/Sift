"""Benchmark de coleta sobre a fixture sintética, pelo comando real (experiments/scrapers).

Roda só fora do CI: o comando respeita 1 requisição por segundo por domínio e leva minutos.
Desde a #170 o `extruct` é dependência do projeto e o CI o instala, então a falta do extra
`experimentos` já não pula o módulo; a variável `CI` (definida pelo GitHub Actions) pula.
Rode `uv sync --frozen --extra web --extra db --extra dev --extra experimentos`.
"""

import json
import os
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

import pytest

if os.environ.get("CI"):
    pytest.skip(
        "benchmark de coleta leva minutos (1 req/s por domínio): só fora do CI",
        allow_module_level=True,
    )
pytest.importorskip("extruct", reason="extra opcional `experimentos` ausente")
pytest.importorskip("lxml", reason="extra opcional `experimentos` ausente")

from scrapers import cli  # noqa: E402
from scrapers.campos import CAMPOS, ExtracaoFalhou, comparar  # noqa: E402
from scrapers.extracao import extrair  # noqa: E402
from scrapers.sintetico import (  # noqa: E402
    META_SINTETICA,
    TEXTO,
    Pagina,
    ServidorSintetico,
    SiteSintetico,
    escrever_amostra,
    sites_sinteticos,
)

RAIZ = Path(cli.RAIZ_REPOSITORIO)
URL = "http://loja.example.com/"
PERFIS = ["ecommerce", "b2b_servicos", "clinica", "saas", "outro"]
RESERVA_NAO_USADA = (
    "reserva-loja.example.org"  # nunca é necessária na fixture sintética
)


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
    assert relatorio["meta_por_perfil"] == META_SINTETICA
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
            # A rodada quente lê as páginas do cache, mas reconfere robots.txt e termos na rede.
            assert linha["requisicoes"] > 0 and linha["bytes_cache"] > 0
        assert (
            linha["candidatos"]
            == linha["coletados"] + linha["nao_testaveis"] + linha["falhas"]
        )
        assert linha["medidos"] == linha["coletados"] + linha["falhas"]
        assert linha["medidos"] + linha["deficit"] >= linha["meta"]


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
def test_candidatos_recusados_ficam_marcados_com_o_motivo_e_as_reservas_entram(
    execucao,
):
    _, saida = execucao
    linhas = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))[
        "linhas"
    ]
    frias = {
        x["perfil"]: x for x in linhas if (x["workers"], x["cache"]) == (1, "frio")
    }
    chaves = ("candidatos", "medidos", "coletados", "nao_testaveis", "falhas")
    assert {p: tuple(x[c] for c in chaves) for p, x in frias.items()} == {
        "ecommerce": (2, 2, 2, 0, 0),  # a reserva não foi necessária
        "b2b_servicos": (3, 3, 2, 0, 1),  # a falha técnica conta como medida
        "clinica": (3, 2, 2, 1, 0),
        "saas": (3, 2, 2, 1, 0),
        "outro": (9, 1, 1, 8, 0),
    }
    assert {p: (x["substituidos"], x["deficit"]) for p, x in frias.items()} == {
        "ecommerce": (0, 0),
        "b2b_servicos": (0, 0),
        "clinica": (1, 0),
        "saas": (1, 0),
        "outro": (7, 1),  # as reservas acabaram antes da meta
    }
    assert frias["outro"]["motivos"] == {
        "bloqueio": 3,
        "crawl_delay_acima_do_limite": 1,
        "redirecionamento_externo": 1,
        "robots_proibe": 2,
        "termos_bloqueados": 1,
    }
    assert frias["clinica"]["pulados"] == {"termos_proibem": 1}
    assert frias["saas"]["pulados"] == {"exige_login": 1}
    assert frias["b2b_servicos"]["motivos"] == {"http_404": 1}
    assert frias["ecommerce"]["termos_nao_localizados"] == 1  # a amostra não traz a URL


@pytest.mark.integracao
def test_resultado_por_site_e_substituicoes_batem_com_a_fixture(execucao):
    _, saida = execucao
    esperado = {s.host: s for s in sites_sinteticos()}
    registros = _jsonl(saida / "por-site.jsonl")
    sites = [r for r in registros if r["registro"] == "site"]
    trocas = [r for r in registros if r["registro"] == "substituicao"]
    assert len(sites) == 20 * 3 * 2  # candidatos usados x workers x (frio, quente)
    for registro in sites:
        host = registro["url"].split("/")[2]
        assert host != RESERVA_NAO_USADA
        site = esperado[host]
        assert (registro["status"], registro["motivo"]) == site.esperado, (
            host,
            registro["cache"],
        )
        assert registro["papel"] == site.papel
    assert len(trocas) == (1 + 1 + 7) * 3 * 2
    clinica = next(
        t
        for t in trocas
        if t["perfil"] == "clinica" and (t["workers"], t["cache"]) == (1, "frio")
    )
    assert clinica["saiu_url"] == "http://termos-proibem.example.com/"
    assert clinica["saiu_motivo"] == "termos_proibem"
    assert clinica["entrou_url"] == "http://odonto-zeta.example.net/"


@pytest.mark.integracao
def test_o_relatorio_agregado_e_toda_a_saida_do_comando_nao_trazem_site(execucao):
    processo, saida = execucao
    hosts = [s.host for s in sites_sinteticos()]
    usados = [h for h in hosts if h != RESERVA_NAO_USADA]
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
        h in por_site for h in usados
    )  # o detalhe por site existe, só que fora do agregado
    assert RESERVA_NAO_USADA not in por_site  # reserva que não entrou nem foi tentada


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
    # A rodada quente também reconfere robots.txt e termos, então também abre conexões.
    assert all((q / "conexoes.jsonl").exists() for q in saida.glob("rodadas/*-quente"))
    recebidas = _jsonl(saida / "servidor-requisicoes.jsonl")
    assert recebidas
    assert RESERVA_NAO_USADA not in {r["host"] for r in recebidas}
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
    # loja-alfa, em 6 rodadas: robots.txt e termos buscados em todas, a página só nas 3 frias.
    assert len(por_host["loja-alfa.example.com"]) == 6 + 6 + 3
    caminhos = [r["caminho"] for r in _jsonl(saida / "servidor-requisicoes.jsonl")]
    # Seis sites com URL de termos são tentados em toda rodada: nenhum vem do cache.
    assert caminhos.count("/termos") == 6 * 6
    assert (
        len(por_host["bloqueio-robots.example.com"]) == 6
    )  # só o robots.txt, em toda rodada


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
    # frio: loja-alfa (robots.txt, termos, página) e mercado-beta (robots.txt, página);
    # quente: só a reconferência, ou seja, robots.txt de ambos e os termos de loja-alfa.
    assert len(servidor.requisicoes) == 5 + 3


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


# ------------------------------------------------------------------ `rodar` com reservas, pelo comando real
def _s(host, perfil, papel, pagina=None, termos=None, robots=None):
    paginas = {
        "/": pagina or Pagina(corpo="<html><head><title>x</title></head></html>")
    }
    if termos:
        paginas["/termos"] = Pagina(corpo=f"<html><body><p>{termos}</p></body></html>")
    return SiteSintetico(
        perfil,
        host,
        paginas,
        robots,
        {},
        papel=papel,
        termos_na_entrada=termos is not None,
    )


def _rodar_amostra(tmp_path, sites, *extras):
    amostra, _ = escrever_amostra(sites, tmp_path / "entrada")
    saida = tmp_path / "saida"
    with ServidorSintetico(sites) as servidor:
        processo = _rodar_cli(tmp_path, servidor.porta, amostra, saida, *extras)
    return processo, saida, servidor


@pytest.mark.integracao
@pytest.mark.allow_hosts(["127.0.0.1"])
def test_rodar_repoe_titulares_pulados_com_reservas_e_mostra_o_deficit(tmp_path):
    proibe = "É proibida a coleta por robôs."
    sites = [
        _s("c-t1.example.com", "clinica", "titular", termos=proibe),
        _s("c-t2.example.com", "clinica", "titular"),
        _s(
            "c-r1.example.com",
            "clinica",
            "reserva",
            robots=Pagina(corpo="User-agent: *\nDisallow: /\n", tipo=TEXTO),
        ),
        _s("c-r2.example.com", "clinica", "reserva"),
        _s("c-r3.example.com", "clinica", "reserva"),
        _s("s-t1.example.com", "saas", "titular", pagina=Pagina(status=401)),
        _s("s-t2.example.com", "saas", "titular"),
        _s(
            "s-r1.example.com",
            "saas",
            "reserva",
            pagina=Pagina(corpo="<html>captcha</html>"),
        ),
    ]
    processo, saida, servidor = _rodar_amostra(tmp_path, sites, "--meta", "2")
    assert processo.returncode == 0, processo.stderr
    frias = {
        x["perfil"]: x
        for x in json.loads((saida / "relatorio.json").read_text())["linhas"]
        if x["cache"] == "frio"
    }
    chaves = ("meta", "medidos", "substituidos", "reservas_usadas", "deficit")
    assert {p: tuple(x[c] for c in chaves) for p, x in frias.items()} == {
        "clinica": (2, 2, 2, 2, 0),
        "saas": (2, 1, 1, 1, 1),
    }
    assert frias["clinica"]["pulados"] == {"robots_proibe": 1, "termos_proibem": 1}
    assert frias["saas"]["pulados"] == {"bloqueio": 1, "exige_login": 1}
    registros = _jsonl(saida / "por-site.jsonl")
    trocas = [
        (t["saiu_url"], t["saiu_motivo"], t["entrou_url"])
        for t in registros
        if t["registro"] == "substituicao" and t["cache"] == "frio"
    ]
    assert trocas == [
        ("http://c-t1.example.com/", "termos_proibem", "http://c-r1.example.com/"),
        ("http://c-r1.example.com/", "robots_proibe", "http://c-r2.example.com/"),
        ("http://s-t1.example.com/", "exige_login", "http://s-r1.example.com/"),
    ]
    assert "c-r3.example.com" not in {h for _, h, _ in servidor.requisicoes}
    # O relatório do comando (stdout e stderr) traz contagens, não site.
    for texto in (processo.stdout, processo.stderr):
        assert "://" not in texto.replace(str(saida), "")
        assert not [s.host for s in sites if s.host in texto]
    assert "- saas: `bloqueio`: 1, `exige_login`: 1" in processo.stdout
    assert "Déficit" in processo.stdout


@pytest.mark.integracao
@pytest.mark.allow_hosts(["127.0.0.1"])
def test_rodar_acrescenta_os_padroes_de_termos_do_arquivo_aos_padrao(tmp_path):
    sites = [
        _s("z-t1.example.com", "outro", "titular", termos="Proibido usar zebra."),
        _s("z-t2.example.com", "outro", "titular", termos="Proibido usar robôs."),
        _s("z-t3.example.com", "outro", "titular", termos="Girafas aqui."),
    ]
    padroes = tmp_path / "padroes.txt"
    # O arquivo só acrescenta: `robô` (sinal obrigatório) segue valendo sem estar no arquivo.
    padroes.write_text(
        "# padrões desta rodada\n[proibicao]\nzebra\n[mencao]\ngirafa\n",
        encoding="utf-8",
    )
    processo, saida, _ = _rodar_amostra(
        tmp_path, sites, "--padroes-termos", str(padroes)
    )
    assert processo.returncode == 0, processo.stderr
    por_url = {
        r["url"]: r
        for r in _jsonl(saida / "por-site.jsonl")
        if r["registro"] == "site" and r["cache"] == "frio"
    }
    assert por_url["http://z-t1.example.com/"]["motivo"] == "termos_proibem"
    assert por_url["http://z-t2.example.com/"]["motivo"] == "termos_ambiguo"
    assert por_url["http://z-t2.example.com/"]["detalhe"] == "padrao:robô"
    assert por_url["http://z-t3.example.com/"]["motivo"] == "termos_ambiguo"
