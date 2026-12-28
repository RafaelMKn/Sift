"""#477: o alvo com o contato apagado a pedido não é lido de novo. Só dados sintéticos, sem rede."""

from contextlib import nullcontext

import pytest
from catalogo_sintetico import estabelecimento
from duravel_sintetico import WS, Contador
from prospeccao_sintetica import dados_do_candidato, gravar_prospeccao, novo_servico
from test_analise_duravel import OFERTAS, correr, relogio
from test_investigacao_servico import A, B, P, Servidor, servico, site
from test_qualificacao_servico import CNPJ, TELEFONE, Cenario, pagina

from raio_x.catalogo import Estabelecimento, fonte_rfb
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.empresas import Alvo
from raio_x.execucao.analise import ServicoAnalise
from raio_x.execucao.cadastro import LinhaDoCadastro
from raio_x.execucao.exclusao_contato import apagar_contato, desfazer_exclusao
from raio_x.execucao.investigacao_modelo import (
    AlvoComContatoApagado,
    OrcamentoDaInvestigacao,
)

pytestmark = pytest.mark.integracao

TETO = OrcamentoDaInvestigacao(8, 10 * 1024**2, 0)
P2 = "p-2"


def abrir(saida):
    return ArmazenamentoSqlite.abrir(pasta_do_banco(saida))


def apagar(saida, alvo):
    return apagar_contato(saida, WS, alvo, autor="Pessoa", confirmar=True)


def estado(arm):
    return list(arm.tx.iterdump()), list(arm.snap.iterdump())


def nova_prospeccao(arm, run_id, numeros, com_cnpj=(), **candidato):
    """Uma prospecção com os candidatos `osm:node:N`; devolve as investigações, na ordem."""
    candidatos = []
    for n in numeros:
        dados = dados_do_candidato(n)
        dados["candidato"].update(candidato)
        if n in com_cnpj:
            dados["candidato"]["cnpj"] = CNPJ
        candidatos.append((f"osm:node:{n}", dados))
    gravar_prospeccao(arm, WS, run_id=run_id, candidatos=candidatos, ambiguos=[])
    selecao = novo_servico(arm, None, WS, gerar_id=Contador(run_id)).selecionar(
        run_id, modo="automatica", identidades=None
    )
    return [run for _, run in selecao.execucoes]


def iniciar(s, run_id, *sites):
    s.iniciar(run_id, orcamento=s.consultar(run_id).sugestao, sites=list(sites))


def alvos_com_claim(arm):
    return [
        Alvo(tipo, alvo_id)
        for tipo, alvo_id in arm.tx.execute(
            "SELECT DISTINCT alvo_tipo, alvo_id FROM claim ORDER BY 1, 2"
        )
    ]


def recusa(arm, pedido):
    """O pedido é recusado com o código fixo e nada dele fica gravado."""
    antes = estado(arm)
    with pytest.raises(AlvoComContatoApagado) as erro:
        pedido()
    assert erro.value.codigo == "contato_apagado"
    assert estado(arm) == antes


def test_issue_477_porta_recusa_atualizacao_e_prospeccao_nova_ate_desfazer(tmp_path):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        alvo, run = c.alvo, c.run
        assert alvo.tipo == "establishment"
        # Outra identidade com o mesmo CNPJ: só os dados do candidato a ligam ao alvo.
        nova_prospeccao(arm, P2, (7,), com_cnpj=(7,))
        nova_prospeccao(arm, "p-3", (8,))
    apagar(tmp_path, alvo)
    with abrir(tmp_path) as arm:
        s = servico(arm, Servidor())
        iniciar(s, P2)
        iniciar(s, "p-3")
        recusa(arm, lambda: s.atualizar(P, run, orcamento=TETO))
        recusa(arm, lambda: s.informar_sites(P2, [site(7, A)]))
        # Par oposto: candidato de outro alvo continua aceito.
        assert s.informar_sites("p-3", [site(8, B)]) == 1
    desfazer_exclusao(tmp_path, WS, alvo, autor="Pessoa")
    with abrir(tmp_path) as arm:
        s = servico(arm, Servidor())
        assert s.informar_sites(P2, [site(7, A)]) == 1
        assert s.atualizar(P, run, orcamento=TETO).criada


def test_issue_477_porta_iniciar_recusa_o_pedido_inteiro(tmp_path):
    with abrir(tmp_path) as arm:
        alvo = Cenario(arm, com_ia=False).alvo
        nova_prospeccao(arm, P2, (7, 8), com_cnpj=(7,))
    apagar(tmp_path, alvo)
    with abrir(tmp_path) as arm:
        s = servico(arm, Servidor())
        recusa(arm, lambda: iniciar(s, P2, site(8, B), site(7, A)))


def test_issue_477_porta_leitura_na_fila_e_cancelada_sem_ler_o_site(tmp_path):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        alvo, run = c.alvo, c.run
        do_alvo, de_outro = nova_prospeccao(arm, P2, (7, 8), com_cnpj=(7,))
        s = servico(arm, Servidor(), agora=c.agora)
        iniciar(s, P2, site(7, A), site(8, B))
        interrompida = s.atualizar(P, run, orcamento=TETO).investigation_run_id
        # O processo caiu com a atualização já em andamento.
        s.ciclo.iniciar(WS, interrompida)
    apagar(tmp_path, alvo)
    with abrir(tmp_path) as arm:
        rede = Servidor()
        s = servico(arm, rede)
        # Repetir um site já gravado não é leitura nova: não há o que recusar.
        assert s.informar_sites(P2, [site(7, A)]) == 0
        for pendente in (do_alvo, interrompida):
            s.executar(pendente)
            assert s.ler(pendente).estado == "cancelada"
        assert not rede.pedidos
        s.executar(de_outro)
        assert rede.pedidos and all(B in url for url in rede.pedidos)
        assert s.ler(de_outro).estado == "concluida"


@pytest.mark.parametrize("cnpj_no_site", [False, True])
def test_issue_477_porta_alcanca_quem_so_a_analise_ligou_ao_alvo(
    tmp_path, cnpj_no_site
):
    linha = LinhaDoCadastro(
        Estabelecimento(**estabelecimento(374, situacao_cadastral="ativa")),
        fonte=fonte_rfb("").fonte,
        versao_fonte="2026-11",
    )
    local = {"cnpj": None, "municipio_codigo": linha.estabelecimento.municipio_codigo}
    texto = pagina() if cnpj_no_site else pagina(taxID=None)
    agora = relogio()
    with abrir(tmp_path) as arm:
        [run] = nova_prospeccao(arm, P, (1,), **local)
        s = servico(arm, Servidor(**{A: texto}), agora=agora, ia_com_limite=True)
        iniciar(s, P, site(1, A))
        s.executar(run)
        correr(
            ServicoAnalise(
                arm,
                WS,
                ofertas=lambda: OFERTAS,
                fonte_restrita=lambda _: False,
                ia=lambda: None,
                agora=agora,
                ler_cadastro=lambda: nullcontext(
                    lambda n: linha if n == CNPJ else None
                ),
            )
        )
        [alvo] = alvos_com_claim(arm)
        assert alvo.tipo == ("establishment" if cnpj_no_site else "company")
        nova_prospeccao(arm, P2, (1,), **local)
    apagar(tmp_path, alvo)
    with abrir(tmp_path) as arm:
        s = servico(arm, Servidor())
        iniciar(s, P2)
        recusa(arm, lambda: s.informar_sites(P2, [site(1, A)]))


def test_issue_477_porta_alvos_que_dividiam_o_telefone_saem_um_por_vez(tmp_path):
    agora = relogio()
    texto = pagina(taxID=None)
    with abrir(tmp_path) as arm:
        runs = nova_prospeccao(arm, P, (1, 2))
        s = servico(
            arm, Servidor(**{A: texto, B: texto}), agora=agora, ia_com_limite=True
        )
        iniciar(s, P, site(1, A), site(2, B))
        for run in runs:
            s.executar(run)
        correr(
            ServicoAnalise(
                arm,
                WS,
                ofertas=lambda: OFERTAS,
                fonte_restrita=lambda _: False,
                ia=lambda: None,
                agora=agora,
                ler_cadastro=lambda: nullcontext(lambda _: None),
            )
        )
        primeiro, segundo = alvos_com_claim(arm)
        assert TELEFONE in str(list(arm.tx.iterdump()))
        nova_prospeccao(arm, P2, (1, 2))
    apagar(tmp_path, primeiro)
    with abrir(tmp_path) as arm:
        s = servico(arm, Servidor())
        iniciar(s, P2)
        recusa(arm, lambda: s.informar_sites(P2, [site(1, A)]))
        recusa(arm, lambda: s.informar_sites(P2, [site(2, B)]))
    # Desfazer um não libera o outro.
    desfazer_exclusao(tmp_path, WS, primeiro, autor="Pessoa")
    with abrir(tmp_path) as arm:
        s = servico(arm, Servidor())
        preso = [p for p in (site(1, A), site(2, B)) if not _aceita(s, P2, p)]
        assert len(preso) == 1
    desfazer_exclusao(tmp_path, WS, segundo, autor="Pessoa")
    with abrir(tmp_path) as arm:
        assert _aceita(servico(arm, Servidor()), P2, preso[0])


def _aceita(s, run_id, pedido):
    try:
        return s.informar_sites(run_id, [pedido]) == 1
    except AlvoComContatoApagado:
        return False
