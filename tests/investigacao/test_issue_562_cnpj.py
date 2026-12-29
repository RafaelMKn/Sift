"""#562, regra 3: o CNPJ do alvo em qualquer parte da página lida liga a leitura a ele.

Só dados sintéticos, sem rede.
"""

import html
import json
import random
import sys
import tracemalloc
import unicodedata
from functools import cache
from types import SimpleNamespace
from urllib.parse import quote

import pytest
from duravel_sintetico import WS
from test_investigacao_servico import B, C, Servidor, servico, site
from test_issue_477_leitura import (
    CRIADO_EM,
    FILIAL,
    do_run,
    empresa_de,
    empresa_do_beta_antigo,
    ler_antes,
    recusada,
)
from test_issue_477_pagina_apagada import apagadas, guardadas
from test_issue_477_porta import P2, abrir, apagar, iniciar, nova_prospeccao
from test_issue_562_descarte import com_o_telefone
from test_qualificacao_servico import CNPJ, OUTRO_CNPJ, TELEFONE, Cenario, pagina

from raio_x.db import sqlite_exclusao as banco
from raio_x.empresas import Alvo
from raio_x.execucao import exclusao_contato
from raio_x.execucao.exclusao_contato import cnpjs_da_pagina, desfazer_exclusao

pytestmark = pytest.mark.integracao

ESCRITO = f"{CNPJ[:2]}.{CNPJ[2:5]}.{CNPJ[5:8]}/{CNPJ[8:12]}-{CNPJ[12:]}"
_BARRA = "\\"
GRUPOS = [CNPJ[:2], CNPJ[2:5], CNPJ[5:8], CNPJ[8:12], CNPJ[12:]]
RAIZES = {CNPJ[:8]}
# Leva o que vem depois para além dos primeiros 100 mil caracteres.
_LONGE = "x " * 49_000
_COMPACTA = json.dumps(GRUPOS, separators=(",", ":"))
# Cada parte da página, com o lugar do CNPJ.
MOLDES = {
    "texto": "<p>CNPJ %s</p>",
    "atributo": '<div title="%s"></div>',
    "comentario": "<!-- %s -->",
    "dado-estruturado": (
        '<script type="application/ld+json">{"@type":"Store","taxID":"%s"}</script>'
    ),
    "script": '<script>var l={"cnpj":"%s"}</script>',
    "meta": '<meta name="cnpj" content="%s">',
    "link": '<a href="/empresas?c=%s">ficha</a>',
    "json": '<script type="application/json">{"cnpj":"%s"}</script>',
    "atributo-com-json": '<div data-l=\'{"cnpj":"%s"}\'></div>',
}
# As partes em que o texto fica entre as aspas de um atributo.
_DE_ATRIBUTO = {"atributo", "meta", "link", "atributo-com-json"}
# Uma escrita por parte, que vai de ponta a ponta.
POR_PARTE = {
    "texto": MOLDES["texto"] % ESCRITO.replace(".", "\xb7"),
    "atributo": MOLDES["atributo-com-json"] % ESCRITO.replace("/", _BARRA + "/"),
    "comentario": MOLDES["comentario"] % ESCRITO.replace("/", _BARRA + "u002F"),
    "dado-estruturado": MOLDES["dado-estruturado"]
    % ESCRITO.replace("/", _BARRA * 2 + "/"),
    "script": MOLDES["script"] % ESCRITO.replace("/", _BARRA + "/"),
    "texto-2": MOLDES["texto"] % f"{_LONGE}{ESCRITO[:15]}{'-' * 3000}{CNPJ[12:]}",
    "atributo-2": f'<div data-l="{html.escape(json.dumps({"c": _COMPACTA}))}"></div>',
    "script-2": f"<script>var l={json.dumps(GRUPOS)}</script>",
}
# Um sinal do CNPJ como está e como HTML, endereço, JSON e JavaScript o escrevem.
_FORMAS = [
    "{c}",
    _BARRA + "{c}",
    _BARRA + "u{o:04x}",
    _BARRA + "u{o:04X}",
    _BARRA + "u{{{o:x}}}",
    _BARRA + "u{{00{o:X}}}",
    _BARRA + "x{o:02x}",
    _BARRA + "{o:o}",
    "%{o:02X}",
    "%u{o:04X}",
    "&#{o};",
    "&#x{o:x};",
]


def _endereco(texto):
    return quote(texto, safe="")


def _entidades(texto):
    return "".join(c if c.isalnum() else f"&#{ord(c)};" for c in texto)


def _barras(texto):
    return texto.replace(_BARRA, _BARRA * 2)


# Como um site escreve um texto: como está, pelo HTML, pelo endereço e pelo JSON.
_CODIFICADORES = {
    "como-esta": str,
    "html": html.escape,
    "endereco": _endereco,
    "json": lambda texto: json.dumps(texto)[1:-1],
}


# Codificações uma dentro da outra, aplicadas da esquerda para a direita.
_CODIFICACOES = [
    (),
    (_endereco,),
    (_entidades,),
    (_barras,),
    (_entidades, _endereco),
    (_endereco, _entidades),
    (_endereco, _barras),
    (_barras, _entidades, _barras),
    (_endereco,) * 3,
    (_endereco,) * 4,
]


def _codificado(texto, codificacoes):
    for codificar in codificacoes:
        texto = codificar(texto)
    return texto


def _em_metades(escrito):
    """Os dígitos em negrito matemático, cada um escrito pelo JSON em duas metades."""
    return "".join(
        f"{_BARRA}ud835{_BARRA}u{0xDFCE + int(c):04x}" if c.isdigit() else c
        for c in escrito
    )


@cache
def _categorias():
    """Um caractere de cada categoria Unicode e todos os invisíveis (Cf)."""
    um_de_cada, invisiveis = {}, set()
    for i in range(sys.maxunicode + 1):
        if not 0xD800 <= i <= 0xDFFF:
            c = chr(i)
            um_de_cada[unicodedata.category(c)] = c
            if unicodedata.category(c) == "Cf":
                invisiveis.add(c)
    return um_de_cada, invisiveis


@cache
def _sinais():
    """Cada ASCII que não é letra nem dígito, um de cada categoria Unicode que não é de
    número e letras com acento."""
    um_de_cada, _ = _categorias()
    sinais = [c for c in map(chr, range(128)) if not c.isalnum()]
    sinais += [c for categoria, c in um_de_cada.items() if categoria[0] != "N"]
    # A barra invertida colada a um dígito é um código, pela regra: leva um espaço depois.
    return [c + " " if c == _BARRA else c for c in [*sinais, "é", "ç"]]


def _entre(lacunas):
    """Os dígitos do CNPJ, com um texto de `lacunas` depois de cada um, menos do último."""
    return "".join(d + s for d, s in zip(CNPJ, [*lacunas, ""], strict=True))


def _largos(digitos):
    """Os dígitos de largura cheia, como algumas páginas os escrevem."""
    return "".join(chr(0xFF10 + int(c)) for c in digitos)


def _pagina_sintetica(tamanho):
    """Página sintética de teste, sorteada com semente fixa."""
    sorteio = random.Random(5)  # noqa: S311 - semente fixa, sem segredo

    def digito():
        return str(sorteio.randrange(10))

    partes, total = [], 0
    while total < tamanho:
        parte = "".join(digito() + " " for _ in range(8))
        parte += f"<{digito()}<{digito()}>%252525253{digito()} "
        parte += f"&#38;#38;#38;#38;#4{sorteio.choice('89')}; "
        partes.append(parte)
        total += len(parte)
    return "".join(partes)[:tamanho]


class EmTexto(Servidor):
    """O site responde em texto simples, uma página que o Sift não guarda."""

    def __call__(self, req):
        resposta = super().__call__(req)
        resposta.headers["content-type"] = "text/plain; charset=ISO-8859-1"
        return resposta


@pytest.mark.parametrize("parte", POR_PARTE.values(), ids=list(POR_PARTE))
def test_issue_562_leitura_nova_com_o_cnpj_do_alvo_na_pagina_e_recusada(
    tmp_path, parte
):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        [run] = nova_prospeccao(arm, P2, (7,))
    apagar(tmp_path, c.alvo)
    with abrir(tmp_path) as arm:
        antes = guardadas(arm)
        rede = Servidor(**{C: f"{parte}<p>Atendimento pelo {TELEFONE}</p>"})
        s = servico(arm, rede, agora=c.agora, ia_com_limite=True)
        iniciar(s, P2, site(7, C))
        s.executar(run)
        recusada(s, run)
        assert rede.pedidos
        assert guardadas(arm) == antes and not com_o_telefone(arm)


@pytest.mark.parametrize("parte", POR_PARTE.values(), ids=list(POR_PARTE))
def test_issue_562_leitura_reaproveitada_com_o_cnpj_do_alvo_na_pagina_e_recusada(
    tmp_path, parte
):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        rede = Servidor(**{C: f"{parte}<p>Recepção: (11) 5555-0142</p>"})
        lida = ler_antes(arm, c, 8, C, rede)
        [run] = nova_prospeccao(arm, P2, (7,))
    apagar(tmp_path, c.alvo)
    with abrir(tmp_path) as arm:
        assert lida in guardadas(arm)  # sem o contato do alvo, ficou
        rede = Servidor()
        s = servico(arm, rede, agora=c.agora)
        iniciar(s, P2, site(7, C))
        s.executar(run)
        recusada(s, run)
        assert not rede.pedidos  # veio do reúso
        assert lida not in guardadas(arm) and lida in apagadas(arm)


@pytest.mark.parametrize("parte", ["atributo", "script"])
def test_issue_562_outro_cnpj_em_pagina_que_cita_o_do_alvo_continua_aceito(
    tmp_path, parte
):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        [run] = nova_prospeccao(arm, P2, (7,), cnpj=OUTRO_CNPJ)
    apagar(tmp_path, c.alvo)
    with abrir(tmp_path) as arm:
        dela = pagina(taxID=OUTRO_CNPJ, telephone="(11) 5555-0133")
        rede = Servidor(**{C: POR_PARTE[parte] + dela})
        s = servico(arm, rede, agora=c.agora, ia_com_limite=True)
        iniciar(s, P2, site(7, C))
        s.executar(run)
        assert s.ler(run).estado == "concluida"
        assert rede.pedidos and do_run(arm, run)


def test_issue_562_outro_cnpj_na_leitura_reaproveitada_continua_aceito(tmp_path):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        dela = pagina(taxID=OUTRO_CNPJ, telephone="(11) 5555-0133")
        rede = Servidor(**{C: POR_PARTE["script"] + dela})
        lida = ler_antes(arm, c, 8, C, rede)
        [run] = nova_prospeccao(arm, P2, (7,), cnpj=OUTRO_CNPJ)
    apagar(tmp_path, c.alvo)
    with abrir(tmp_path) as arm:
        rede = Servidor()
        s = servico(arm, rede, agora=c.agora)
        iniciar(s, P2, site(7, C))
        s.executar(run)
        assert s.ler(run).estado == "concluida"
        assert not rede.pedidos  # veio do reúso
        assert lida in guardadas(arm)


def test_issue_562_empresa_liberada_com_o_cnpj_na_pagina_continua_aceita(tmp_path):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        empresa = empresa_de(arm, c.alvo)
        [run] = nova_prospeccao(arm, P2, (7,))
    apagar(tmp_path, empresa)
    desfazer_exclusao(tmp_path, WS, empresa, autor="Pessoa")
    with abrir(tmp_path) as arm:
        rede = Servidor(**{C: POR_PARTE["texto"] + "<p>Loja aberta.</p>"})
        s = servico(arm, rede, agora=c.agora, ia_com_limite=True)
        iniciar(s, P2, site(7, C))
        s.executar(run)
        assert s.ler(run).estado == "concluida"
        assert rede.pedidos and do_run(arm, run)


def test_issue_562_empresa_liberada_na_leitura_reaproveitada_continua_aceita(tmp_path):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        empresa = empresa_de(arm, c.alvo)
        rede = Servidor(**{C: POR_PARTE["script"] + "<p>Loja aberta.</p>"})
        lida = ler_antes(arm, c, 8, C, rede)
        [run] = nova_prospeccao(arm, P2, (7,))
    apagar(tmp_path, empresa)
    desfazer_exclusao(tmp_path, WS, empresa, autor="Pessoa")
    with abrir(tmp_path) as arm:
        rede = Servidor()
        s = servico(arm, rede, agora=c.agora)
        iniciar(s, P2, site(7, C))
        s.executar(run)
        assert s.ler(run).estado == "concluida"
        assert not rede.pedidos  # veio do reúso
        assert lida in guardadas(arm)


@pytest.mark.parametrize(
    "cnpj, recusa",
    [
        pytest.param(FILIAL, True, id="verificador-certo"),
        pytest.param(
            FILIAL[:-1] + str((int(FILIAL[-1]) + 1) % 10),
            False,
            id="verificador-errado",
        ),
    ],
)
def test_issue_562_na_empresa_excluida_so_o_cnpj_com_verificador_certo_liga(
    tmp_path, cnpj, recusa
):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        empresa = empresa_de(arm, c.alvo)
        [run] = nova_prospeccao(arm, P2, (7,))
    apagar(tmp_path, empresa)
    with abrir(tmp_path) as arm:
        rede = Servidor(**{C: f"<p>CNPJ {cnpj}</p><p>Loja aberta.</p>"})
        s = servico(arm, rede, agora=c.agora, ia_com_limite=True)
        iniciar(s, P2, site(7, C))
        s.executar(run)
        assert rede.pedidos
        if recusa:
            recusada(s, run)
        else:
            assert s.ler(run).estado == "concluida" and do_run(arm, run)


def test_issue_562_o_cnpj_do_alvo_dividido_no_texto_da_pagina_liga_a_leitura(tmp_path):
    dividido = (
        f'<p>CNPJ <a href="/x">{ESCRITO[:3]}</a> <script>a()</script>'
        f"{ESCRITO[3:7]} {ESCRITO[7:]}</p>"
    )
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        [run] = nova_prospeccao(arm, P2, (7,))
    apagar(tmp_path, c.alvo)
    with abrir(tmp_path) as arm:
        rede = Servidor(**{C: dividido + "<p>Loja aberta.</p>"})
        s = servico(arm, rede, agora=c.agora, ia_com_limite=True)
        iniciar(s, P2, site(7, C))
        s.executar(run)
        recusada(s, run)


def test_issue_562_pagina_que_o_sift_nao_guarda_nao_liga_a_leitura(tmp_path):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        [run] = nova_prospeccao(arm, P2, (7,))
    apagar(tmp_path, c.alvo)
    with abrir(tmp_path) as arm:
        rede = EmTexto(**{C: f'<img alt="CNPJ {ESCRITO}">'})
        s = servico(arm, rede, agora=c.agora, ia_com_limite=True)
        iniciar(s, P2, site(7, C))
        s.executar(run)
        assert s.ler(run).estado == "concluida"
        assert rede.pedidos and not do_run(arm, run)


def test_issue_562_o_cnpj_do_alvo_e_achado_em_cada_parte_com_cada_escrita():
    sumidos = []
    for forma in _FORMAS:
        escrito = "".join(
            c if c.isdigit() else forma.format(c=c, o=ord(c)) for c in ESCRITO
        )
        for n, codificacoes in enumerate(_CODIFICACOES):
            codificado = _codificado(escrito, codificacoes)
            sumidos += [
                (forma, n, parte)
                for parte, molde in MOLDES.items()
                if CNPJ not in cnpjs_da_pagina(molde % codificado, RAIZES)
            ]

    assert sumidos == []


def test_issue_562_o_cnpj_do_alvo_com_qualquer_quantidade_de_sinais_e_achado():
    sumidos = [
        (ascii(c), k, nome, parte)
        for c in _sinais()
        for k in (1, 3, 40)
        for nome, codificar in _CODIFICADORES.items()
        for parte, molde in MOLDES.items()
        if CNPJ not in cnpjs_da_pagina(molde % codificar((c * k).join(CNPJ)), RAIZES)
    ]
    sumidos += [
        (letra, parte)
        for letra in "nrtbfv"
        for parte, molde in MOLDES.items()
        if CNPJ
        not in cnpjs_da_pagina(
            molde % (_BARRA + letra).join((CNPJ[:8], CNPJ[8:])), RAIZES
        )
    ]

    assert sumidos == []


def test_issue_562_o_cnpj_do_alvo_com_sinais_misturados_e_achado():
    sinais = _sinais()
    escritos = [
        # Todos na mesma lacuna, e repartidos pelas treze.
        CNPJ[:8] + "".join(sinais) + CNPJ[8:],
        _entre(["".join(sinais[i::13]) for i in range(13)]),
        # Uma letra com acento numa lacuna e a barra invertida em outra.
        _entre(["ç", _BARRA, *[""] * 11]),
        # As mesmas duas como o `escape()` do JavaScript escreve.
        _entre(["%u00E7", "%u005C", *[""] * 11]),
        # A barra escapada entre espaços, também em duas e em quatro camadas.
        *[ESCRITO.replace("/", f" {_BARRA * n}/ ") for n in (1, 2, 4)],
    ]
    sumidos = [
        (n, nome, parte)
        for n, escrito in enumerate(escritos)
        for nome, codificar in _CODIFICADORES.items()
        for parte, molde in MOLDES.items()
        # Aspas cruas fecham o atributo antes da hora: lá o texto entra pelo HTML.
        if not (nome == "como-esta" and parte in _DE_ATRIBUTO)
        and CNPJ not in cnpjs_da_pagina(molde % codificar(escrito), RAIZES)
    ]

    assert sumidos == []


def test_issue_562_o_cnpj_do_alvo_numa_lista_json_dos_grupos_e_achado():
    listas = [
        json.dumps(GRUPOS),
        json.dumps(GRUPOS, separators=(",", ":")),
        json.dumps(GRUPOS, indent=2),
    ]
    listas += [json.dumps({"c": lista}) for lista in listas]  # JSON dentro de JSON
    sumidos = [
        (n, nome, parte)
        for n, lista in enumerate(listas)
        for nome, codificar in _CODIFICADORES.items()
        for parte, molde in MOLDES.items()
        if CNPJ not in cnpjs_da_pagina(molde % codificar(lista), RAIZES)
    ]

    assert sumidos == []


@pytest.mark.parametrize("parte", ["texto", "atributo", "comentario"])
def test_issue_562_o_cnpj_do_alvo_com_milhares_de_sinais_no_meio_e_achado(parte):
    escrito = f"{_LONGE}{ESCRITO[:15]}{'·' * 3000}{CNPJ[12:]}"

    assert CNPJ in cnpjs_da_pagina(MOLDES[parte] % escrito, RAIZES)


@pytest.mark.parametrize(
    "escrito",
    [
        pytest.param(OUTRO_CNPJ, id="outro-cnpj"),
        pytest.param(
            ESCRITO[:-1] + str((int(ESCRITO[-1]) + 1) % 10), id="verificador-errado"
        ),
        pytest.param("9" + ESCRITO, id="digito-antes"),
        pytest.param(ESCRITO + "5", id="digito-depois"),
        pytest.param(ESCRITO.replace("/", "a"), id="letra-no-meio"),
        pytest.param(f"{ESCRITO[:10]}<b>a</b>{ESCRITO[10:]}", id="letra-entre-marcas"),
    ],
)
def test_issue_562_so_os_14_digitos_do_alvo_em_ordem_contam(escrito):
    achado_em = [
        parte
        for parte, molde in MOLDES.items()
        if CNPJ in cnpjs_da_pagina(molde % escrito, RAIZES)
    ]

    assert achado_em == []


@pytest.mark.parametrize(
    "parte",
    [
        f"<p><b>{CNPJ[:2]} {CNPJ[2:5]}</b> <i>{CNPJ[5:8]} {CNPJ[8:12]} {CNPJ[12:]}</i></p>",
        f'<img alt="Sala 12 {ESCRITO}">',
        f'<img alt="{ESCRITO}\xb9">',
        MOLDES["atributo"] % ESCRITO.replace("/", "&lt;b&gt;&lt;/b&gt;/"),
        MOLDES["script"] % _em_metades(ESCRITO),
        f'<img alt="CNPJ {ESCRITO.replace("/", "%2F")}">'
        + "x" * 200_000
        + "\ufdfa" * 20_000,
        f"<p>\\u{{FFFFFF}} &#{'9' * 5_000}; {ESCRITO}</p>",
        f"<p>CNPJ {'  ./- '.join(CNPJ)}</p>",
        f"<p>{ESCRITO[:6]}<!-- > -->{ESCRITO[6:]}</p>",
        MOLDES["texto"] % ESCRITO.replace("/", _BARRA + "u005C" * 4 + "u002F"),
        f'<img alt="{ESCRITO[:6]}' + "\u200b" * 4 + f'{ESCRITO[6:]}\u200b5">',
        MOLDES["script"] % _barras(_em_metades(ESCRITO)),
        "<!-- " + "".join(f"<h2>{g}</h2>" for g in ["37", *GRUPOS, "42"]) + " -->",
        "<!-- " + "".join(f"<h2>{_largos(g)}</h2>" for g in GRUPOS) + " -->",
        f"<script>x='{ESCRITO[:10]}<span title=\"<\">{ESCRITO[10:]}'</script>",
        f'<script>if(a<b)x="{ESCRITO[:10]}<b></b>{ESCRITO[10:]}"</script>',
        MOLDES["script"] % _em_metades(ESCRITO) + "<p>" + "x" * 400_000 + "</p>",
        f"<p>{_BARRA}x{CNPJ[:2]}{_largos(CNPJ[2:])}</p>",
        f'<img alt="{_largos(CNPJ)}\u200b5">',
        f'<p><a href="/x">{ESCRITO[:6]}</a><script>a()</script>{ESCRITO[6:]}</p>',
    ],
    ids=[f"parte-{n}" for n in range(1, 21)],
)
def test_issue_562_o_cnpj_do_alvo_e_achado_na_pagina(parte):
    assert CNPJ in cnpjs_da_pagina(parte, RAIZES)


@pytest.mark.parametrize(
    "molde",
    [
        '<img alt="{n}{c}0800 123 4567">',
        '<meta content="0800 123 4567{c}{n}">',
        '<meta content="0800 123 4567{c}{inicio}\u200b{fim}">',
    ],
    ids=["parte-1", "parte-2", "parte-3"],
)
def test_issue_562_cnpj_do_alvo_e_achado_seja_qual_for_o_texto_ao_lado(molde):
    um_de_cada, invisiveis = _categorias()
    vizinhos = invisiveis | set(um_de_cada.values())

    sumidos = [
        ascii(c)
        for c in sorted(vizinhos)
        if CNPJ
        not in cnpjs_da_pagina(
            molde.format(n=ESCRITO, inicio=ESCRITO[:6], fim=ESCRITO[6:], c=c), RAIZES
        )
    ]

    assert sumidos == []


def test_issue_562_sem_raiz_nada_e_procurado(monkeypatch):
    def leu(*_):
        raise AssertionError("a página foi lida")

    monkeypatch.setattr(exclusao_contato, "_voltas", leu)

    assert cnpjs_da_pagina(f"<p>{ESCRITO}</p>", set()) == set()


def test_issue_562_so_voltam_os_cnpjs_das_raizes_pedidas():
    longe = "11222333000181"  # sintético, com a raiz começando por outro dígito
    todos = "".join(f"<p>{n}</p>" for n in (CNPJ, FILIAL, OUTRO_CNPJ, longe))
    duas = RAIZES | {longe[:8]}

    assert cnpjs_da_pagina(todos, RAIZES) == {CNPJ, FILIAL}
    assert cnpjs_da_pagina(todos, {OUTRO_CNPJ[:8]}) == {OUTRO_CNPJ}
    assert cnpjs_da_pagina(todos, duas) == {CNPJ, FILIAL, longe}
    assert cnpjs_da_pagina(f"<p>{ESCRITO}</p>", duas) == {CNPJ}


def test_issue_562_o_cnpj_do_alvo_depois_de_outro_numero_e_achado():
    escrito = f"<p>Protocolo {CNPJ[:8]}0 {ESCRITO}</p>"

    assert CNPJ in cnpjs_da_pagina(escrito, RAIZES)


def test_issue_562_a_memoria_da_conferencia_e_proporcional_a_pagina():
    pagina = _pagina_sintetica(40_000)
    cnpjs_da_pagina("0", RAIZES)  # o que só se prepara na primeira vez fica fora
    tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        antes, _ = tracemalloc.get_traced_memory()
        cnpjs_da_pagina(pagina, RAIZES)
        pico = tracemalloc.get_traced_memory()[1] - antes
    finally:
        tracemalloc.stop()

    assert pico < 100 * len(pagina.encode())


@pytest.mark.parametrize(
    "escrito, recusa",
    [(ESCRITO, True), ("", False)],
    ids=["com-o-cnpj", "sem-o-cnpj"],
)
def test_issue_562_pagina_extensa_e_conferida_ate_o_fim(tmp_path, escrito, recusa):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        [run] = nova_prospeccao(arm, P2, (7,))
    apagar(tmp_path, c.alvo)
    with abrir(tmp_path) as arm:
        extensa = (
            f"<p>{_pagina_sintetica(40_000)}</p><p>{escrito}</p><p>Loja aberta.</p>"
        )
        rede = Servidor(**{C: extensa})
        s = servico(arm, rede, agora=c.agora, ia_com_limite=True)
        iniciar(s, P2, site(7, C))
        s.executar(run)
        assert rede.pedidos
        if recusa:
            recusada(s, run)
        else:
            assert s.ler(run).estado == "concluida" and do_run(arm, run)


def test_issue_562_empresa_excluida_sem_cnpj_nao_interrompe_a_leitura_de_outra(
    tmp_path,
):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        antiga = empresa_do_beta_antigo(arm, B)
        [run] = nova_prospeccao(arm, P2, (7,))
    apagar(tmp_path, antiga)
    with abrir(tmp_path) as arm:
        rede = Servidor(**{C: "<p>Loja aberta.</p>"})
        s = servico(arm, rede, agora=c.agora, ia_com_limite=True)
        iniciar(s, P2, site(7, C))
        s.executar(run)
        assert s.ler(run).estado == "concluida"
        assert rede.pedidos and do_run(arm, run)


class Relogio:
    """O tempo de CPU da conferência, que só anda quando o teste manda."""

    agora = 0.0

    def __call__(self):
        return self.agora


@pytest.fixture
def relogio(monkeypatch):
    falso = Relogio()
    monkeypatch.setattr(exclusao_contato, "thread_time", falso)
    return falso


def _gastando(monkeypatch, relogio, segundos):
    """Cada conferência de página gasta `segundos` já na leitura do produto; devolve as
    páginas conferidas."""
    ler = exclusao_contato._lidos_da_pagina
    conferidas = []

    def demorada(pagina):
        conferidas.append(pagina)
        relogio.agora += segundos
        return ler(pagina)

    monkeypatch.setattr(exclusao_contato, "_lidos_da_pagina", demorada)
    return conferidas


def _outra_excluida(arm):
    """Uma segunda empresa com CNPJ, sem site conhecido, que também vai ser excluída."""
    arm.empresas.inserir_company(
        WS, "emp-outra", "Outra Loja", OUTRO_CNPJ[:8], CRIADO_EM
    )
    return Alvo("company", "emp-outra")


@pytest.mark.parametrize("segundos, recusa", [(29, False), (31, True)])
def test_issue_562_leitura_nova_nao_conferida_no_prazo_conta_como_duvida(
    tmp_path, monkeypatch, relogio, segundos, recusa
):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        [run] = nova_prospeccao(arm, P2, (7,))
    apagar(tmp_path, c.alvo)
    conferidas = _gastando(monkeypatch, relogio, segundos)
    with abrir(tmp_path) as arm:
        antes = guardadas(arm)
        rede = Servidor(**{C: "<p>Loja aberta.</p>"})
        s = servico(arm, rede, agora=c.agora, ia_com_limite=True)
        iniciar(s, P2, site(7, C))
        s.executar(run)
        assert rede.pedidos and conferidas
        if recusa:
            recusada(s, run)
            assert guardadas(arm) == antes
        else:
            assert s.ler(run).estado == "concluida" and do_run(arm, run)


@pytest.mark.parametrize("segundos, recusa", [(29, False), (31, True)])
def test_issue_562_leitura_reaproveitada_nao_conferida_no_prazo_conta_como_duvida(
    tmp_path, monkeypatch, relogio, segundos, recusa
):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        rede = Servidor(**{C: "<p>Loja aberta.</p>"})
        lida = ler_antes(arm, c, 8, C, rede)
        [run] = nova_prospeccao(arm, P2, (7,))
    apagar(tmp_path, c.alvo)
    conferidas = _gastando(monkeypatch, relogio, segundos)
    with abrir(tmp_path) as arm:
        rede = Servidor()
        s = servico(arm, rede, agora=c.agora)
        iniciar(s, P2, site(7, C))
        s.executar(run)
        assert not rede.pedidos and conferidas  # veio do reúso
        if recusa:
            recusada(s, run)
            assert lida not in guardadas(arm) and lida in apagadas(arm)
        else:
            assert s.ler(run).estado == "concluida" and lida in guardadas(arm)


def test_issue_562_o_prazo_da_conferencia_e_por_pagina(tmp_path, monkeypatch, relogio):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        [run] = nova_prospeccao(arm, P2, (7,))
    apagar(tmp_path, c.alvo)
    conferidas = _gastando(monkeypatch, relogio, 29)
    with abrir(tmp_path) as arm:
        inicio = '<a href="/contato">Contato</a>'
        rede = Servidor(**{C: {"/": inicio, "/contato": "<p>Loja aberta.</p>"}})
        s = servico(arm, rede, agora=c.agora, ia_com_limite=True)
        iniciar(s, P2, site(7, C))
        s.executar(run)
        assert s.ler(run).estado == "concluida" and len(do_run(arm, run)) == 2
        assert len(conferidas) >= 2


def test_issue_562_vencido_o_prazo_as_demais_paginas_nao_sao_conferidas(
    tmp_path, monkeypatch, relogio
):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        [run] = nova_prospeccao(arm, P2, (7,))
    apagar(tmp_path, c.alvo)
    conferidas = _gastando(monkeypatch, relogio, 31)
    with abrir(tmp_path) as arm:
        inicio = '<a href="/contato">Contato</a>'
        rede = Servidor(**{C: {"/": inicio, "/contato": "<p>Loja aberta.</p>"}})
        s = servico(arm, rede, agora=c.agora, ia_com_limite=True)
        iniciar(s, P2, site(7, C))
        s.executar(run)
        recusada(s, run)
        assert any(u.endswith("/contato") for u in rede.pedidos)
        assert len(conferidas) == 1


def test_issue_562_sem_conferir_no_prazo_toda_excluida_possivel_conta(
    tmp_path, monkeypatch, relogio
):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        excluidas = [empresa_de(arm, c.alvo), _outra_excluida(arm)]
        rede = Servidor(**{C: "<p>Loja aberta.</p>"})
        lida = ler_antes(arm, c, 8, C, rede)
        [run] = nova_prospeccao(arm, P2, (7,))
    for alvo in excluidas:
        apagar(tmp_path, alvo)
    _gastando(monkeypatch, relogio, 31)
    with abrir(tmp_path) as arm:
        s = servico(arm, Servidor(), agora=c.agora)
        iniciar(s, P2, site(7, C))
        s.executar(run)
        recusada(s, run)
        # A página descartada fica anotada na exclusão de cada uma.
        for alvo in excluidas:
            assert lida in banco.anotadas(arm.tx, WS, (alvo.tipo, alvo.id))


@pytest.mark.parametrize("cnpj", [CNPJ, OUTRO_CNPJ], ids=["uma", "outra"])
def test_issue_562_o_cnpj_de_cada_empresa_excluida_e_procurado_na_pagina(
    tmp_path, cnpj
):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        excluidas = [empresa_de(arm, c.alvo), _outra_excluida(arm)]
        [run] = nova_prospeccao(arm, P2, (7,))
    for alvo in excluidas:
        apagar(tmp_path, alvo)
    with abrir(tmp_path) as arm:
        antes = guardadas(arm)
        rede = Servidor(**{C: MOLDES["comentario"] % cnpj + "<p>Loja aberta.</p>"})
        s = servico(arm, rede, agora=c.agora, ia_com_limite=True)
        iniciar(s, P2, site(7, C))
        s.executar(run)
        recusada(s, run)
        assert rede.pedidos and guardadas(arm) == antes


def test_issue_562_o_cnpj_do_alvo_na_segunda_pagina_do_site_recusa_a_leitura(tmp_path):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        [run] = nova_prospeccao(arm, P2, (7,))
    apagar(tmp_path, c.alvo)
    with abrir(tmp_path) as arm:
        antes = guardadas(arm)
        inicio = '<a href="/contato">Contato</a>'
        segunda = MOLDES["comentario"] % CNPJ + "<p>Fale conosco.</p>"
        rede = Servidor(**{C: {"/": inicio, "/contato": segunda}})
        s = servico(arm, rede, agora=c.agora, ia_com_limite=True)
        iniciar(s, P2, site(7, C))
        s.executar(run)
        recusada(s, run)
        assert any(u.endswith("/contato") for u in rede.pedidos)
        assert guardadas(arm) == antes


def test_issue_562_vencido_o_prazo_nenhum_texto_a_mais_e_procurado(
    monkeypatch, relogio
):
    buscas = []

    def busca(texto):
        buscas.append(texto)
        relogio.agora = 31
        return iter(())

    monkeypatch.setattr(
        exclusao_contato,
        "_cnpj_das_raizes",
        lambda _: SimpleNamespace(finditer=busca),
    )

    with pytest.raises(exclusao_contato.PrazoDaConferenciaVencido):
        cnpjs_da_pagina(f"<p>{ESCRITO}</p>", RAIZES)

    assert len(buscas) == 1


def test_issue_562_vencido_o_prazo_nenhuma_parte_a_mais_e_lida(monkeypatch, relogio):
    partes = []

    def le(parte):
        partes.append(parte)
        relogio.agora = 31

    monkeypatch.setattr(exclusao_contato, "leituras", le)

    with pytest.raises(exclusao_contato.PrazoDaConferenciaVencido):
        cnpjs_da_pagina(f"<p>{ESCRITO}</p>", RAIZES)

    assert len(partes) == 1


def test_issue_562_vencido_o_prazo_a_busca_para_no_meio(monkeypatch, relogio):
    achados = []
    padrao = exclusao_contato._cnpj_das_raizes

    def contando(raizes):
        escrita = padrao(raizes)

        def busca(texto):
            for achado in escrita.finditer(texto):
                achados.append(achado)
                relogio.agora = 31
                yield achado

        return SimpleNamespace(finditer=busca)

    monkeypatch.setattr(exclusao_contato, "_cnpj_das_raizes", contando)

    with pytest.raises(exclusao_contato.PrazoDaConferenciaVencido):
        cnpjs_da_pagina("<p>" + f"{ESCRITO} " * 6_000 + "</p>", RAIZES)

    assert 0 < len(achados) < 5_000
