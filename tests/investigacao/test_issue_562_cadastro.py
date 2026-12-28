"""#562, regra 3: o site que o cadastro traz também o liga ao alvo com o contato apagado.

Só dados sintéticos, sem rede.
"""

import pytest
from test_investigacao_servico import A, C, Servidor, servico, site
from test_issue_477_porta import P2, abrir, apagar, iniciar, nova_prospeccao, recusa
from test_qualificacao_servico import OUTRO_CNPJ, Cenario, pagina

pytestmark = pytest.mark.integracao

SEM_CONTATO = "<p>Bem-vindo à loja.</p>"


@pytest.mark.parametrize("do_cadastro", [A, f"www.{A}"])
def test_issue_562_cadastro_novo_com_o_site_do_alvo_e_recusado(tmp_path, do_cadastro):
    with abrir(tmp_path) as arm:
        alvo = Cenario(arm, com_ia=False).alvo
        nova_prospeccao(arm, P2, (7,), dominio=do_cadastro)
    apagar(tmp_path, alvo)
    with abrir(tmp_path) as arm:
        rede = Servidor()
        s = servico(arm, rede)
        recusa(arm, lambda: iniciar(s, P2, site(7, C)))
        assert not rede.pedidos


def test_issue_562_leitura_na_fila_de_cadastro_com_o_site_do_alvo_nao_le_nada(tmp_path):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        [run] = nova_prospeccao(arm, P2, (7,), dominio=A)
        iniciar(servico(arm, Servidor(), agora=c.agora), P2, site(7, C))
    apagar(tmp_path, c.alvo)
    with abrir(tmp_path) as arm:
        rede = Servidor(**{C: SEM_CONTATO})
        s = servico(arm, rede)
        s.executar(run)
        lida = s.ler(run)
        assert (lida.estado, lida.parada.codigo) == ("cancelada", "contato_apagado")
        assert not rede.pedidos


def test_issue_562_cadastro_de_outro_cnpj_com_o_site_do_alvo_continua_aceito(tmp_path):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        [run] = nova_prospeccao(arm, P2, (7,), dominio=A, cnpj=OUTRO_CNPJ)
    apagar(tmp_path, c.alvo)
    with abrir(tmp_path) as arm:
        rede = Servidor(**{C: pagina(taxID=OUTRO_CNPJ, telephone="(11) 5555-0133")})
        s = servico(arm, rede, agora=c.agora, ia_com_limite=True)
        iniciar(s, P2, site(7, C))
        s.executar(run)
        assert s.ler(run).estado == "concluida"
        assert rede.pedidos
