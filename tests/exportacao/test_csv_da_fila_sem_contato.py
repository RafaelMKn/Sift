"""#489: o CSV da fila não leva contato; ele sai só pela entrega de lista. Só dado sintético."""

import csv
import io
import json

import pytest
from exportacao_suporte import OFERTA, WS_A, Banco
from fastapi.testclient import TestClient

from raio_x.exportar import COLUNAS, Unidade, gerar_csv, linha_csv
from raio_x.listas.bloqueio import MotivoDoBloqueio, TipoDeBloqueio
from raio_x.listas.lista import MotivoDoHistorico
from raio_x.listas.servico import ListasGravadas
from raio_x.web.app import criar_app
from raio_x.web.dados import montar_fila

ROTA = "/api/fila/exportar.csv"
TELEFONE, E164 = "(11) 5555-0101", "551155550101"
EMAIL = "contato@example.com"
CONTATOS = {
    "telefone": TELEFONE,
    "email": EMAIL,
    "email-codificado": "contato%40example.com",
    "wa.me": f"https://wa.me/{E164}",
}
MARCADORES = ("5555-0101", "55550101", "contato@", "contato%40")
# Como se põe um texto em cada coluna de texto da loja montada.
COLUNAS_DE_TEXTO = {
    **{
        coluna: lambda texto, coluna=coluna: {coluna: texto}
        for coluna in (
            "id",
            "dominio",
            "url_bruta",
            "url_final",
            "status",
            "tipo_negocio",
            "potencial",
            "segmento",
            "porte",
            "motivo_status",
        )
    },
    "pendencias": lambda texto: {"pendencias": [{"dimensao": "cs", "motivo": texto}]},
    "top_fit": lambda texto: {
        "fit": [{"produto": texto, "estado": "pontuado", "nota": 7}]
    },
}


def _linha(texto_csv):
    (linha,) = csv.DictReader(
        io.StringIO(texto_csv.removeprefix("\ufeff")), delimiter=";"
    )
    return linha


@pytest.mark.parametrize("contato", CONTATOS.values(), ids=CONTATOS)
@pytest.mark.parametrize("coluna", COLUNAS_DE_TEXTO)
def test_issue_489_coluna_de_texto_com_contato_sai_vazia(coluna, contato):
    loja = {"id": "1", **COLUNAS_DE_TEXTO[coluna](f"Ver {contato}")}

    texto = gerar_csv([loja])

    assert _linha(texto)[coluna] == ""
    assert not [m for m in MARCADORES if m in texto]


def test_issue_489_contatos_da_loja_nao_saem_em_coluna_alguma():
    contatos = {
        "telefones": [{"numero": TELEFONE, "e164": E164, "whatsapp": "sim"}],
        "emails": [{"email": EMAIL}],
    }

    linha = linha_csv({"id": "1", "contatos": contatos})

    assert linha["telefones"] == linha["whatsapps"] == linha["emails"] == ""
    assert not [v for v in linha.values() if v not in ("", "1")]


def test_issue_489_loja_sem_contato_no_texto_sai_como_antes():
    (loja,) = montar_fila(
        [
            {
                "id": "7",
                "url_bruta": "https://example.com/loja",
                "status_coleta": "ok",
                "liberacao": {"liberadas": ["comercial"]},
                "analise": {
                    "tipo_negocio": "padaria",
                    "potencial": {"nota": 8},
                    "segmento_porte": {"segmento": "=Varejo 2026", "porte": "micro"},
                },
                "fit": [{"produto": "Oferta", "estado": "pontuado", "nota": 7}],
                "pendencias": [{"dimensao": "cs", "motivo": "Desde 15/01/2026"}],
                "contatos": {"telefones": [], "emails": []},
                "verificacao": {"dimensoes": {"comercial": {"aprovada": True}}},
            }
        ]
    )

    linha = linha_csv(loja)

    assert tuple(linha) == COLUNAS
    assert list(linha.values()) == [
        "7",
        "example.com",
        "https://example.com/loja",
        "",
        "liberada",
        "padaria",
        "8",
        "'=Varejo 2026",
        "micro",
        "comercial",
        "",
        "",
        "",
        "Oferta (7)",
        "cs: Desde 15/01/2026",
        "",
    ]


def test_issue_489_csv_lista_previa_e_entrega_com_a_mesma_base(tmp_path):
    """As duas empresas têm página no mesmo provedor; só a primeira está bloqueada."""
    paginas = ("https://instagram.com/loja-a", "https://instagram.com/loja-b")
    emails = ("um@loja-a.example", "dois@loja-b.example")
    telefones = ("(11) 5555-0101", "(11) 5555-0202")
    (tmp_path / "resultado.json").write_text(
        json.dumps(
            [
                {
                    "id": str(n),
                    "url_bruta": pagina,
                    "status_coleta": "ok",
                    "contatos": {
                        "telefones": [{"numero": telefone, "e164": telefone}],
                        "emails": [{"email": email}],
                    },
                }
                for n, (pagina, email, telefone) in enumerate(
                    zip(paginas, emails, telefones, strict=True), 1
                )
            ]
        ),
        encoding="utf-8",
    )
    banco = Banco(tmp_path / "banco")
    alvos = [
        banco.semear(
            WS_A,
            nome,
            dominio="instagram.com",
            valores={"email": email, "telefone": telefone},
        )
        for nome, email, telefone in zip(
            ("uma", "outra"), emails, telefones, strict=True
        )
    ]
    banco.listas.criar_lista(WS_A, "lista", OFERTA, "Lista")
    banco.listas.incluir_varios(
        WS_A,
        "lista",
        [(a, "geral") for a in alvos],
        motivo=MotivoDoHistorico.SELECAO,
    )
    banco.listas.bloquear(
        WS_A,
        TipoDeBloqueio.COMPANY,
        alvos[0].id,
        MotivoDoBloqueio.RECLAMACAO,
        autor="Pessoa",
    )
    unidades = [Unidade(a, OFERTA) for a in alvos]

    # A porta de contatos do suporte é vazia; a lista lê os contatos gravados, como na web.
    listas = ListasGravadas(banco.arm.listas, vigente=banco.qualificacoes.vigente)
    itens = listas.pesquisa(WS_A, "lista", limite=10).itens
    previa = banco.exportacoes.previa(WS_A, unidades)
    entrega = banco.gerar(*unidades).arquivo
    banco.arm.fechar()
    app = criar_app(tmp_path, dist=tmp_path / "sem-dist")
    fila = TestClient(app).get(ROTA).text

    bloqueados = {i.vinculo.chave.alvo: i.motivo_do_bloqueio for i in itens}
    assert bloqueados[alvos[0]] is not None and bloqueados[alvos[1]] is None
    assert [m.motivo and m.motivo.value for m in previa.membros] == ["bloqueado", None]
    assert emails[0] not in entrega and emails[1] in entrega
    assert not [v for v in (*emails, "55550101", "55550202", "5555-") if v in fila]
    assert "https://instagram.com/loja-b" in fila


@pytest.mark.parametrize(
    ("parametros", "status", "detalhe"),
    [
        ({"filtro": "marcador-recebido"}, 422, "Filtro inválido."),
        ({"porte": "marcador-recebido"}, 422, "Porte inválido."),
        ({"lote_id": "marcador-recebido"}, 404, "Lote não encontrado."),
    ],
)
def test_erro_da_exportacao_nao_repete_o_valor_recebido(
    tmp_path, parametros, status, detalhe
):
    app = criar_app(tmp_path, dist=tmp_path / "sem-dist")

    resposta = TestClient(app).get(ROTA, params=parametros)

    assert resposta.status_code == status
    assert resposta.json() == {"detail": detalhe}
