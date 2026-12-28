"""#543: recusas, troca, remoção e teste por versão do histórico. Só dados sintéticos."""

import sys
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from catalogo_sintetico import cnpj_sintetico, estabelecimento
from icp_historico_suporte import PARAMETROS, WS, Cenario, csv

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "qualificacao"))

from qualificacao_gravada_suporte import (
    OFERTA,
    VALORES,
    WS_A,
    Banco,
    icp,
)

from raio_x import catalogo
from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.evidencias import Dimensao, Natureza
from raio_x.execucao.historico_icp import HistoricoDoIcp
from raio_x.execucao.historico_icp_modelo import RecusaDoHistorico
from raio_x.icp_historico import Resultado, ler_parametros, validar_versao
from raio_x.qualificacao import HistoricoDeQualificacoes, Icp
from raio_x.ranking import (
    Candidato,
    EstadoDaQualificacao,
    HistoricoDeRankings,
    Referencia,
    TipoDeReferencia,
    Unidade,
    ValorDoComponente,
    VersaoDaQualificacao,
    VersaoDoIcp,
)

pytestmark = pytest.mark.integracao

DA_BASE, SO_DO_CATALOGO, DE_NINGUEM = (cnpj_sintetico(n) for n in (1, 2, 3))
NOME_DA_OFERTA = "Oferta sintética"
PORTFOLIO = (SimpleNamespace(oferta_id=OFERTA, nome=NOME_DA_OFERTA),)
HISTORICO = ("icp_historico", "icp_historico_linha", "icp_historico_proposta")


@pytest.fixture
def cenario(tmp_path):
    cenario = Cenario(tmp_path)
    cenario.publicar(estabelecimento(1), estabelecimento(2))
    cenario.icp("uf:um_de:SP")
    with cenario.arm:
        yield cenario


def recusa(codigo, chamada, linha=None):
    with pytest.raises(RecusaDoHistorico) as erro:
        chamada()
    assert (erro.value.codigo, erro.value.linha) == (codigo, linha)
    return str(erro.value)


def guardado(servico):
    return servico.ler().historico


def linha_ganha(cnpj=DA_BASE, oferta=""):
    return f"{cnpj},,ganho,{oferta},"


def contagens(arm):
    """As linhas de todas as tabelas dos dois bancos, fora as três do histórico."""
    achadas = {}
    for banco, conexao in (("transacional", arm.tx), ("paginas", arm.snap)):
        nomes = conexao.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
            " AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        for (nome,) in nomes:
            if nome not in HISTORICO:
                total = conexao.execute(f'SELECT COUNT(*) FROM "{nome}"')  # noqa: S608
                achadas[banco, nome] = total.fetchone()[0]
    return achadas


def lead_ordenado(cenario):
    """No Workspace do ranking, uma unidade com CNPJ que é o 1º Lead da oferta."""
    banco = Banco(cenario.pasta)
    banco.semear()
    empresas = ServicoEmpresas(banco.arm.empresas, novo_id=lambda: "id-sem-uso")
    empresas.registrar_estabelecimento(
        WS_A, f"empresa-{WS_A}", establishment_id="lead-1", cnpj_completo=DA_BASE
    )
    lead = Alvo("establishment", "lead-1")
    for campo, valor in VALORES.items():
        banco.evidencias.registrar_claim(
            WS_A,
            alvo=lead,
            campo=campo,
            valor=valor,
            dimensao=Dimensao.COMERCIAL,
            natureza=Natureza.FATO,
            claim_id=f"{lead.id}-{campo}",
        )
    registro = banco.qualificar(banco.entrada(alvo=lead))
    nota = ValorDoComponente(
        Decimal(70), (Referencia(TipoDeReferencia.EVIDENCE, "ev-agenda"),)
    )
    candidato = Candidato(
        unidade=Unidade(WS_A, lead, OFERTA),
        estado=EstadoDaQualificacao.ACTIONABLE,
        icp=VersaoDoIcp("icp-1", 1, True),
        qualificacao=VersaoDaQualificacao("politica-1", 1),
        fit=nota,
        icp_opcional=nota,
        forca_da_oportunidade=nota,
        cobertura=nota,
    )
    HistoricoDeRankings(banco.arm.rankings, agora=lambda: banco.agora).gravar(
        WS_A,
        OFERTA,
        [candidato],
        qualificacoes={lead: registro.qualificacao.qualification_id},
    )
    return banco


def servico_do_lead(cenario, **troca):
    campos = {"workspace_id": WS_A, "ofertas": PORTFOLIO, "validar": validar_versao}
    return cenario.servico(**{**campos, **troca})


# ---------------------------------------------------------------- leitura
def test_issue_543_sem_historico_a_leitura_traz_so_os_parametros(cenario):
    situacao = cenario.servico().ler()

    assert situacao.historico is None
    assert asdict(situacao.parametros) == {
        "versao": "h1",
        "hipotese": True,
        "minimo_amostra": 2,
        "topo": 3,
        "maximo_de_linhas": 10,
        "limite_de_tokens": 500,
    }
    assert (situacao.catalogo_ligado, situacao.ia_configurada) == (True, False)


def test_issue_543_a_leitura_diz_se_ha_catalogo_e_ia(cenario):
    servico = cenario.servico(catalogo_ligado=False, ia_configurada=lambda: True)

    situacao = servico.ler()

    assert (situacao.catalogo_ligado, situacao.ia_configurada) == (False, True)


def test_issue_543_ofertas_em_ordem_com_aviso_de_amostra(cenario):
    servico = cenario.servico()
    servico.enviar(
        csv(
            linha_ganha(oferta="Zeta"),
            f"{SO_DO_CATALOGO},,perdido,Zeta,",
            linha_ganha(),
            linha_ganha(oferta="Alfa"),
            f"{DE_NINGUEM},,ganho,Beta,",
        ),
        None,
    )

    ofertas = guardado(servico).ofertas

    assert [(o.oferta, o.ganhos, o.perdidos, o.aviso) for o in ofertas] == [
        (None, 1, 0, "insuficiente"),
        ("Alfa", 1, 0, "insuficiente"),
        ("Beta", 0, 0, "insuficiente"),
        ("Zeta", 1, 1, None),
    ]


def test_issue_543_descartes_trazem_ate_50_linhas_e_o_total_fecha(cenario):
    parametros = SimpleNamespace(
        versao="h1",
        hipotese=True,
        parametros=SimpleNamespace(
            **{**vars(PARAMETROS.parametros), "maximo_de_linhas": 100}
        ),
    )
    servico = cenario.servico(parametros=parametros)
    linhas = [linha_ganha()] + [linha_ganha(DE_NINGUEM, f"o{n}") for n in range(60)]

    historico = servico.enviar(csv(*linhas), None).historico

    (descarte,) = historico.descartes
    assert (descarte.codigo, descarte.quantidade) == ("alvo_nao_resolvido", 60)
    assert descarte.linhas == tuple(range(3, 53))
    assert (historico.total, historico.aceitos) == (61, 1)


# ---------------------------------------------------------------- envio
@pytest.mark.parametrize(
    ("conteudo", "codigo", "linha"),
    [
        (b"", "csv_vazio", None),
        (b"cnpj,resultado\n", "sem_registros", None),
        (b"cnpj,site\n,x", "cabecalho_invalido", 1),
        (f'cnpj,resultado\n"{DA_BASE},ganho'.encode(), "csv_invalido", 2),
    ],
)
def test_issue_543_recusa_do_leitor_leva_codigo_e_linha(
    cenario, conteudo, codigo, linha
):
    servico = cenario.servico()

    mensagem = recusa(codigo, lambda: servico.enviar(conteudo, None), linha)

    assert DA_BASE not in mensagem
    assert guardado(servico) is None


def test_issue_543_acima_do_maximo_de_linhas_nao_grava(cenario):
    servico = cenario.servico()
    linhas = [linha_ganha(oferta=f"o{n}") for n in range(11)]

    recusa("historico_grande", lambda: servico.enviar(csv(*linhas), None))
    assert guardado(servico) is None
    assert servico.enviar(csv(*linhas[:10]), None).historico.total == 10


@pytest.mark.parametrize("substitui", [None, "id-errado"])
def test_issue_543_segundo_envio_sem_o_id_certo_recusa_e_nao_muda(cenario, substitui):
    servico = cenario.servico()
    antes = servico.enviar(csv(linha_ganha()), None).historico

    recusa(
        "historico_ja_existe",
        lambda: servico.enviar(csv(linha_ganha(DE_NINGUEM)), substitui),
    )

    assert guardado(servico) == antes


def test_issue_543_com_o_id_certo_troca_o_historico(cenario):
    servico = cenario.servico()
    antes = servico.enviar(csv(linha_ganha()), None).historico

    depois = servico.enviar(csv(f"{SO_DO_CATALOGO},,perdido,,"), antes.id).historico

    assert depois.id != antes.id
    assert [(o.ganhos, o.perdidos) for o in depois.ofertas] == [(0, 1)]
    assert guardado(servico) == depois


# ---------------------------------------------------------------- leitura ligada (#544)
def test_issue_543_ligado_traz_a_oferta_e_os_valores_de_todos_os_campos(cenario):
    empresa = cenario.empresa("empresa-1").id
    unidade = cenario.unidade("unidade-1", empresa=empresa, cnpj=DA_BASE)
    cenario.cadastro(unidade, DA_BASE, uf="SP")
    do_site = {
        "telefone": "1100000000",
        "email": "contato@example.net",
        "perfil_social": "https://example.com/perfil-sintetico",
    }
    for campo, valor in do_site.items():
        cenario.claim_do_site(unidade, campo, valor)
    cenario.preparacao(unidade, "clinica")
    servico = cenario.servico()
    enviado = servico.enviar(
        csv(
            linha_ganha(oferta=NOME_DA_OFERTA),
            f"{SO_DO_CATALOGO},,perdido,{NOME_DA_OFERTA},",
            f"{DE_NINGUEM},,ganho,{NOME_DA_OFERTA},",
            f"{DE_NINGUEM},,ganho,Outra,",
            "123,,ganho,,",  # recusada pelo leitor: não tem oferta
        ),
        None,
    ).historico

    with servico.foto() as (arm, publicado):
        ligado = servico.ligado(arm, publicado, NOME_DA_OFERTA)
        versao_do_catalogo = publicado.versao
        recusa("oferta_inexistente", lambda: servico.ligado(arm, publicado, "Nenhuma"))

    do_catalogo = Alvo("establishment", f"catalogo:{SO_DO_CATALOGO}")
    assert (ligado.historico_id, ligado.versao_catalogo) == (
        enviado.id,
        versao_do_catalogo,
    )
    assert [(r.linha, r.alvo, r.resultado) for r in ligado.resolvido.registros] == [
        (2, unidade, Resultado.GANHO),
        (3, do_catalogo, Resultado.PERDIDO),
    ]
    assert [(d.linha, d.codigo) for d in ligado.resolvido.descartes] == [
        (4, "alvo_nao_resolvido")
    ]
    assert ligado.resolvido.total == 3
    sem_dado = dict.fromkeys((*do_site, "tipo_negocio"), ())
    assert ligado.observados == {
        unidade: {
            "uf": ("SP",),
            "municipio_codigo": ("9001",),
            "cnae_principal": ("4751201",),
            "tipo_negocio": ("clinica",),
            **{campo: (valor,) for campo, valor in do_site.items()},
        },
        do_catalogo: {
            "uf": ("RJ",),
            "municipio_codigo": ("9001",),
            "cnae_principal": ("8630504",),
            **sem_dado,
        },
    }


# ---------------------------------------------------------------- recusas
def test_issue_543_sem_historico_nao_ha_o_que_testar_nem_remover(cenario):
    servico = cenario.servico()

    recusa("historico_inexistente", lambda: servico.testar(1, None))
    recusa("historico_inexistente", lambda: servico.remover("id-1"))


def test_issue_543_remover_exige_o_id_do_historico(cenario):
    servico = cenario.servico()
    antes = servico.enviar(csv(linha_ganha()), None).historico

    recusa("historico_inexistente", lambda: servico.remover("id-errado"))
    assert guardado(servico) == antes

    servico.remover(antes.id)
    assert guardado(servico) is None


@pytest.mark.parametrize("versao", [0, -1, 2, 2**63])
def test_issue_543_versao_do_icp_que_nao_existe(cenario, versao):
    servico = cenario.servico()
    servico.enviar(csv(linha_ganha()), None)

    recusa("versao_inexistente", lambda: servico.testar(versao, None))


@pytest.mark.parametrize("oferta", ["Outra", "", "oferta sintética"])
def test_issue_543_oferta_que_o_arquivo_nao_tem(cenario, oferta):
    servico = cenario.servico()
    servico.enviar(csv(linha_ganha(oferta=NOME_DA_OFERTA)), None)

    recusa("oferta_inexistente", lambda: servico.testar(1, oferta))


def test_issue_543_catalogo_que_nao_abre_recusa_sem_gravar(cenario, tmp_path, caplog):
    antes = cenario.servico().enviar(csv(linha_ganha()), None).historico
    pasta = tmp_path / "sem-catalogo"
    servico = cenario.servico(catalogo=lambda: catalogo.abrir(pasta))

    recusa("fonte_indisponivel", servico.ler)
    recusa("fonte_indisponivel", lambda: servico.testar(1, None))
    recusa(
        "fonte_indisponivel",
        lambda: servico.enviar(csv(linha_ganha(DE_NINGUEM)), antes.id),
    )

    assert guardado(cenario.servico()) == antes
    assert "historico_catalogo_indisponivel" in caplog.text
    assert str(pasta) not in caplog.text
    servico.remover(antes.id)  # apagar não depende do catálogo


# ---------------------------------------------------------------- ranking
@pytest.mark.parametrize(
    ("oferta", "ofertas", "motivo"),
    [
        ("", PORTFOLIO, "sem_oferta"),
        ("Fora do Portfólio", PORTFOLIO, "oferta_fora_do_portfolio"),
        (NOME_DA_OFERTA, PORTFOLIO * 2, "oferta_fora_do_portfolio"),
        (NOME_DA_OFERTA, PORTFOLIO, "sem_ranking"),
    ],
)
def test_issue_543_sem_posicao_diz_por_que(cenario, oferta, ofertas, motivo):
    servico = cenario.servico(ofertas=ofertas, validar=validar_versao)
    servico.enviar(csv(linha_ganha(oferta=oferta)), None)

    resultado = servico.testar(1, oferta or None)

    assert (resultado.motivo_sem_ranking, resultado.ranking) == (motivo, None)
    assert (resultado.ganhos.com_posicao, resultado.ganhos.no_topo) == (None, None)
    assert (resultado.perdidos.com_posicao, resultado.perdidos.no_topo) == (None, None)


@pytest.mark.parametrize("oferta", [NOME_DA_OFERTA, OFERTA])
def test_issue_543_lead_do_historico_entra_com_a_posicao_do_ranking(cenario, oferta):
    banco = lead_ordenado(cenario)
    servico = servico_do_lead(cenario)
    servico.enviar(
        csv(linha_ganha(oferta=oferta), f"{SO_DO_CATALOGO},,perdido,{oferta},"), None
    )

    resultado = servico.testar(1, oferta)
    banco.arm.fechar()

    assert resultado.motivo_sem_ranking is None
    assert (resultado.ranking.pesos_versao, resultado.topo) == (1, 3)
    assert (resultado.ganhos.total, resultado.ganhos.com_posicao) == (1, 1)
    assert (resultado.ganhos.no_topo, resultado.perdidos.no_topo) == (1, 0)
    assert (resultado.perdidos.total, resultado.perdidos.com_posicao) == (1, 0)


def test_issue_543_ranking_de_outra_versao_nao_da_posicao(cenario):
    banco = lead_ordenado(cenario)
    banco.servico.gravar_icp(icp(WS_A, 2))
    servico = servico_do_lead(cenario)
    servico.enviar(csv(linha_ganha(oferta=NOME_DA_OFERTA)), None)

    resultado = servico.testar(2, NOME_DA_OFERTA)
    banco.arm.fechar()

    assert resultado.motivo_sem_ranking == "ranking_de_outra_versao"
    assert (resultado.ranking, resultado.ganhos.com_posicao) == (None, None)


def test_issue_543_o_teste_repete_o_resultado_com_as_mesmas_versoes(cenario):
    banco = lead_ordenado(cenario)
    servico = servico_do_lead(cenario)
    servico.enviar(csv(linha_ganha(oferta=NOME_DA_OFERTA)), None)

    primeiro = servico.testar(1, NOME_DA_OFERTA)
    segundo = servico.testar(1, NOME_DA_OFERTA)
    banco.arm.fechar()

    assert primeiro == segundo
    assert (primeiro.icp_versao, primeiro.parametros_versao) == (1, "h1")
    assert primeiro.versao_catalogo is not None
    assert primeiro.ranking is not None


# ---------------------------------------------------------------- isolamento
def test_issue_543_enviar_ler_testar_e_remover_nao_mudam_outra_tabela(cenario):
    banco = lead_ordenado(cenario)
    empresa = cenario.empresa("empresa-do-dominio", workspace=WS_A)
    cenario.dominio_da(empresa, "example.com", workspace=WS_A)
    servico = servico_do_lead(cenario)
    antes = contagens(cenario.arm)
    assert sum(antes.values()) > 20

    enviado = servico.enviar(
        csv(
            linha_ganha(),
            f"{SO_DO_CATALOGO},,perdido,,",
            ",example.com,ganho,,",
        ),
        None,
    ).historico
    assert (enviado.aceitos, enviado.descartes) == (3, ())  # o domínio ligou
    servico.ler()
    servico.testar(1, None)
    servico.remover(enviado.id)
    banco.arm.fechar()

    assert contagens(cenario.arm) == antes


# ---------------------------------------------------------------- composição real
def test_issue_543_parametros_e_conta_da_542_sem_dubles(cenario):
    cenario.cadastro(
        cenario.unidade(
            "unidade-1",
            empresa=cenario.empresa("empresa-1").id,
            cnpj=DA_BASE,
        ),
        DA_BASE,
        uf="SP",
    )
    HistoricoDeQualificacoes(
        cenario.arm.qualificacoes, lambda *_: None, agora=cenario.agora
    ).gravar_icp(Icp(WS, "icp", 2, ("uf:um_de:SP",)))
    servico = HistoricoDoIcp(
        workspace_id=WS,
        abrir=cenario.servico().abrir,
        de_plataforma=lambda _: False,
        ofertas=tuple,
        catalogo=cenario.servico().catalogo,
        agora=cenario.agora,
    )
    linhas = [linha_ganha(), f"{SO_DO_CATALOGO},,perdido,,"]

    parametros = servico.enviar(csv(*linhas), None).parametros
    resultado = servico.testar(2, None)

    assert (parametros.versao, parametros.hipotese) == ("h1", True)
    assert asdict(parametros)["maximo_de_linhas"] == (
        ler_parametros().parametros.maximo_de_linhas
    )
    assert (resultado.ganhos.passam, resultado.perdidos.barrados) == (1, 1)
    assert resultado.aviso == "insuficiente"
