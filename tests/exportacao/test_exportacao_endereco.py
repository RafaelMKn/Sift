"""#459: o endereço de qualquer registro do mesmo Lead não sai em célula nenhuma. Só dado sintético."""

import pytest
from exportacao_suporte import INICIO, OFERTA, SITE, WS_A, WS_B

from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.evidencias import Dimensao, Natureza
from raio_x.exportar import MotivoDoCampo, Unidade
from raio_x.observacoes import ServicoObservacoes
from raio_x.oportunidades import Proposicao

pytestmark = pytest.mark.integracao

# Sem tipo de logradouro e sem CEP: só a comparação com o guardado o reconhece.
ENDERECO = "Sintetica Delta, 8, Bloco Modelo"
ORIGENS = (
    "afirmacao_da_empresa",
    "afirmacao_da_unidade",
    "correcao_da_afirmacao",
    "cadastro_da_unidade",
    "leitura_da_empresa",
)


def _semear(banco, texto, *, unidade):
    """O Lead com `texto` na hipótese; devolve o alvo dele."""
    proposicao = Proposicao(hipotese=texto, pergunta="Como atendem hoje?")
    banco.semear(WS_A, "lead", proposicao=proposicao, unidade=unidade)
    if unidade:
        return Alvo("establishment", f"loja-lead-{WS_A}")
    banco.arm.empresas.inserir_estabelecimento(
        WS_A, f"loja-lead-{WS_A}", f"lead-{WS_A}", None, None, INICIO.isoformat()
    )
    return Alvo("company", f"lead-{WS_A}")


def _afirmar(banco, alvo, valor, ws=WS_A):
    claim_id = f"{alvo.id}-endereco"
    banco.evidencias.registrar_claim(
        ws,
        alvo=alvo,
        campo="endereco",
        valor=valor,
        dimensao=Dimensao.RISCO,
        natureza=Natureza.FATO,
        claim_id=claim_id,
    )
    return claim_id


def _guardar(banco, origem, company, loja):
    """Põe `ENDERECO` num registro ligado ao Lead."""
    if origem == "afirmacao_da_empresa":
        _afirmar(banco, company, ENDERECO)
    elif origem == "afirmacao_da_unidade":
        _afirmar(banco, loja, ENDERECO)
    elif origem == "correcao_da_afirmacao":
        claim_id = _afirmar(banco, company, ENDERECO)
        banco.evidencias.registrar_revisao(
            WS_A,
            claim_id,
            revisor="Pessoa",
            motivo="m",
            valor_corrigido="nao informado",
        )
    elif origem == "cadastro_da_unidade":
        banco.arm.empresas.inserir_estabelecimento(
            WS_A, "outra-loja", company.id, None, ENDERECO, INICIO.isoformat()
        )
    else:
        _ler(banco, company, ENDERECO)


def _ler(banco, alvo, valor):
    observacoes = ServicoObservacoes(banco.arm.observacoes)
    empresas = ServicoEmpresas(banco.arm.empresas, novo_id=lambda: "sem-uso")
    pagina = empresas.registrar_recurso(WS_A, "dominio", "example.com").entidade
    ocorrencia = observacoes.registrar_ocorrencia(
        WS_A,
        pagina,
        fonte="site",
        referencia_de_origem="https://example.com/",
        execucao="exec-leitura",
        politica_fonte=SITE,
    ).entidade
    snapshot = observacoes.registrar_snapshot(
        WS_A, ocorrencia, b"<p>leitura</p>", capturado_em=banco.agora
    ).entidade
    observacoes.registrar_observacao(
        WS_A,
        snapshot=snapshot,
        ocorrencia=ocorrencia,
        recurso=pagina,
        campo="endereco",
        valor=valor,
        versao_extracao="v1",
        lido_em=banco.agora,
        alvo=alvo,
    )


def _membro(banco, alvo):
    entrega = banco.gerar(Unidade(alvo, OFERTA))
    (membro,) = entrega.previa.membros
    assert membro.motivo is None
    return entrega, membro


def _motivos(membro, coluna):
    return [c.motivo for c in membro.campos if c.campo == coluna]


@pytest.mark.parametrize("unidade", [False, True], ids=["lead_empresa", "lead_unidade"])
@pytest.mark.parametrize("origem", ORIGENS)
def test_issue_459_endereco_de_registro_do_lead_nao_sai(banco, origem, unidade):
    alvo = _semear(banco, f"Visitar {ENDERECO} cedo", unidade=unidade)
    company = Alvo("company", f"lead-{WS_A}")
    _guardar(banco, origem, company, Alvo("establishment", f"loja-lead-{WS_A}"))

    entrega, membro = _membro(banco, alvo)

    assert "delta" not in entrega.arquivo.casefold()
    assert _motivos(membro, "hipotese") == [MotivoDoCampo.DADO_VEDADO_NO_TEXTO]


@pytest.mark.parametrize(
    "texto",
    [
        "Visitar SINTÉTICA DELTA 8 - bloco modelo",
        "Visitar sintetica-delta,8,bloco.modelo",
        "Visitar a R. Sintetica Delta",
        "CEP 01000-000 atendido.",
    ],
)
def test_issue_459_outra_grafia_tambem_esvazia_a_celula(banco, texto):
    alvo = _semear(banco, texto, unidade=False)
    _afirmar(banco, alvo, ENDERECO)

    entrega, membro = _membro(banco, alvo)

    assert "delta" not in entrega.arquivo.casefold()
    assert _motivos(membro, "hipotese") == [MotivoDoCampo.DADO_VEDADO_NO_TEXTO]


@pytest.mark.parametrize(
    ("texto", "gravado"),
    [
        ("fica na rua pará, 100", "Rua Pará, 100, Bairro Exemplo"),
        ("fica na rua para 100", "Rua Pará, 100, Bairro Exemplo"),
        ("fica na rua e, 12", "Rua E, 12, Bairro Exemplo"),
        ("fica na avenida por do sol, 45", "Avenida Por do Sol, 45, Bairro Exemplo"),
    ],
)
def test_issue_459_logradouro_em_minusculas_esvazia_a_celula(banco, texto, gravado):
    alvo = _semear(banco, texto, unidade=False)
    _afirmar(banco, alvo, gravado)

    entrega, membro = _membro(banco, alvo)

    assert texto not in entrega.arquivo
    assert _motivos(membro, "hipotese") == [MotivoDoCampo.DADO_VEDADO_NO_TEXTO]


def test_issue_459_endereco_de_outra_empresa_ou_workspace_nao_esvazia(banco):
    texto = f"Visitar {ENDERECO} cedo"
    alvo = _semear(banco, texto, unidade=False)
    banco.semear(WS_A, "vizinha")
    _afirmar(banco, banco.alvo(WS_A, "vizinha"), ENDERECO)
    banco.arm.empresas.inserir_estabelecimento(
        WS_A, "loja-vizinha", f"vizinha-{WS_A}", None, ENDERECO, INICIO.isoformat()
    )
    _afirmar(banco, Alvo("company", f"empresa-{WS_B}"), ENDERECO, ws=WS_B)

    _, membro = _membro(banco, alvo)

    assert membro.celulas["hipotese"] == texto


@pytest.mark.parametrize(
    "texto",
    [
        "Visitar a Rua, Modelo",
        "Visitar a RUA (MODELO)",
        "Visitar a R Modelo",
        "Visitar a Pç Modelo",
        "Visitar a Vila Modelo, 45",
        "Visitar a Tv Modelo 45",
        "Visitar Qd 5",
        "Visitar BR-116",
        "https://example.com/via-modelo-45",
    ],
)
def test_issue_485_grafia_nova_esvazia_a_celula(banco, texto):
    alvo = _semear(banco, texto, unidade=False)

    entrega, membro = _membro(banco, alvo)

    assert texto not in entrega.arquivo
    assert _motivos(membro, "hipotese") == [MotivoDoCampo.DADO_VEDADO_NO_TEXTO]


@pytest.mark.parametrize(
    "texto",
    [
        "Atendimento via WhatsApp.",
        "Clientes da Vila Modelo.",
        "Anúncios em TV aberta.",
    ],
)
def test_issue_485_palavra_comum_parecida_sai_na_celula(banco, texto):
    alvo = _semear(banco, texto, unidade=False)

    _, membro = _membro(banco, alvo)

    assert membro.celulas["hipotese"] == texto


@pytest.mark.parametrize("nome", ["J R Modelo", "A & R Modelo", "Modelo R S"])
def test_issue_495_r_isolado_sai_na_coluna_nome(banco, nome):
    banco.semear(WS_A, "lead", razao=nome)

    _, membro = _membro(banco, banco.alvo(WS_A, "lead"))

    assert membro.celulas["nome"] == nome
    assert _motivos(membro, "nome") == [None]


@pytest.mark.parametrize("nome", ["R Modelo 45", "Lanches Via Modelo n° 45"])
def test_issue_495_logradouro_com_numero_nao_sai_na_coluna_nome(banco, nome):
    banco.semear(WS_A, "lead", razao=nome)

    entrega, membro = _membro(banco, banco.alvo(WS_A, "lead"))

    assert nome not in entrega.arquivo
    assert _motivos(membro, "nome") == [MotivoDoCampo.DADO_VEDADO_NO_TEXTO]


def test_issue_495_r_isolado_fora_da_coluna_nome_continua_oculto(banco):
    alvo = _semear(banco, "Visitar J R Modelo", unidade=False)

    _, membro = _membro(banco, alvo)

    assert _motivos(membro, "hipotese") == [MotivoDoCampo.DADO_VEDADO_NO_TEXTO]


@pytest.mark.parametrize(
    "texto",
    [
        "Visitar Via Modelo n° 45",
        "Visitar Vila Modelo s/n",
        "Visitar Quadra A",
        "Visitar SP-310",
        "Visitar o Jardim Modelo, 45",
        "Visitar Rua<br>Modelo",
        "BR/230",
        "https://example.com/r/modelo/45",
    ],
)
def test_issue_495_escrita_usual_esvazia_a_celula(banco, texto):
    alvo = _semear(banco, texto, unidade=False)

    entrega, membro = _membro(banco, alvo)

    assert texto not in entrega.arquivo
    assert _motivos(membro, "hipotese") == [MotivoDoCampo.DADO_VEDADO_NO_TEXTO]
