"""Seeds idempotentes (ADR 0003): kit, produtos, revisores e decisões HIL dos CSVs."""

from pathlib import Path

import pytest

from raio_x.db.migracoes import migrar
from raio_x.db.seed import seed_kit

pytestmark = [pytest.mark.db, pytest.mark.integracao]

DATA = Path(__file__).resolve().parent.parent / "data"


def test_seed_kit_preserva_id_e_url_bruta_das_10_linhas(conn):
    migrar(conn)
    seed_kit(conn, DATA / "urls_exemplo.csv")
    linhas = conn.execute(
        "SELECT e.id_origem, e.url_bruta, e.origem, l.tipo FROM entrada e JOIN lote l ON l.id = e.lote_id "
        "ORDER BY e.id_origem::int"
    ).fetchall()
    assert len(linhas) == 10
    assert linhas[0] == ("1", "www.python.org", "planilha", "planilha_kit")


def test_seed_kit_rodado_duas_vezes_nao_duplica(conn):
    migrar(conn)
    seed_kit(conn, DATA / "urls_exemplo.csv")
    seed_kit(conn, DATA / "urls_exemplo.csv")
    assert conn.execute("SELECT count(*) FROM entrada").fetchone()[0] == 10
    assert conn.execute("SELECT count(*) FROM lote").fetchone()[0] == 1


def test_seed_produtos_carrega_quatro_ofertas_e_categoria_na_coluna_existente(conn):
    from raio_x.db.seed import seed_produtos

    migrar(conn)
    assert seed_produtos(conn, DATA / "portfolio_padrao.csv") == 4
    assert conn.execute(
        "SELECT nome, card_kit FROM produto ORDER BY nome"
    ).fetchall() == [
        ("Agentes de IA sob medida", "Inteligência Artificial"),
        ("Automação de processos (n8n)", "Automação"),
        ("Integrações CRM/ERP", "Integrações"),
        ("Produção de vídeo em motion", "Conteúdo & Motion"),
    ]
    assert conn.execute(
        "SELECT descricao, matriz, versao_matriz FROM produto WHERE nome = 'Automação de processos (n8n)'"
    ).fetchone() == (
        "Orquestra fluxos operacionais, atendimento e rotinas repetitivas em n8n sem trabalho manual",
        {
            "criterios": [
                "Operação possui processos digitais ou formulários de captação online",
                "Operação evidencia volume de atendimentos, pedidos ou integrações entre canais",
            ]
        },
        "v1",
    )


def test_seed_produtos_rodado_duas_vezes_nao_duplica(conn):
    from raio_x.db.seed import seed_produtos

    migrar(conn)
    assert seed_produtos(conn, DATA / "portfolio_padrao.csv") == 4
    assert seed_produtos(conn, DATA / "portfolio_padrao.csv") == 4
    assert conn.execute("SELECT count(*) FROM produto").fetchone()[0] == 4


@pytest.mark.parametrize(
    "colunas,valores",
    [
        ("card_kit,descricao_card", "Categoria anterior,Descrição anterior"),
        (
            "categoria,descricao,card_kit,descricao_card",
            "Categoria atual,Descrição atual,Ignorar,Ignorar",
        ),
    ],
)
def test_seed_produtos_aceita_colunas_anteriores_mas_prioriza_as_atuais(
    conn, tmp_path, colunas, valores
):
    from raio_x.db.seed import seed_produtos

    migrar(conn)
    arquivo = tmp_path / "portfolio.csv"
    arquivo.write_text(
        f"produto,{colunas},criterio_3,criterio_7,versao_matriz\n"
        f"Oferta,{valores},Captação digital,Atendimento recorrente,v1\n",
        encoding="utf-8",
    )
    assert seed_produtos(conn, arquivo) == 1
    esperado = (
        ("Categoria atual", "Descrição atual")
        if "categoria" in colunas
        else ("Categoria anterior", "Descrição anterior")
    )
    assert (
        conn.execute(
            "SELECT card_kit, descricao FROM produto WHERE nome = 'Oferta'"
        ).fetchone()
        == esperado
    )


def test_seed_hil_transforma_falhas_relatadas_em_sinalizacao_por_parceiro(conn):
    from raio_x.db.seed import seed_hil

    migrar(conn)
    seed_hil(
        conn,
        aprovacoes=DATA / "aprovacoes_hitl.csv",
        evidencias=DATA / "evidencias_hitl.csv",
    )
    linha = conn.execute(
        "SELECT d.decisao, d.escopo, d.guardrail, d.evidencia_texto, d.fonte, d.decidido_em::date::text "
        "FROM decisao_hil d JOIN parceiro p ON p.id = d.parceiro_id "
        "WHERE p.dominio_normalizado = 'lojatres.example'"
    ).fetchone()
    assert linha == (
        "sinalizar",
        "parceiro_guardrail",
        "G10",
        "Certificado inválido",
        "revisão manual do time",
        "2026-12-05",
    )


def test_seed_hil_aprovacao_vale_pelo_prazo_e_aparece_na_view_vigente(conn, tmp_path):
    import datetime as dt
    from raio_x.db.seed import seed_hil, seed_revisores

    migrar(conn)
    seed_revisores(conn, DATA / "revisores.csv")
    hoje = dt.date.today()
    aprov = tmp_path / "aprovacoes.csv"
    aprov.write_text(
        "dominio,guardrail,analista,data,validade_dias,evidencia\n"
        f"Example.com.br,G11,Revisor Exemplo A,{hoje:%d/%m/%Y},30,Site abriu na revisão\n"
        "velha.example,G11,Revisor Exemplo B,01/01/2020,30,Vencida\n",
        encoding="utf-8",
    )
    seed_hil(conn, aprovacoes=aprov, evidencias=None)
    seed_hil(conn, aprovacoes=aprov, evidencias=None)
    assert conn.execute("SELECT count(*) FROM decisao_hil").fetchone()[0] == 2
    assert conn.execute(
        "SELECT dominio_normalizado, guardrail, revisor, valida_ate::date FROM aprovacao_hil_vigente"
    ).fetchall() == [
        ("example.com.br", "G11", "Revisor Exemplo A", hoje + dt.timedelta(days=30))
    ]


def test_seed_hil_recusa_analista_fora_da_lista_de_revisores(conn, tmp_path):
    import pytest
    from raio_x.db.seed import seed_hil

    migrar(conn)
    aprov = tmp_path / "aprovacoes.csv"
    aprov.write_text(
        "dominio,guardrail,analista,data,validade_dias,evidencia\n"
        "example.com.br,G11,Fulano,05/12/2026,30,ok\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Fulano"):
        seed_hil(conn, aprovacoes=aprov, evidencias=None)
