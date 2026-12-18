"""Fixtures sintéticas (EF.10), smoke das jornadas e medidor de latência da issue #9.

Sem rede e sem IA real: o buscador lê as páginas de `tests/fixtures/sinteticas/` e o
provedor de IA é falso, mas guardrails, travas de evidência, liberação e API são reais.
"""

import importlib.util
import ipaddress
import json
import random
import re
import time
from contextlib import nullcontext
from pathlib import Path
from urllib.parse import urlsplit

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from raio_x.web.app import criar_app  # noqa: E402
from raio_x.web.tarefas import Tarefas  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
FIXTURES = RAIZ / "tests" / "fixtures" / "sinteticas"


def _carregar_script():
    spec = importlib.util.spec_from_file_location(
        "medir_baseline", RAIZ / "scripts" / "medir-baseline.py"
    )
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


mb = _carregar_script()
MANIFESTO = mb.carregar_manifesto()


# ----------------------------------------------------- padrão EF.10 das fixtures
SUFIXOS_RESERVADOS = (".test", ".example", ".invalid", ".localhost")
DOMINIOS_RESERVADOS = ("example.com", "example.org", "example.net")
# IPv4: RFC 5737. IPv6: RFC 3849 (2001:db8::/32) e RFC 9637 (3fff::/20).
REDES_DOCUMENTACAO = tuple(
    ipaddress.ip_network(r)
    for r in (
        "192.0.2.0/24",
        "198.51.100.0/24",
        "203.0.113.0/24",
        "2001:db8::/32",
        "3fff::/20",
    )
)
RE_URL = re.compile(r"(?:https?://)?[\w.-]+\.[a-z]{2,}(?:/[^\s\"'<>,]*)?", re.I)
RE_EMAIL = re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)")
RE_IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
# Tokenização ampla: toda sequência de hexadecimais, `:`, `.` e colchetes, com zona
# (`%eth0`, `%25eth0`) em qualquer ponto, é candidata a endereço. Sem regex de
# formato: quem decide se é IP é o `ipaddress`. A sequência é inteira (possessiva) e
# só conta com fronteira: nada de identificador colado antes (letra, dígito, `_`,
# `-`, `.`) nem depois (letra, dígito, `_`, `-`). Assim `.card::before` não vira
# `d::bef`. Exceção: o `:` de separador depois de uma palavra (`host:abcd::1`).
RE_TOKEN_IP = re.compile(
    r"(?:(?<![\w\-.:\[\]%])|(?<=[^\W0-9A-Fa-f])(?=:))"
    r"(?:[0-9A-Fa-f:.\[\]]|%[0-9A-Za-z._~-]+)++(?![\w-])"
)
# Etapa 1, independente da tokenização: todo `[...]` só de hex, `:`, `.` e zona (`%eth0`)
# é candidato, não importa o que vem antes (rótulo, `:`, `=`, `@`, `//`, letra). É o
# host IPv6 de URL (RFC 3986). Quem decide é o `ipaddress`: `[abc]` e `a[href]` não são IP.
RE_COLCHETES_IP = re.compile(r"\[((?:[0-9A-Fa-f:.]|%[0-9A-Za-z._~-]+)++)\]")
RE_CPF = re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b")
RE_CNPJ = re.compile(r"\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b")
RE_TELEFONE = re.compile(r"\(?\b\d{2}\)?\s?9?\d{4}-?\d{4}\b")
RE_SEGREDO = re.compile(
    r"sk-[\w-]{8,}|api[_-]?key\s*[=:]|BEGIN [A-Z ]*PRIVATE KEY", re.I
)


def host_reservado(host: str) -> bool:
    """Domínio reservado ou IP de documentação.

    O IPv6 é normalizado sem a zona e só passa dentro de 2001:db8::/32 ou 3fff::/20;
    IPv4-mapped, NAT64 e 6to4 ficam fora. Um IPv4 escrito no fim do IPv6 (notação
    mista) também precisa estar numa rede da RFC 5737.
    """
    host = host.lower().rstrip(".")
    endereco = host.partition("%")[0]
    try:
        ip = ipaddress.ip_address(endereco)
    except ValueError:
        return host.endswith(SUFIXOS_RESERVADOS) or any(
            host == d or host.endswith(f".{d}") for d in DOMINIOS_RESERVADOS
        )
    embutido = RE_IPV4.search(endereco) if ip.version == 6 else None
    return any(ip in rede for rede in REDES_DOCUMENTACAO) and (
        embutido is None or host_reservado(embutido[0])
    )


def _subcandidatos(token: str) -> list[str]:
    """O token, o conteúdo de cada `[...]` e cada pedaço fora deles, cada um também
    sem `.`/`:` nas pontas (fim de frase, separador) e sem a última `:parte` (porta)."""
    pedacos = [
        token,
        *re.findall(r"\[([^\[\]]*)\]", token),
        *re.split(r"[\[\]]", token),
    ]
    return [
        v
        for p in pedacos
        for v in (
            p,
            p.rstrip("."),
            p.rstrip(":"),
            p.rstrip(".:"),
            p.lstrip(".:"),
            p.strip(".:"),
            p.rpartition(":")[0],
        )
    ]


def _e_ip(candidato: str) -> bool:
    try:
        ipaddress.ip_address(candidato.partition("%")[0])
    except ValueError:
        return False
    return True


def literais_ip(texto: str) -> list[str]:
    """IPv4 e IPv6 literais do texto, em qualquer notação que o `ipaddress` aceite."""
    ips = RE_IPV4.findall(texto)
    ips += [c for c in RE_COLCHETES_IP.findall(texto) if _e_ip(c)]
    for token in RE_TOKEN_IP.findall(texto):
        ips += [v for v in _subcandidatos(token) if _e_ip(v)]
    return list(dict.fromkeys(ips))


def violacoes_ef10(texto: str) -> list[str]:
    """Achados que reprovam uma fixture pelo padrão de docs/engenharia/testes.md."""
    achados = []
    for dominio in RE_EMAIL.findall(texto):
        if not host_reservado(dominio):
            achados.append(f"e-mail fora de domínio reservado: @{dominio}")
    sem_emails = RE_EMAIL.sub(" ", texto)
    for ip in literais_ip(sem_emails):
        if not host_reservado(ip):
            achados.append(f"IP fora das redes de documentação: {ip}")
    for url in RE_URL.findall(RE_IPV4.sub(" ", sem_emails)):
        host = urlsplit(url if "://" in url else f"https://{url}").hostname or ""
        arquivo = re.fullmatch(r"[\w-]+\.(html|csv|toml|md|py|txt)", host)
        if "." in host and not arquivo and not host_reservado(host):
            achados.append(f"domínio não reservado: {host}")
    for nome, regex in (
        ("CPF", RE_CPF),
        ("CNPJ", RE_CNPJ),
        ("telefone", RE_TELEFONE),
        ("segredo", RE_SEGREDO),
    ):
        if regex.search(texto):
            achados.append(f"{nome} em fixture")
    return achados


def _arquivos_fixture():
    return sorted(p for p in FIXTURES.rglob("*") if p.is_file())


def test_fixtures_sinteticas_seguem_padrao_ef10():
    arquivos = _arquivos_fixture()
    assert {p.name for p in arquivos} >= {
        "lote-1.csv",
        "portfolio.csv",
        "sites.toml",
        "README.md",
    }
    for arquivo in arquivos:
        texto = arquivo.read_text(encoding="utf-8")
        assert violacoes_ef10(texto) == [], arquivo.relative_to(RAIZ)


@pytest.mark.parametrize(
    ("texto", "achado"),
    [
        (
            "https://loja-ficticia.internal/",
            "domínio não reservado: loja-ficticia.internal",
        ),
        (
            "contato@empresa-ficticia.internal",
            "e-mail fora de domínio reservado: @empresa-ficticia.internal",
        ),
        ("https://198.18.0.1/", "IP fora das redes de documentação: 198.18.0.1"),
        ("https://10.0.0.1/", "IP fora das redes de documentação: 10.0.0.1"),
        ("http://[::1]:8000/", "IP fora das redes de documentação: ::1"),
        (
            "https://[2001:2::1111]/",
            "IP fora das redes de documentação: 2001:2::1111",
        ),
        ("servidor fe80::1 na rede", "IP fora das redes de documentação: fe80::1"),
        ("CPF 000.000.000-00", "CPF em fixture"),
        ("CNPJ 00.000.000/0000-00", "CNPJ em fixture"),
        ("Ligue (00) 90000-0000", "telefone em fixture"),
        # Montado em tempo de execução para não virar achado do gitleaks.
        ("OPENAI_" + "API_KEY=" + "sk-" + "x" * 12, "segredo em fixture"),
    ],
)
def test_validador_ef10_reprova_dado_real(texto, achado):
    assert achado in violacoes_ef10(texto)


def test_validador_ef10_aceita_dominios_e_redes_reservados():
    texto = (
        "https://a.example.com/ b.example.org c.example.net/x https://d.test/ "
        "contato@e.example.com https://192.0.2.10/ pagina.html "
        "https://198.51.100.7/ https://203.0.113.9/ "
        "https://[2001:db8::10]/ 2001:db8:1::5 http://[3fff:0:1::2]:8080/ 10:30:00"
    )
    assert violacoes_ef10(texto) == []


@pytest.mark.parametrize(
    "literal",
    [
        # IPv4-mapped, NAT64 e 6to4 com o IPv4 de documentação embutido.
        "0:0:0:0:0:ffff:192.0.2.1",
        "::ffff:192.0.2.1",
        "::ffff:0:192.0.2.1",
        "64:ff9b:0:0:0:0:198.51.100.7",
        "64:ff9b::198.51.100.7",
        "2002:c000:0201::1",
        # Maiúsculas, comprimido e IPv4 embutido fora da RFC 5737.
        "0:0:0:0:0:FFFF:203.0.113.9",
        "::FFFF:C000:0201",
        "::ffff:100.64.0.1",
        "2001:DB8::198.18.0.1",
        "2001:db8:0:0:0:0:198.18.0.1",
        # Com zona.
        "fe80::1%eth0",
        "fe80::1%25eth0",
    ],
)
@pytest.mark.parametrize("molde", ["{}", "[{}]", "https://[{}]:8080/"])
def test_issue_9_validador_ef10_reprova_ipv6_misto_fora_da_documentacao(literal, molde):
    achado = f"IP fora das redes de documentação: {literal}"
    assert achado in violacoes_ef10(f"x {molde.format(literal)} y")


@pytest.mark.parametrize(
    "literal",
    [
        "2001:DB8::1",
        "2001:db8::192.0.2.1",
        "2001:db8:0:0:0:0:198.51.100.7",
        "2001:db8::1%eth0",
        "2001:db8::1%25eth0",
        "3FFF:0:0:0:0:0:0:1",
        "3fff::203.0.113.9",
        "3fff::",
    ],
)
@pytest.mark.parametrize("molde", ["{}", "[{}]", "https://[{}]:8080/"])
def test_issue_9_validador_ef10_aceita_ipv6_de_documentacao_em_toda_notacao(
    literal, molde
):
    texto = f"x {molde.format(literal)} y"
    assert violacoes_ef10(texto) == []
    assert literal in literais_ip(texto)  # aceito porque foi visto, não ignorado


MOLDES_IP = ["{}", "[{}]", "https://[{}]:8080/", "Servidor {}.", "({})"]


@pytest.mark.parametrize(
    "literal",
    [
        # Caso de regressão: um único `::`, só no início ou só no fim, com 8 grupos.
        "::1:2:3:4:5:6:7",
        "1:2:3:4:5:6:7::",
        "::A:B:C:D:E:F:1",
        "AB:CD:EF:12:34:56:78::",
        "::1:2:3:4:5:6:7%eth0",
        "1:2:3:4:5:6:7::%25eth0",
    ],
)
@pytest.mark.parametrize("molde", MOLDES_IP)
def test_issue_9_validador_ef10_reprova_ipv6_comprimido_nas_pontas(literal, molde):
    achado = f"IP fora das redes de documentação: {literal}"
    assert achado in violacoes_ef10(f"x {molde.format(literal)} y")


@pytest.mark.parametrize(
    "literal",
    [
        "2001:db8:1:2:3:4:5::",
        "2001:DB8:A:B:C:D:E::",
        "3fff:1:2:3:4:5:6::",
        "3fff:1:2:3:4:5:6::%eth0",
    ],
)
@pytest.mark.parametrize("molde", MOLDES_IP)
def test_issue_9_validador_ef10_aceita_documentacao_comprimida_no_fim(literal, molde):
    texto = f"x {molde.format(literal)} y"
    assert violacoes_ef10(texto) == []
    assert literal in literais_ip(texto)


@pytest.mark.parametrize(
    "texto", ["às 10:30:00.", "versão 3.12.3", "a:b:c", "de 9:00 às 18:00", "nota 9.5"]
)
def test_issue_9_validador_ef10_nao_ve_ip_onde_nao_ha(texto):
    assert literais_ip(texto) == [] and violacoes_ef10(texto) == []


SELETORES_CSS = [
    "::before",
    "::after",
    ".card::before",
    "nav.a::b",
    "ul a::b-item",
    ":root",
    "::selection",
    "a:hover",
    "div::first-line",
    "li:first-child::after",
]


@pytest.mark.parametrize("seletor", SELETORES_CSS)
def test_issue_9_validador_ef10_ignora_seletores_css(seletor):
    texto = f"<style>{seletor} {{ color: red; }}</style>"
    assert literais_ip(texto) == [] and violacoes_ef10(texto) == []


def test_issue_9_fixture_html_com_pseudo_elemento_css_passa():
    # Caso de regressão: só acrescentar `.card::before` a uma fixture válida a reprovava.
    pagina = (FIXTURES / "sites" / "aurora-moda.html").read_text(encoding="utf-8")
    estilo = "<style>.card::before { color: red; }</style>"
    assert violacoes_ef10(pagina.replace("</head>", f"{estilo}</head>", 1)) == []
    assert violacoes_ef10(pagina + estilo) == []


# IPv6 colado a pontuação continua sendo visto, inclusive com letra hex nas pontas.
MOLDES_PONTUACAO = [
    *MOLDES_IP,
    '"{}"',
    "'{}'",
    "<{}>",
    "{}, z",
    "{};",
    "={}",
    "host:{}",
]


@pytest.mark.parametrize("literal", ["abcd::1", "1::abcd", "ABCD::EF", "fe80::a%eth0"])
@pytest.mark.parametrize("molde", MOLDES_PONTUACAO)
def test_issue_9_validador_ef10_ve_ipv6_colado_a_pontuacao(literal, molde):
    texto = f"x {molde.format(literal)} y"
    assert f"IP fora das redes de documentação: {literal}" in violacoes_ef10(texto)


@pytest.mark.parametrize("literal", ["2001:db8::abcd", "3fff::a"])
@pytest.mark.parametrize("molde", MOLDES_PONTUACAO)
def test_issue_9_validador_ef10_ve_documentacao_colada_a_pontuacao(literal, molde):
    texto = f"x {molde.format(literal)} y"
    assert violacoes_ef10(texto) == [] and literal in literais_ip(texto)


# IPv6 entre colchetes (host de URL, RFC 3986) é visto seja qual for o prefixo.
COLCHETES_FORA = [
    "<!-- source:[::1]:8080 -->",  # caso de regressão
    "source:[::1]:8080",
    "host=[::1]",
    "x@[fe80::1]",
    "http://[2001:db9::1]:80/",
    "label[::1]",
    "//[abcd::1]",
    "a:[fe80::1%eth0]:9",
    "_[::ffff:100.64.0.1]",
    "-[1::abcd]",
]


@pytest.mark.parametrize("texto", COLCHETES_FORA)
def test_issue_9_validador_ef10_ve_ipv6_entre_colchetes_com_qualquer_prefixo(texto):
    assert any(
        a.startswith("IP fora das redes de documentação") for a in violacoes_ef10(texto)
    )


@pytest.mark.parametrize(
    ("texto", "literal"),
    [
        ("[2001:db8::1]", "2001:db8::1"),
        ("source:[2001:db8::1]:8080", "2001:db8::1"),
        ("label[3fff::a]", "3fff::a"),
        ("x@[2001:db8::1%eth0]", "2001:db8::1%eth0"),
    ],
)
def test_issue_9_validador_ef10_aceita_documentacao_entre_colchetes(texto, literal):
    assert violacoes_ef10(texto) == [] and literal in literais_ip(texto)


@pytest.mark.parametrize(
    "texto",
    [
        "a[href] { color: red }",
        "input[type=text]",
        'a[data-x="1"]::after',
        "a[abcd]",
        "[abc]",
        "li[id=cafe]",
        "ul[:hover]",
        "x[a:b]",
    ],
)
def test_issue_9_validador_ef10_ignora_colchetes_de_seletor_css(texto):
    assert literais_ip(texto) == [] and violacoes_ef10(texto) == []


def test_issue_9_fixtures_reprovam_o_caso_de_regressao_em_qualquer_arquivo():
    # Cada fixture é válida; com o comentário de regressão acrescentado, reprova.
    comentario = "\n<!-- source:[::1]:8080 -->\n"
    for arquivo in _arquivos_fixture():
        texto = arquivo.read_text(encoding="utf-8")
        assert violacoes_ef10(texto) == [], arquivo.relative_to(RAIZ)
        assert "IP fora das redes de documentação: ::1" in violacoes_ef10(
            texto + comentario
        ), arquivo.relative_to(RAIZ)


def _formas_ipv6(grupos, aleatorio):
    """Todas as compressões válidas de 8 grupos, com e sem zeros à esquerda e caixa."""
    trechos = []
    for i in range(8):
        for j in range(i + 1, 9):
            if all(g == 0 for g in grupos[i:j]):
                trechos.append((i, j))
    formas = []
    for largura in ("x", "04x"):
        texto = [format(g, largura) for g in grupos]
        candidatas = [":".join(texto)] + [
            ":".join(texto[:i]) + "::" + ":".join(texto[j:]) for i, j in trechos
        ]
        formas += candidatas + [c.upper() for c in candidatas]
    endereco = ipaddress.IPv6Address(":".join(f"{g:x}" for g in grupos))
    assert all(ipaddress.IPv6Address(f) == endereco for f in formas)
    moldes = [m for m in MOLDES_PONTUACAO if m != "host:{}"]  # `host:::1` é ambíguo
    return [(f, aleatorio.choice(moldes)) for f in dict.fromkeys(formas)]


def _grupos_aleatorios(aleatorio, prefixo=()):
    grupos = list(prefixo) + [
        aleatorio.choice((0, 0, aleatorio.randrange(1, 0x10000)))
        for _ in range(8 - len(prefixo))
    ]
    if not prefixo and aleatorio.random() < 0.5:
        grupos[0] = 0  # `::` no início, caso de regressão
    if aleatorio.random() < 0.5:
        grupos[-1] = 0  # `::` no fim, caso de regressão
    return grupos


def test_issue_9_propriedade_ipv6_fora_da_documentacao_sempre_reprova():
    aleatorio = random.Random(16)  # noqa: S311 — gerador de teste com seed fixa.
    redes = [r for r in REDES_DOCUMENTACAO if r.version == 6]
    vistos, moldes_com_letra = 0, set()
    while vistos < 300:
        grupos = _grupos_aleatorios(aleatorio)
        endereco = ipaddress.IPv6Address(":".join(f"{g:x}" for g in grupos))
        if any(endereco in r for r in redes):
            continue
        vistos += 1
        for forma, molde in _formas_ipv6(grupos, aleatorio):
            achado = f"IP fora das redes de documentação: {forma}"
            assert achado in violacoes_ef10(f"x {molde.format(forma)} y"), forma
            if forma[0] in "abcdefABCDEF" or forma[-1] in "abcdefABCDEF":
                moldes_com_letra.add(molde)
    # Letra hex na ponta foi exercitada em todos os moldes de pontuação.
    assert len(moldes_com_letra) == len(MOLDES_PONTUACAO) - 1


def test_issue_9_propriedade_ipv6_de_documentacao_sempre_passa():
    aleatorio = random.Random(1016)  # noqa: S311 — gerador de teste com seed fixa.
    for i in range(300):
        prefixo = (0x2001, 0x0DB8) if i % 2 else (0x3FFF, aleatorio.randrange(0x1000))
        grupos = _grupos_aleatorios(aleatorio, prefixo)
        for forma, molde in _formas_ipv6(grupos, aleatorio):
            texto = f"x {molde.format(forma)} y"
            assert violacoes_ef10(texto) == [], forma
            assert forma in literais_ip(texto), forma


PREFIXOS_COLCHETES = [
    "",
    " ",
    "source:",
    "host=",
    "x@",
    "http://",
    "label",
    "a",
    "_",
    "-",
    ".",
    "x:",
    '"',
    "<!-- ",
]
SUFIXOS_COLCHETES = ["", ":8080", ":80/", " -->", ".", ",", '"']


def _linha_com_colchetes(aleatorio, endereco):
    return (
        aleatorio.choice(PREFIXOS_COLCHETES)
        + "["
        + endereco
        + "]"
        + aleatorio.choice(SUFIXOS_COLCHETES)
    )


def test_issue_9_propriedade_colchetes_misturados_a_seletores_css():
    aleatorio = random.Random(2016)  # noqa: S311 — gerador de teste com seed fixa.
    seletores = [*SELETORES_CSS, "a[href]", "input[type=text]", "a[abcd]", "[abc]"]
    redes = [r for r in REDES_DOCUMENTACAO if r.version == 6]
    for _ in range(300):
        linhas, fora = [], set()
        for _ in range(aleatorio.randrange(1, 6)):
            if aleatorio.random() < 0.5:
                linhas.append(aleatorio.choice(seletores) + " { color: red; }")
                continue
            if aleatorio.random() < 0.3:
                grupos = [
                    0x2001,
                    0xDB8,
                    *(aleatorio.randrange(0x10000) for _ in range(6)),
                ]
            else:
                grupos = _grupos_aleatorios(aleatorio)
            forma = aleatorio.choice(_formas_ipv6(grupos, aleatorio))[0]
            endereco = ipaddress.IPv6Address(":".join(f"{g:x}" for g in grupos))
            if not any(endereco in r for r in redes):
                fora.add(endereco)
            linhas.append(_linha_com_colchetes(aleatorio, forma))
        texto = "\n".join(linhas)
        achados = {
            ipaddress.ip_address(a.rpartition(": ")[2].partition("%")[0])
            for a in violacoes_ef10(texto)
            if a.startswith("IP fora das redes de documentação")
        }
        # Todo IP fora da documentação é visto; sem nenhum, nada reprova (seletor ou doc).
        # A leitura de porta pode somar um achado derivado de um endereço já reprovado.
        assert fora <= achados, texto
        assert fora or not achados, texto


def test_manifesto_cobre_todas_as_urls_e_paginas():
    por_lote = {
        csv.name: [
            linha.split(",", 1)[0] for linha in csv.read_text("utf-8").splitlines()[1:]
        ]
        for csv in mb.lotes()
    }
    assert len(por_lote) == 3
    for id_, esperado in MANIFESTO["esperado"].items():
        assert id_ in por_lote[esperado["lote"]], id_
    assert sorted(MANIFESTO["esperado"], key=int) == sorted(
        (i for ids in por_lote.values() for i in ids), key=int
    )
    paginas = {r["pagina"] for r in MANIFESTO["respostas"].values() if r["pagina"]}
    assert paginas == {p.name for p in (FIXTURES / "sites").glob("*.html")}
    assert set(MANIFESTO["ia"]) <= paginas


def test_buscador_sintetico_nao_sai_do_manifesto():
    buscar = mb.buscador()
    assert buscar("https://aurora-moda.example.com/")["status"] == 200
    with pytest.raises(LookupError, match="fora do manifesto"):
        buscar("https://nao-mapeada.example.com/")


# ------------------------------------------------- smoke: pipeline, Raio-X e CSV
@pytest.fixture(scope="module")
def rodada(tmp_path_factory):
    with mb.ia_falsa():
        return mb.rodar_uma(tmp_path_factory.mktemp("baseline"), {})


def test_smoke_pipeline_segue_o_resultado_esperado(rodada):
    registros = {r["id"]: r for r in rodada["registros"]}
    assert rodada["urls_planilhas"] == 11
    for id_, esperado in MANIFESTO["esperado"].items():
        reg = registros[id_]
        assert reg["coleta"]["status_coleta"] == esperado["status_coleta"], id_
        assert reg["liberacao"]["liberadas"] == esperado["liberadas"], id_


def test_smoke_guardrails_de_conteudo_e_travas_de_fit(rodada):
    registros = {r["id"]: r for r in rodada["registros"]}
    assert registros["7"]["guardrails_crawl"]["sinais_erro"]  # G19
    assert registros["8"]["guardrails_crawl"]["injecao_detectada"]  # G20
    fit_clinica = {f["produto"]: f for f in registros["2"]["fit"]}
    assert fit_clinica["Agenda inteligente"]["estado"] == "pontuado"
    assert fit_clinica["Agenda inteligente"]["nota"] == 10
    # Evidência inventada pelo modelo falso anula a nota (trava literal do Fit).
    fit_brisa = {f["produto"]: f for f in registros["5"]["fit"]}
    assert fit_brisa["Painel de indicadores"]["estado"] == "sem_dados"
    assert fit_brisa["Painel de indicadores"]["nota"] is None
    nomes = {f["produto"] for f in registros["1"]["fit"]}
    # A importação reconcilia com o seed do workspace: as ofertas sintéticas entram no Fit.
    assert nomes >= {
        "Atendimento automatizado",
        "Agenda inteligente",
        "Painel de indicadores",
    }


def test_smoke_api_fila_raio_x_e_exportacao(rodada):
    assert rodada["fila"]["resumo"]["total"] == 6  # lote-1.csv
    loja = rodada["loja"]
    assert loja["url_bruta"] == "https://aurora-moda.example.com/"
    assert loja["dimensoes"]["comercial"]["estado"] == "liberada"
    assert loja["dimensoes"]["comercial"]["evidencias"][0]["trecho"] == (
        "Camiseta Aurora por R$ 59,90."
    )
    assert loja["segmento"] == "Moda" and loja["porte"] == "pequeno"
    linhas = rodada["csv"].lstrip(chr(0xFEFF)).splitlines()
    assert len(linhas) == 7
    assert "aurora-moda.example.com" in rodada["csv"]


def _esperar(cliente, id_):
    for _ in range(500):
        tarefa = cliente.get(f"/api/tarefas/{id_}").json()
        if tarefa["estado"] in ("concluida", "falhou"):
            return tarefa
        time.sleep(0.02)
    raise AssertionError("tarefa não terminou")


@pytest.fixture
def cliente_web(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    saida = tmp_path / "saida"
    buscar = mb.buscador()
    verificar_fn, analisar_fn = mb.funcoes_ia()
    tarefas = Tarefas(
        saida,
        fabrica_buscador=lambda: nullcontext(buscar),
        verificar_fn=verificar_fn,
        analisar_fn=analisar_fn,
    )
    with (
        mb.ia_falsa(),
        TestClient(criar_app(saida, dist=tmp_path / "sem-dist", tarefas=tarefas)) as c,
    ):
        yield c, saida


@pytest.mark.integracao
def test_smoke_web_csv_url_portfolio_e_config_ia(cliente_web):
    c, _ = cliente_web
    importado = c.post(
        "/api/portfolio/importar-csv",
        content=(FIXTURES / "portfolio.csv").read_bytes(),
        headers={"content-type": "text/csv"},
    )
    assert importado.status_code == 200, importado.text
    ofertas = {o["nome"] for o in c.get("/api/portfolio").json()}
    assert "Agenda inteligente" in ofertas

    upload = c.post(
        "/api/tarefas/lote/upload",
        files={
            "arquivo": ("lote-1.csv", (FIXTURES / "lotes" / "lote-1.csv").read_bytes())
        },
    )
    assert upload.status_code == 202, upload.text
    assert _esperar(c, upload.json()["id"])["estado"] == "concluida"
    fila = c.get("/api/fila").json()
    assert fila["resumo"]["total"] == 6
    assert c.get("/api/lotes").json()["lotes"][0]["total_urls"] == 6
    exportado = c.get("/api/fila/exportar.csv")
    assert exportado.status_code == 200 and "clinica-horizonte.example.org" in (
        exportado.text
    )

    consulta = c.post(
        "/api/tarefas/consulta", json={"url": "https://nuvemtarefa.example.com/"}
    )
    tarefa = _esperar(c, consulta.json()["id"])
    assert tarefa["estado"] == "concluida", tarefa
    raio_x = c.get(f"/api/lojas/{tarefa['resultado_id']}").json()
    assert raio_x["tipo_negocio"] == "saas"
    assert raio_x["dimensoes"]["comercial"]["estado"] == "liberada"
    assert c.get("/api/config/ia").status_code == 200


# ------------------------------------------------------------ medidor de latência
@pytest.mark.parametrize(
    ("valores", "p", "esperado"),
    [
        ([5.0], 50, 5.0),
        ([1.0, 2.0, 3.0, 4.0], 50, 2.0),
        ([1.0, 2.0, 3.0, 4.0], 95, 4.0),
        (list(map(float, range(1, 101))), 95, 95.0),
    ],
)
def test_percentil_nearest_rank(valores, p, esperado):
    assert mb.percentil(valores, p) == esperado


def test_percentil_sem_amostras_falha():
    with pytest.raises(ValueError, match="sem amostras"):
        mb.percentil([], 50)


def test_medidor_grava_json_e_markdown_com_todas_as_etapas(tmp_path):
    resumo = tmp_path / "resumo.md"
    assert (
        mb.main(
            [
                "--repeticoes",
                "2",
                "--aquecimento",
                "0",
                "--saida",
                str(tmp_path / "baseline"),
                "--anexar-markdown",
                str(resumo),
            ]
        )
        == 0
    )
    dados = json.loads((tmp_path / "baseline" / "latencia.json").read_text("utf-8"))
    assert dados["repeticoes"] == 2 and dados["leads_por_repeticao"] == 11
    assert dados["lotes_por_repeticao"] == 3
    assert dados["metodo_percentil"] == "nearest-rank"
    assert list(dados["etapas"]) == [*mb.ETAPAS_SIFT, *mb.ETAPAS_SCRIPT]
    for nome, etapa in dados["etapas"].items():
        assert etapa["amostras"] == 2, nome
        assert 0 <= etapa["p50_ms"] <= etapa["p95_ms"] <= etapa["max_ms"], nome
    assert dados["etapas"]["coleta"]["execucoes_por_rodada"] == 11
    tabela = resumo.read_text(encoding="utf-8")
    assert "| `verificacao` | 11 | 2 |" in tabela
    assert tabela == (tmp_path / "baseline" / "latencia.md").read_text("utf-8")


def _alterar_metricas(monkeypatch, repeticao, lote, alterar):
    """Altera as métricas EF.16 de um lote numa repetição; o pipeline segue real."""
    original = mb._processar_lote

    def processar(csv, saida, pasta, portfolio):
        total, registros, metricas = original(csv, saida, pasta, portfolio)
        if saida.parent.name == repeticao and csv.name == lote:
            alterar(metricas["etapas"])
        return total, registros, metricas

    monkeypatch.setattr(mb, "_processar_lote", processar)


def test_issue_9_medidor_falha_quando_lote_omite_etapa(monkeypatch):
    # Canário do QA: só `coleta` do lote 2 some na primeira repetição.
    _alterar_metricas(monkeypatch, "rep-0", "lote-2.csv", lambda e: e.pop("coleta"))
    with pytest.raises(RuntimeError, match=r"lote-2\.csv.*coleta"):
        mb.medir(2, aquecimento=0)


def test_issue_9_medidor_falha_quando_execucoes_divergem_entre_repeticoes(
    monkeypatch,
):
    def menos_execucoes(etapas):
        etapas["verificacao"]["execucoes"] -= 1

    _alterar_metricas(monkeypatch, "rep-1", "lote-2.csv", menos_execucoes)
    with pytest.raises(RuntimeError, match=r"repetição 1.*verificacao"):
        mb.medir(2, aquecimento=0)


def test_issue_9_medidor_compara_com_o_aquecimento(monkeypatch):
    # Com uma única repetição medida, o aquecimento serve de referência.
    _alterar_metricas(
        monkeypatch, "rep-0", "lote-3.csv", lambda e: e["analise"].update(execucoes=1)
    )
    with pytest.raises(RuntimeError, match=r"repetição 0.*analise"):
        mb.medir(1, aquecimento=1)


def test_medidor_rejeita_repeticoes_invalidas():
    with pytest.raises(SystemExit):
        mb.main(["--repeticoes", "0"])
