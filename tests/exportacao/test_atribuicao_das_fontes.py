"""Crédito da Receita Federal e do OpenStreetMap no CSV da entrega (#520). Só dados sintéticos.

Os textos esperados saem do catálogo de fontes: a exportação não o importa, e estes testes comparam.
"""

from datetime import timedelta

import pytest
from catalogo_sintetico import cnpj_sintetico
from exportacao_suporte import OFERTA, SITE, VALORES, WS_A

from raio_x.catalogo.modelo import fonte_osm, fonte_rfb
from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.evidencias import Dimensao, Natureza
from raio_x.exportar import Unidade, atribuicao, servico
from raio_x.observacoes import ServicoObservacoes

RFB, OSM = "Dados abertos RFB/CNPJ", "OpenStreetMap (Geofabrik + Pyosmium)"
RECEITA = fonte_rfb("sintetica").atribuicao
MAPA = fonte_osm("sintetica").atribuicao
NOME = "Padaria Sintética"
ENDERECO = "Rua Sintética, 100"
RAIZ = cnpj_sintetico(1)[:8]
#: O crédito do OpenStreetMap leva o endereço da licença junto da base entregue (#531).
CREDITO_DO_MAPA = (
    "Dados do OpenStreetMap e seus contribuidores, licença ODbL: "
    "https://opendatacommons.org/licenses/odbl/1-0/"
)


def semear(banco, **trocas) -> Alvo:
    """Mais uma Company no banco, sem CNPJ e só com dado do site, salvo o que for trocado."""
    return banco.semear(WS_A, "credito", dominio="credito.example.com", **trocas)


def apelidar(banco, alvo: Alvo, origem: str, nome: str = NOME) -> None:
    ServicoEmpresas(banco.arm.empresas).registrar_alias(WS_A, alvo, nome, origem)


def unidade_da(banco, alvo: Alvo) -> Alvo:
    banco.arm.empresas.inserir_estabelecimento(
        WS_A, "loja-nova", alvo.id, None, None, banco.agora.isoformat()
    )
    return Alvo("establishment", "loja-nova")


def apoiar(banco, alvo: Alvo, claim_id: str, campo: str, politica: str, trecho=None):
    """Mais uma Evidence do campo, de outra fonte, no Claim dito (criado aqui se não houver)."""
    trecho = trecho or VALORES[campo]
    recurso = (
        ServicoEmpresas(banco.arm.empresas)
        .registrar_recurso(WS_A, "dominio", "outra.example.com")
        .entidade
    )
    observacoes = ServicoObservacoes(banco.arm.observacoes)
    ocorrencia = observacoes.registrar_ocorrencia(
        WS_A,
        recurso,
        fonte="site",
        referencia_de_origem="https://outra.example.com/",
        execucao=f"exec-{claim_id}",
        politica_fonte=politica,
    ).entidade
    snapshot = observacoes.registrar_snapshot(
        WS_A, ocorrencia, f"<p>{trecho}</p>".encode(), capturado_em=banco.agora
    ).entidade
    if banco.evidencias.obter_claim(WS_A, claim_id) is None:
        banco.evidencias.registrar_claim(
            WS_A,
            alvo=alvo,
            campo=campo,
            valor=VALORES[campo],
            dimensao=Dimensao.COMERCIAL,
            natureza=Natureza.FATO,
            claim_id=claim_id,
        )
    banco.evidencias.registrar_evidencia(
        WS_A,
        snapshot_id=snapshot.snapshot_id,
        trecho=trecho,
        url_origem="https://outra.example.com/",
        tipo="observado",
        evidence_id=f"ev-outra-{claim_id}",
    )
    banco.evidencias.vincular(WS_A, claim_id, f"ev-outra-{claim_id}")


def celulas(banco, alvo: Alvo) -> dict[str, str]:
    (membro,) = banco.exportacoes.previa(WS_A, (Unidade(alvo, OFERTA),)).membros
    assert membro.incluido, (membro.motivo, membro.detalhe)
    return servico.celulas_do_arquivo(membro)


def credito(banco, alvo: Alvo) -> str:
    return celulas(banco, alvo)["atribuicao"]


# ------------------------------------------------------------------ as duas fontes e nenhuma
def test_nome_do_osm_e_cnpj_da_receita_creditam_as_duas_fontes(banco):
    alvo = semear(banco, cnpj_raiz=RAIZ)
    apelidar(banco, alvo, "osm")

    assert credito(banco, alvo) == f"{RECEITA} (cnpj) | {MAPA} (nome)"


def test_issue_531_o_credito_do_openstreetmap_leva_o_endereco_da_licenca(banco):
    alvo = semear(banco, cnpj_raiz=RAIZ)
    apelidar(banco, alvo, "osm")

    assert MAPA == CREDITO_DO_MAPA
    assert credito(banco, alvo) == f"{RECEITA} (cnpj) | {CREDITO_DO_MAPA} (nome)"


def test_linha_so_com_dado_da_receita_credita_so_a_receita(banco):
    alvo = semear(banco, cnpj_raiz=RAIZ, politicas=dict.fromkeys(VALORES, RFB))
    apelidar(banco, alvo, "rfb")

    assert credito(banco, alvo) == (
        f"{RECEITA} (nome, cnpj, segmento, telefones, emails, evidencia, fonte)"
    )


def test_sem_cnpj_e_so_com_dado_do_site_a_celula_sai_vazia(banco):
    linha = celulas(banco, banco.alvo(WS_A))

    assert all(
        linha[c] for c in ("nome", "segmento", "telefones", "emails", "evidencia")
    )
    assert linha["atribuicao"] == ""


# ------------------------------------------------------------------ nome e CNPJ
def test_mesmo_nome_gravado_pelas_duas_fontes_credita_as_duas(banco):
    alvo = semear(banco)
    apelidar(banco, alvo, "rfb")
    apelidar(banco, alvo, "osm")

    assert credito(banco, alvo) == f"{RECEITA} (nome) | {MAPA} (nome)"


def test_apelido_de_origem_desconhecida_nao_credita_nem_da_erro(banco):
    alvo = semear(banco, cnpj_raiz=RAIZ)
    apelidar(banco, alvo, "planilha")

    assert credito(banco, alvo) == f"{RECEITA} (cnpj)"


def test_sem_apelido_igual_e_com_cnpj_o_nome_e_da_receita(banco):
    alvo = semear(banco, cnpj_raiz=RAIZ)
    apelidar(banco, alvo, "osm", "Outra Padaria Sintética")

    assert credito(banco, alvo) == f"{RECEITA} (nome, cnpj)"


def test_unidade_sem_cnpj_proprio_credita_o_nome_pelo_cnpj_da_empresa(banco):
    alvo = semear(banco, unidade=True, cnpj_raiz=RAIZ)

    linha = celulas(banco, alvo)

    assert linha["cnpj"] == ""
    assert linha["atribuicao"] == f"{RECEITA} (nome)"


def test_apelido_vale_sem_olhar_acento_caixa_e_espacos(banco):
    alvo = semear(banco)
    apelidar(banco, alvo, "osm", "PADARIA   SINTETICA")

    assert credito(banco, alvo) == f"{MAPA} (nome)"


def test_linha_da_empresa_usa_o_apelido_gravado_na_unidade(banco):
    alvo = semear(banco)
    apelidar(banco, unidade_da(banco, alvo), "osm")

    assert credito(banco, alvo) == f"{MAPA} (nome)"


def test_linha_da_unidade_usa_o_apelido_gravado_na_empresa(banco):
    alvo = semear(banco, unidade=True)
    apelidar(banco, banco.alvo(WS_A, "credito"), "osm")

    assert credito(banco, alvo) == f"{MAPA} (nome)"


def test_linha_da_unidade_usa_o_apelido_gravado_em_outra_unidade_da_empresa(banco):
    # O nome da linha é o da Company, e ela pode ter nascido com o apelido de outra unidade.
    alvo = semear(banco, unidade=True)
    apelidar(banco, unidade_da(banco, banco.alvo(WS_A, "credito")), "osm")

    assert credito(banco, alvo) == f"{MAPA} (nome)"


def test_nome_que_nao_normaliza_nao_derruba_a_exportacao():
    # Só um acento solto: não sobra nada para comparar.
    assert atribuicao.fontes_do_nome("\u0301", [], RAIZ) == {"rfb"}


# ------------------------------------------------------------------ Claims e Evidence
def test_cada_coluna_credita_a_fonte_do_claim_dela(banco):
    alvo = semear(banco, politicas={"telefone": OSM, "email": RFB})

    assert credito(banco, alvo) == f"{RECEITA} (emails) | {MAPA} (telefones)"


def test_trecho_de_claim_da_receita_credita_evidencia_e_fonte(banco):
    alvo = semear(banco, politicas={"canal_de_atendimento": RFB})

    assert credito(banco, alvo) == f"{RECEITA} (evidencia, fonte)"


@pytest.mark.parametrize(
    "ultimo,politica,colunas",
    [
        # Sai o trecho mais recente: o da página do site não é creditado.
        ("canal_de_atendimento", SITE, "segmento"),
        ("cnae_principal", RFB, "segmento, evidencia, fonte"),
    ],
)
def test_evidencia_e_fonte_creditam_so_a_origem_do_trecho_que_saiu(
    banco, ultimo, politica, colunas
):
    alvo = semear(banco, politicas={"cnae_principal": RFB}, citar_tudo=True)
    banco.agora += timedelta(seconds=1)
    apoiar(banco, alvo, f"{alvo.id}-{ultimo}", ultimo, politica)

    assert credito(banco, alvo) == f"{RECEITA} ({colunas})"


def test_valor_apoiado_tambem_pela_receita_a_credita(banco):
    alvo = semear(banco)
    apoiar(banco, alvo, f"{alvo.id}-cnae_principal", "cnae_principal", RFB)

    assert credito(banco, alvo) == f"{RECEITA} (segmento)"


def test_outro_claim_com_o_mesmo_segmento_tambem_credita(banco):
    alvo = semear(banco)
    apoiar(banco, alvo, f"{alvo.id}-cnae-2", "cnae_principal", RFB)

    assert credito(banco, alvo) == f"{RECEITA} (segmento)"


def test_evidence_que_nao_sustenta_o_valor_nao_credita(banco):
    alvo = semear(banco)
    claim = f"{alvo.id}-cnae_principal"
    apoiar(banco, alvo, claim, "cnae_principal", RFB, trecho="trecho sem o código")

    linha = celulas(banco, alvo)

    assert linha["segmento"] and linha["atribuicao"] == ""


# ------------------------------------------------------------------ só o que saiu
@pytest.mark.parametrize(
    "nome,esperado",
    [
        (NOME, f"{RECEITA} (cnpj) | {MAPA} (nome)"),
        # A regra de endereço tira o nome da linha, e o crédito dele sai junto.
        (ENDERECO, f"{RECEITA} (cnpj)"),
    ],
)
def test_coluna_omitida_nao_entra_entre_parenteses(banco, nome, esperado):
    alvo = semear(banco, cnpj_raiz=RAIZ, razao=nome)
    apelidar(banco, alvo, "osm", nome)

    linha = celulas(banco, alvo)

    assert (linha["nome"] == "") is (nome == ENDERECO)
    assert linha["atribuicao"] == esperado


# ------------------------------------------------------------------ catálogo e registro
def test_o_texto_de_cada_fonte_e_o_do_catalogo():
    assert atribuicao.TEXTOS == {"rfb": RECEITA, "osm": MAPA}


def test_exportacao_nova_grava_a_versao_2_e_a_antiga_continua_com_a_1(
    banco, monkeypatch
):
    monkeypatch.setattr(servico, "VERSAO_DAS_COLUNAS", 1)
    antiga = banco.gerar()
    monkeypatch.undo()
    banco.agora += timedelta(seconds=1)

    nova = banco.gerar()

    historico, _ = banco.exportacoes.historico(WS_A, limite=10)
    assert [(x.export_id, x.versao_das_colunas) for x in historico] == [
        (nova.export_id, 2),
        (antiga.export_id, 1),
    ]
    assert banco.exportacoes.obter(WS_A, antiga.export_id).previa.membros
    assert nova.arquivo.lstrip("\ufeff").split("\r\n")[0] == (
        "alvo_tipo;alvo_id;oferta_id;nome;cnpj;segmento;telefones;emails;fit;posicao;"
        "versao_do_ranking;hipotese;pergunta;data;evidencia;fonte;atribuicao"
    )
