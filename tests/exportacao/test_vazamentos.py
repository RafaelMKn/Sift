"""Laudo do PR #448: nada do que é vedado chega ao arquivo da entrega. Dados sintéticos."""

from datetime import timedelta

import pytest
from exportacao_suporte import (
    INICIO,
    OFERTA,
    TELEFONE,
    VALIDADE,
    WS_A,
    Banco,
)
from test_entrega import VEDADA, linhas, omitidos, registro_em_texto

from raio_x.exportar import MotivoDeExclusao, MotivoDoCampo, Unidade
from raio_x.exportar.fila import aplicar_bloqueios, gerar_csv
from raio_x.listas.bloqueio import MotivoDoBloqueio, TipoDeBloqueio
from raio_x.mascara_cpf import CPF_MASCARA
from raio_x.oportunidades import Proposicao

VEDADOS = {
    "endereco": "Rua das Acácias Inventadas, 10",
    "descricao_institucional": "Padaria familiar descrita no próprio site",
    "perfil_social": "https://social.example/padaria-inventada",
}


@pytest.fixture
def banco(tmp_path):
    return Banco(tmp_path)


def _entrega(banco, hipotese="Atendimento manual.", **trocas):
    """A análise cita todos os Claims do alvo, como em produção."""
    alvo = banco.semear(WS_A, "tudo", citar_tudo=True, **trocas)
    if hipotese != "Atendimento manual.":
        banco.analisar(
            WS_A,
            alvo,
            Proposicao(hipotese=hipotese, pergunta="Como atendem?"),
            citar=("canal_de_atendimento",),
        )
    return banco.gerar(Unidade(alvo, OFERTA))


@pytest.mark.parametrize("campo", sorted(VEDADOS))
def test_campo_vedado_nao_aparece_em_coluna_nenhuma(banco, campo):
    # O trecho vedado é o mais recente, o que a coluna `evidencia` escolheria.
    entrega = _entrega(banco, valores=VEDADOS, ultimo=campo)

    for valor in VEDADOS.values():
        assert valor not in entrega.arquivo
        assert valor not in registro_em_texto(banco)
    (linha,) = linhas(entrega.arquivo)
    assert linha["evidencia"] and linha["fonte"]


@pytest.mark.parametrize("campo", sorted(VEDADOS))
def test_texto_que_repete_dado_vedado_sai_vazio(banco, campo):
    entrega = _entrega(
        banco, f"Vimos: {VEDADOS[campo].upper()}.", valores=VEDADOS, ultimo=campo
    )

    (membro,) = entrega.previa.incluidos
    assert VEDADOS[campo].casefold() not in entrega.arquivo.casefold()
    assert ("hipotese", MotivoDoCampo.DADO_VEDADO_NO_TEXTO) in omitidos(membro)


RAZAO = "Maria Inventada de Souza"


@pytest.mark.parametrize("sufixo", ["", f" {CPF_MASCARA}"], ids=["aberta", "mascara"])
@pytest.mark.parametrize("campo", ["razao_social", "nome_empresarial"])
def test_razao_social_nao_sai_na_evidencia_e_o_permitido_sai(banco, campo, sufixo):
    # A razão social é o trecho mais recente e o outro Claim citado continua valendo.
    entrega = _entrega(banco, valores={campo: RAZAO + sufixo}, ultimo=campo)

    assert RAZAO not in entrega.arquivo
    assert RAZAO not in registro_em_texto(banco)
    (linha,) = linhas(entrega.arquivo)
    assert linha["evidencia"] and linha["fonte"]


def test_razao_social_restrita_nao_abre_caminho_para_o_endereco(banco):
    entrega = _entrega(
        banco,
        valores={"razao_social": RAZAO, "endereco": VEDADOS["endereco"]},
        politicas={"razao_social": VEDADA},
        ultimo="endereco",
    )

    assert len(entrega.previa.incluidos) == 1
    assert VEDADOS["endereco"] not in entrega.arquivo
    assert RAZAO not in entrega.arquivo


GRAFIAS = [
    "(11) 5555-0199",
    "(11) 95555-0199",
    "(11) 5555\u20130199",
    "(11) 95555\u20130199",
    "11 5555\u20110199",
    "11 5555\u22120199",
    "5555.0199",
    "5555 0199",
    "55550199",
    "955550199",
    "Ramal 55550199",
    "1155550199",
    "1155550199 1155550200",
    "11955550199 11955550200",
    "11955550199 - 1155550200",
    "WhatsApp 11955550199 24h",
    "2015 11955550199",
    "11 955550199 2 lojas",
    "CEP 01000-000 11955550199",
    "\uff11\uff11 \uff15\uff15\uff15\uff15-\uff10\uff11\uff19\uff19",
    "11 5555\u200b0199",
    "(21) 5555-0101",
    "5555-0101",
    "11/5555/0199",
    "11_5555_0199",
    "11.5555.0199",
    "+55 11 5555-0199",
    "wa.me/551155550199",
    "tel:1155550199",
    "R$ 11955550199",
    "outra@example.org",
    "OUTRA@EXAMPLE.ORG",
    "outra%40example.org",
    "outra [at] example.org",
    "outra (arroba) example.org",
    "outra arroba example.org",
    "outra @ example.org",
]


@pytest.mark.parametrize("grafia", GRAFIAS)
def test_contato_na_hipotese_e_na_pergunta_nao_chega_ao_arquivo(banco, grafia):
    frase = f"Falar em {grafia} hoje."
    alvo = banco.semear(
        WS_A, "grafia", proposicao=Proposicao(hipotese=frase, pergunta=frase)
    )

    entrega = banco.gerar(Unidade(alvo, OFERTA))

    (membro,) = entrega.previa.incluidos
    assert frase not in entrega.arquivo
    for coluna in ("hipotese", "pergunta"):
        assert membro.celulas.get(coluna) is None
        assert (coluna, MotivoDoCampo.CONTATO_NO_TEXTO) in omitidos(membro)


@pytest.mark.parametrize("grafia", GRAFIAS)
def test_contato_no_trecho_nao_chega_ao_arquivo(banco, grafia):
    trecho = f"Contato {grafia} aqui."
    entrega = _entrega(
        banco, valores={"cnae_principal": trecho}, ultimo="cnae_principal"
    )

    (membro,) = entrega.previa.incluidos
    assert trecho not in entrega.arquivo
    assert membro.celulas.get("evidencia") is None
    assert ("evidencia", MotivoDoCampo.CONTATO_NO_TEXTO) in omitidos(membro)


@pytest.mark.parametrize(
    "texto",
    [
        "CNPJ 11.222.333/0001-81 conferido.",
        "CEP 01000-000 atendido.",
        "Aberta em 10/03/2015 e revista em 2026-01-15.",
        "Planos a partir de R$ 1.299,90 ao mês.",
        "Atende das 9 às 18, desde 2015, em 3 lojas.",
        "CNAE 4721-1/02.",
        f"Confirmar o {TELEFONE}.",
        "Confirmar o +55 11 5555-0101.",
    ],
)
def test_numero_que_nao_e_contato_vedado_continua_saindo(banco, texto):
    (linha,) = linhas(_entrega(banco, texto).arquivo)

    assert linha["hipotese"] == texto


@pytest.mark.parametrize("motivo", ["restrito", "vencido"])
def test_analise_que_cita_o_que_nao_vale_fica_fora(banco, motivo):
    alvo = banco.semear(WS_A, "citacao", citar_tudo=True)
    if motivo == "restrito":
        # A política da fonte mudou depois da análise.
        banco.exportacoes._fonte_restrita = lambda politica: True
    else:
        banco.agora += VALIDADE - timedelta(days=1)
        banco.qualificar(WS_A, alvo)

    (membro,) = banco.gerar(Unidade(alvo, OFERTA)).previa.incluidos

    assert {"hipotese", "pergunta", "evidencia"} & set(membro.celulas) == set()


def test_dominio_bloqueado_citado_em_texto_sai_vazio(banco):
    banco.listas.bloquear(
        WS_A,
        TipoDeBloqueio.DOMINIO,
        "example.net",
        MotivoDoBloqueio.RECLAMACAO,
        autor="Pessoa",
    )

    (linha,) = linhas(_entrega(banco, "Ver example.net antes.").arquivo)

    assert linha["hipotese"] == ""


GRAFIAS_NO_CSV = [g for g in GRAFIAS if "0199" in g or "\uff19" in g]


@pytest.mark.parametrize("grafia", [*GRAFIAS_NO_CSV, "outra%40example.org"])
@pytest.mark.parametrize("coluna", ["url_bruta", "url_final", "motivo_status"])
def test_csv_da_fila_nao_leva_o_bloqueado_em_texto(banco, coluna, grafia):
    for tipo, bloqueado in (
        (TipoDeBloqueio.TELEFONE, "(11) 5555-0199"),
        (TipoDeBloqueio.TELEFONE, "(11) 95555-0199"),
        (TipoDeBloqueio.EMAIL, "outra@example.org"),
    ):
        banco.listas.bloquear(
            WS_A, tipo, bloqueado, MotivoDoBloqueio.RECLAMACAO, autor="Pessoa"
        )
    valor = f"https://example.com/{grafia}"
    loja = {"id": "1", "url_bruta": "https://example.com/", coluna: valor}

    limpas, total = aplicar_bloqueios([loja], banco.bloqueios(WS_A), WS_A)

    assert total == 1
    assert valor not in gerar_csv(limpas)
    assert aplicar_bloqueios([loja], (), WS_A) == ([loja], 0)


@pytest.mark.parametrize("bloqueado", [TELEFONE, "(11) 5555-0303"])
def test_bloqueio_vale_para_o_valor_original_e_o_corrigido(banco, bloqueado):
    alvo = banco.semear(WS_A, "correcao")
    banco.agora += timedelta(hours=1)
    banco.evidencias.registrar_revisao(
        WS_A,
        f"{alvo.id}-telefone",
        revisor="Pessoa",
        motivo="Número trocado",
        valor_corrigido="(11) 5555-0303",
    )
    banco.listas.bloquear(
        WS_A,
        TipoDeBloqueio.TELEFONE,
        bloqueado,
        MotivoDoBloqueio.RECLAMACAO,
        autor="Pessoa",
    )

    (membro,) = banco.gerar(Unidade(alvo, OFERTA)).previa.excluidos

    assert membro.motivo is MotivoDeExclusao.BLOQUEADO


@pytest.mark.parametrize("microssegundos", [0, 1, 123456, 999999])
def test_fonte_sai_com_o_horario_da_coleta(banco, microssegundos):
    banco.agora = coleta = INICIO.replace(microsecond=microssegundos)

    (linha,) = linhas(_entrega(banco).arquivo)

    assert linha["fonte"] == f"https://example.com/ ({coleta.isoformat()})"


def test_fonte_com_contato_na_url_continua_vazia(banco):
    entrega = _entrega(banco, dominio="11955550199.example.com")

    (membro,) = entrega.previa.incluidos
    assert "11955550199" not in entrega.arquivo
    assert membro.celulas.get("fonte") is None
    assert ("fonte", MotivoDoCampo.CONTATO_NO_TEXTO) in omitidos(membro)
