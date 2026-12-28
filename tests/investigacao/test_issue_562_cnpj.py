"""#562, regra 3: o CNPJ do alvo em qualquer parte da página lida liga a leitura a ele.

Só dados sintéticos, sem rede.
"""

import sys
import unicodedata

import pytest
from duravel_sintetico import WS
from test_investigacao_servico import C, Servidor, servico, site
from test_issue_477_leitura import do_run, empresa_de, ler_antes, recusada
from test_issue_477_pagina_apagada import apagadas, guardadas
from test_issue_477_porta import P2, abrir, apagar, iniciar, nova_prospeccao
from test_issue_562_descarte import com_o_telefone
from test_qualificacao_servico import CNPJ, OUTRO_CNPJ, TELEFONE, Cenario, pagina

from raio_x.execucao.exclusao_contato import cnpjs_da_pagina, desfazer_exclusao

pytestmark = pytest.mark.integracao

ESCRITO = f"{CNPJ[:2]}.{CNPJ[2:5]}.{CNPJ[5:8]}/{CNPJ[8:12]}-{CNPJ[12:]}"
PARTES = [
    f'<img src="/selo.png" alt="CNPJ {ESCRITO}">',
    f'<meta name="cnpj" content="{CNPJ}">',
    f'<a href="/empresas/{CNPJ}">ficha</a>',
    f"<!-- CNPJ {ESCRITO} -->",
    f'<p data-cnpj="{ESCRITO.replace("/", "%2F")}">Loja</p>',
    f"<div title='{ESCRITO.replace('.', '&#46;')}'>Loja</div>",
    f"<p><b>{CNPJ[:2]} {CNPJ[2:5]}</b> <i>{CNPJ[5:8]} {CNPJ[8:12]} {CNPJ[12:]}</i></p>",
    f'<img src="/selo.png" alt="Sala 12 {ESCRITO}">',
    "<p>" + "Atendimento de segunda a sexta. " * 12_000 + "</p>"
    f'<p data-cnpj="{ESCRITO.replace("/", "%2F")}">Loja</p>',
    f'<img src="/selo.png" alt="{ESCRITO}\xad0800 123 4567">',
    f'<img src="/selo.png" alt="{ESCRITO}\xb9">',
]
NOMES = [f"parte-{n}" for n in range(1, len(PARTES) + 1)]


class EmTexto(Servidor):
    """O site responde em texto simples, uma página que o Sift não guarda."""

    def __call__(self, req):
        resposta = super().__call__(req)
        resposta.headers["content-type"] = "text/plain; charset=ISO-8859-1"
        return resposta


@pytest.mark.parametrize("parte", PARTES, ids=NOMES)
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


def test_issue_562_leitura_reaproveitada_com_o_cnpj_do_alvo_na_pagina_e_recusada(
    tmp_path,
):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        rede = Servidor(**{C: f"{PARTES[0]}<p>Recepção: (11) 5555-0142</p>"})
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


@pytest.mark.parametrize("parte", PARTES[:2], ids=NOMES[:2])
def test_issue_562_outro_cnpj_em_pagina_que_cita_o_do_alvo_continua_aceito(
    tmp_path, parte
):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        [run] = nova_prospeccao(arm, P2, (7,), cnpj=OUTRO_CNPJ)
    apagar(tmp_path, c.alvo)
    with abrir(tmp_path) as arm:
        dela = pagina(taxID=OUTRO_CNPJ, telephone="(11) 5555-0133")
        rede = Servidor(**{C: parte + dela})
        s = servico(arm, rede, agora=c.agora, ia_com_limite=True)
        iniciar(s, P2, site(7, C))
        s.executar(run)
        assert s.ler(run).estado == "concluida"
        assert rede.pedidos and do_run(arm, run)


def test_issue_562_outro_cnpj_na_leitura_reaproveitada_continua_aceito(tmp_path):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        dela = pagina(taxID=OUTRO_CNPJ, telephone="(11) 5555-0133")
        lida = ler_antes(arm, c, 8, C, Servidor(**{C: PARTES[0] + dela}))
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
        rede = Servidor(**{C: PARTES[0] + "<p>Loja aberta.</p>"})
        s = servico(arm, rede, agora=c.agora, ia_com_limite=True)
        iniciar(s, P2, site(7, C))
        s.executar(run)
        assert s.ler(run).estado == "concluida"
        assert rede.pedidos and do_run(arm, run)


def test_issue_562_pagina_que_o_sift_nao_guarda_nao_liga_a_leitura(tmp_path):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        [run] = nova_prospeccao(arm, P2, (7,))
    apagar(tmp_path, c.alvo)
    with abrir(tmp_path) as arm:
        rede = EmTexto(**{C: PARTES[0]})
        s = servico(arm, rede, agora=c.agora, ia_com_limite=True)
        iniciar(s, P2, site(7, C))
        s.executar(run)
        assert s.ler(run).estado == "concluida"
        assert rede.pedidos and not do_run(arm, run)


def test_issue_562_cnpj_do_alvo_numa_pagina_longa_e_achado():
    escrito = ESCRITO.replace("/", "%2F")
    longa = f'<img alt="CNPJ {escrito}">' + "x" * 200_000 + "\ufdfa" * 20_000
    assert cnpjs_da_pagina(longa) == {CNPJ}


@pytest.mark.parametrize(
    "molde",
    [
        '<img alt="{n}{c}0800 123 4567">',
        '<meta content="0800 123 4567{c}{n}">',
        '<meta content="0800 123 4567{c}{inicio}\u200b{fim}">',
    ],
    ids=NOMES[:3],
)
def test_issue_562_cnpj_do_alvo_e_achado_seja_qual_for_o_texto_ao_lado(molde):
    todos = [chr(i) for i in range(sys.maxunicode + 1) if not 0xD800 <= i <= 0xDFFF]
    um_de_cada = {unicodedata.category(c): c for c in todos}.values()
    vizinhos = {c for c in todos if unicodedata.category(c) == "Cf"} | set(um_de_cada)

    sumidos = [
        ascii(c)
        for c in sorted(vizinhos)
        if CNPJ
        not in cnpjs_da_pagina(
            molde.format(n=ESCRITO, inicio=ESCRITO[:6], fim=ESCRITO[6:], c=c)
        )
    ]

    assert sumidos == []
