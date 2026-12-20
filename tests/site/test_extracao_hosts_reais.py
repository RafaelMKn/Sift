"""Classificação que o código faz pelo NOME do host (#170).

Este é o único módulo de `tests/site` com hosts que não são reservados: `linktr.ee` e
`guiamais.com.br` (lista de agregadores de `raio_x.site.extracao`) e `web.whatsapp.com`
(link de WhatsApp com número). Trocar o host por um domínio reservado tiraria a prova da
classificação. As páginas são texto, e nenhum teste acessa a rede.
"""

from raio_x.site.extracao import extrair

from site_sintetico import URL_COMPLETA, com_pedaco, valores

_AGREGADOR_A = "https://linktr.ee/clinicaexemplo"
_AGREGADOR_B = "https://www.guiamais.com.br/clinica-exemplo"
_CORPO = (
    f'<a href="{_AGREGADOR_A}">Links</a>'
    f'<a href="{_AGREGADOR_B}">Guia</a>'
    f'<a href="{_AGREGADOR_A}#topo">Links de novo</a>'
    '<a href="/sobre">Quem somos</a>'
    '<a href="https://parceiro.example/sobre">Parceiro</a>'
)


def test_links_de_agregadores_sao_de_fora_do_site_e_sem_repeticao():
    dados = extrair(URL_COMPLETA, com_pedaco(_CORPO))
    assert valores(dados.links_agregadores) == [_AGREGADOR_A, _AGREGADOR_B]
    segundo = dados.links_agregadores[1]
    assert segundo.origem.url == URL_COMPLETA
    assert segundo.origem.seletor == "a[href]"
    assert segundo.origem.trecho == "Guia"
    assert valores(dados.links_institucionais) == ["https://www.clinica.example/sobre"]


def test_site_que_so_cita_o_agregador_no_texto_nao_tem_link_de_agregador():
    corpo = "<p>Estamos em linktr.ee/clinicaexemplo e em guiamais.com.br</p>"
    assert extrair(URL_COMPLETA, com_pedaco(corpo)).links_agregadores == ()


def test_link_do_whatsapp_web_com_numero_vira_whatsapp():
    corpo = '<a href="https://web.whatsapp.com/send?phone=5521955500003">Zap</a>'
    dados = extrair(URL_COMPLETA, com_pedaco(corpo))
    assert valores(dados.whatsapps) == ["5521955500003"]
    assert dados.whatsapps[0].origem.trecho == "Zap"


def test_link_do_whatsapp_web_sem_numero_nao_vira_whatsapp():
    corpo = '<a href="https://web.whatsapp.com/send?text=oi">Zap</a>'
    assert extrair(URL_COMPLETA, com_pedaco(corpo)).whatsapps == ()
