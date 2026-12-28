"""O app que o `raio-x web` monta confere os contatos gravados no banco (#468). Só dados sintéticos."""

import json
from argparse import Namespace
from contextlib import contextmanager

import pytest
from base_sintetica import OUTRO_WS, POLITICA_RESTRITA, Base, company
from base_sintetica import unidade as alvo_unidade
from fastapi.testclient import TestClient
from test_listas_lead_bloqueado import (
    LISTA,
    bloquear,
    criar_lista,
    entregar,
    incluir,
    leva_o_telefone,
    pesquisa,
    recusado,
)

from raio_x import cli
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.evidencias import ServicoEvidencias
from raio_x.exportar import Exportacoes, Unidade
from raio_x.exportar.modelo import MotivoDeExclusao
from raio_x.frescor import PoliticaFrescor
from raio_x.listas.servico import ListasGravadas
from raio_x.migracao_beta import migrar
from raio_x.pistas.politica import fonte_restrita_por_politica

pytestmark = pytest.mark.integracao

# Fictícios: o prefixo 555 não é distribuído e o domínio é reservado.
TELEFONE, CORRIGIDO = "(11) 5555-0468", "(11) 5555-0469"
# Os e-mails ficam em outro domínio: o bloqueio por domínio só pega pela leitura de domínios.
EMAIL, EMAIL_CORRIGIDO = "antigo.sintetico@example.org", "novo.sintetico@example.org"
DOMINIO = "example.com"


@contextmanager
def app_instalado(tmp_path, com_catalogo=False):
    """Sem contatos de mentira: o mesmo app do `raio-x web`."""
    catalogo = str(tmp_path / "catalogo") if com_catalogo else None
    a = Namespace(saida=tmp_path / "saida", host="127.0.0.1", catalogo=catalogo)
    with TestClient(cli._app_da_web(a, None)) as cliente:
        yield cliente


def evidencias(base):
    return ServicoEvidencias(
        base._arm.evidencias,
        base._arm.observacoes,
        fonte_restrita=lambda politica: politica == POLITICA_RESTRITA,
        novo_id=base.id,
    )


def contato(base, alvo, campo, valor, corrigido=None):
    servico = evidencias(base)
    claim = servico.registrar_claim(
        base.ws,
        alvo=alvo,
        campo=campo,
        valor=valor,
        dimensao="comercial",
        natureza="hipotese",
    ).entidade
    if corrigido is not None:
        servico.registrar_revisao(
            base.ws,
            claim.claim_id,
            revisor="Pessoa Sintética",
            motivo="correção sintética",
            valor_corrigido=corrigido,
        )


def empresa_com_contatos(base):
    """Uma empresa com contatos e domínio, uma unidade dela e uma empresa sem nada."""
    dona = base.empresa("Dona Exemplo")
    unidade = base.unidade(dona)
    livre = base.empresa("Livre Exemplo")
    base.ler(company(dona), dominio=DOMINIO, nome_fantasia="Dona Exemplo")
    for alvo in (company(dona), alvo_unidade(unidade)):
        contato(base, alvo, "telefone", TELEFONE, CORRIGIDO)
        contato(base, alvo, "email", EMAIL, EMAIL_CORRIGIDO)
    return company(dona), alvo_unidade(unidade), company(livre)


def exportacao(base):
    listas = ListasGravadas(
        base._arm.listas, vigente=lambda *_: None, contatos=lambda *_: None
    )
    return Exportacoes(
        base._arm.exportacoes,
        empresas=base._arm.empresas,
        evidencias=evidencias(base),
        frescor=PoliticaFrescor.ler(),
        fonte_restrita=fonte_restrita_por_politica,
        vigente=lambda *_: None,
        analise=lambda *_: None,
        bloqueios=lambda ws: [g.bloqueio for g in listas.historico_de_bloqueios(ws)],
    )


@pytest.mark.parametrize("com_catalogo", [False, True])
@pytest.mark.parametrize(
    ("tipo", "valor"),
    [
        ("telefone", TELEFONE),
        ("telefone", CORRIGIDO),
        ("email", EMAIL),
        ("email", EMAIL_CORRIGIDO),
        ("dominio", DOMINIO),
    ],
)
def test_issue_468_app_instalado_bloqueia_pelos_contatos_do_banco(
    tmp_path, base, com_catalogo, tipo, valor
):
    empresa, unidade, livre = empresa_com_contatos(base)
    with app_instalado(tmp_path, com_catalogo) as c:
        assert criar_lista(c).status_code == 200
        incluir(c, empresa, unidade, livre)
        assert not any(x["bloqueado"] for x in pesquisa(c).values())
        bloquear(c, tipo, valor)

        marcados = {id_: x["bloqueado"] for id_, x in pesquisa(c).items()}
        assert marcados == {empresa.id: True, unidade.id: True, livre.id: False}
        resposta = entregar(c, livre, empresa, unidade)

    assert resposta.status_code == 409
    assert resposta.json()["detail"]["leads"] == [recusado(empresa), recusado(unidade)]
    assert not any(leva_o_telefone(resposta.text, t) for t in (TELEFONE, CORRIGIDO))
    assert "sintetico@" not in resposta.text


def test_issue_468_contato_valido_sem_bloqueio_e_lead_sem_contato_sao_entregues(
    tmp_path, base
):
    empresa, unidade, livre = empresa_com_contatos(base)
    with app_instalado(tmp_path) as c:
        criar_lista(c)
        incluir(c, empresa, unidade, livre)
        bloquear(c, "telefone", "(11) 5555-0999")

        assert not any(x["bloqueado"] for x in pesquisa(c).values())
        assert entregar(c, empresa, unidade, livre).status_code == 200


@pytest.mark.parametrize("com_catalogo", [False, True])
def test_issue_468_app_instalado_trata_contato_ilegivel(tmp_path, base, com_catalogo):
    dona = base.empresa("Dona Exemplo")
    contato(base, company(dona), "telefone", "555-marcador")
    with app_instalado(tmp_path, com_catalogo) as c:
        criar_lista(c)
        incluir(c, company(dona))

        assert pesquisa(c)[dona]["motivo_do_bloqueio"] == "contato_nao_conferido"
        resposta = entregar(c, company(dona))

    assert resposta.status_code == 409
    assert resposta.json()["detail"]["leads"] == [
        recusado(company(dona), "contato_nao_conferido")
    ]
    assert "marcador" not in resposta.text


@pytest.mark.parametrize(
    ("tipo", "valor"),
    [
        ("telefone", TELEFONE),
        ("telefone", CORRIGIDO),
        ("email", EMAIL),
        ("email", EMAIL_CORRIGIDO),
        ("dominio", DOMINIO),
        ("company", None),
        ("telefone", "(11) 5555-0999"),
    ],
)
def test_issue_468_lista_e_previa_da_entrega_concordam(tmp_path, base, tipo, valor):
    alvos = empresa_com_contatos(base)
    with app_instalado(tmp_path) as c:
        criar_lista(c)
        incluir(c, *alvos)
        bloquear(c, tipo, valor or alvos[0].id)
        lista = {id_: x["bloqueado"] for id_, x in pesquisa(c).items()}

    previa = exportacao(base).previa(base.ws, [Unidade(a, "oferta-1") for a in alvos])

    assert lista == {
        m.unidade.alvo.id: m.motivo is MotivoDeExclusao.BLOQUEADO
        for m in previa.membros
    }


def test_issue_468_contato_de_outro_workspace_nao_influencia(tmp_path, base):
    dona = base.empresa("Dona Exemplo", id_="empresa-repetida")
    with Base(tmp_path / "saida", ws=OUTRO_WS) as outra:
        outra.empresa("Outra Exemplo", id_="empresa-repetida")
        contato(outra, company(dona), "telefone", TELEFONE)
    with app_instalado(tmp_path) as c:
        criar_lista(c)
        incluir(c, company(dona))
        bloquear(c, "telefone", TELEFONE)

        assert pesquisa(c)[dona]["bloqueado"] is False


def test_issue_468_leitura_dos_contatos_nao_cresce_com_os_leads(
    tmp_path, base, monkeypatch
):
    alvos = []
    for n in range(50):
        dona = base.empresa(f"Exemplo {n:03d}")
        par = company(dona), alvo_unidade(base.unidade(dona))
        for alvo in par:
            contato(base, alvo, "telefone", TELEFONE)
        alvos += par
    consultas: list[str] = []
    abrir = ArmazenamentoSqlite.abrir

    @contextmanager
    def contando(pasta):
        with abrir(pasta) as armazenamento:
            armazenamento.tx.set_trace_callback(consultas.append)
            yield armazenamento

    with app_instalado(tmp_path) as c:
        criar_lista(c)

        def medir(quantos):
            with monkeypatch.context() as m:
                m.setattr(ArmazenamentoSqlite, "abrir", contando)
                consultas.clear()
                resposta = c.get(LISTA + "/pesquisa", params={"limite": 100})
            assert len(resposta.json()["itens"]) == quantos
            return len(consultas)

        incluir(c, *alvos[:2])
        com_dois = medir(2)
        incluir(c, *alvos[2:])
        assert medir(100) == com_dois > 0


def test_issue_468_oferta_e_escopo_normais_continuam_aceitos(tmp_path, base):
    dona = base.empresa("Dona Exemplo")
    with app_instalado(tmp_path) as c:
        assert criar_lista(c, oferta_id="oferta-ção 1").status_code == 200
        pedido = {
            "motivo": "selecao",
            "leads": [
                {"alvo_tipo": "company", "alvo_id": dona, "escopo": "região São João"}
            ],
        }
        assert c.post(LISTA + "/leads", json=pedido).status_code == 200


def bloqueados_por_dominio(c, valor, *alvos):
    """Antes livres; depois do bloqueio, o que a lista marca e o que a entrega recusa."""
    criar_lista(c)
    incluir(c, *alvos)
    assert not any(x["bloqueado"] for x in pesquisa(c).values())
    bloquear(c, "dominio", valor)
    marcados = {id_ for id_, x in pesquisa(c).items() if x["bloqueado"]}
    resposta = entregar(c, *alvos)
    recusados = resposta.json()["detail"]["leads"] if marcados else []
    assert resposta.status_code == (409 if marcados else 200)
    assert [x["alvo_id"] for x in recusados] == [
        a.id for a in alvos if a.id in marcados
    ]
    return marcados


@pytest.mark.parametrize("quem", ["empresa", "unidade"])
def test_issue_467_dominio_da_empresa_sem_contato_bloqueia(tmp_path, base, quem):
    dona = base.empresa("Dona Exemplo")
    alvo = company(dona) if quem == "empresa" else alvo_unidade(base.unidade(dona))
    base.ler(company(dona), dominio=DOMINIO, nome_fantasia="Dona Exemplo")
    with app_instalado(tmp_path) as c:
        assert bloqueados_por_dominio(c, DOMINIO, alvo) == {alvo.id}


def test_issue_467_dominio_vindo_da_migracao_bloqueia(tmp_path):
    saida = tmp_path / "saida"
    (saida / "md").mkdir(parents=True)
    (saida / "md" / "001.md").write_text("# Exemplo\n", encoding="utf-8")
    url = f"https://www.{DOMINIO}/"
    registro = {
        "id": "1",
        "url_bruta": url,
        "url_limpa": url,
        "status_coleta": "ok",
        "evidencia": {"fonte": url, "arquivo": "md/001.md"},
        "coletado_em": "2026-12-01T10:05:00+00:00",
    }
    (saida / "resultado.json").write_text(json.dumps([registro]), encoding="utf-8")
    migrar(saida, backup=tmp_path / "antes.tar.gz")
    with app_instalado(tmp_path) as c:
        (item,) = c.get("/api/empresas").json()["itens"]
        alvo = company(item["company_id"])
        assert bloqueados_por_dominio(c, DOMINIO, alvo) == {alvo.id}


def lido_do_site(base, alvo, dominio):
    """O caminho da fila: leitura sem alvo; o vínculo é o Claim e a prova dele."""
    pagina = f"https://{dominio}/perfil-sintetico"
    snapshot = base.ler(None, "site", dominio=dominio, pagina=pagina)
    servico = evidencias(base)
    claim = servico.registrar_claim(
        base.ws,
        alvo=alvo,
        campo="canal_de_atendimento",
        valor="Conteudo sintetico",  # A prova só sustenta o que está no trecho.
        dimensao="comercial",
        natureza="fato",
    ).entidade
    prova = servico.registrar_evidencia(
        base.ws,
        snapshot_id=snapshot.snapshot_id,
        trecho="Conteudo sintetico",
        url_origem=pagina,
        tipo="observado",
    ).entidade
    servico.vincular(base.ws, claim.claim_id, prova.evidence_id)


@pytest.mark.parametrize(
    ("dominio", "bloqueia"), [(DOMINIO, True), ("instagram.com", False)]
)
def test_issue_467_lista_ignora_o_site_lido_que_e_de_plataforma(
    tmp_path, base, dominio, bloqueia
):
    alvo = company(base.empresa("Dona Exemplo"))
    lido_do_site(base, alvo, dominio)
    with app_instalado(tmp_path) as c:
        marcados = bloqueados_por_dominio(c, dominio, alvo)

    assert marcados == ({alvo.id} if bloqueia else set())


def test_issue_467_contato_ilegivel_nao_esconde_outro_bloqueio(tmp_path, base):
    dona = base.empresa("Dona Exemplo")
    contato(base, company(dona), "telefone", "555-marcador")
    contato(base, company(dona), "email", EMAIL)
    with app_instalado(tmp_path) as c:
        criar_lista(c)
        incluir(c, company(dona))
        bloquear(c, "email", EMAIL)

        assert pesquisa(c)[dona]["motivo_do_bloqueio"] == "bloqueio_ativo"


def test_issue_467_de_varias_correcoes_vale_a_ultima(tmp_path, base):
    primeira, ultima = "(11) 5555-0471", "(11) 5555-0472"
    dona = base.empresa("Dona Exemplo")
    contato(base, company(dona), "telefone", TELEFONE, primeira)
    (claim,) = base._arm.tx.execute("SELECT claim_id FROM claim").fetchall()
    evidencias(base).registrar_revisao(
        base.ws,
        claim[0],
        revisor="Pessoa Sintética",
        motivo="segunda correção sintética",
        valor_corrigido=ultima,
    )
    with app_instalado(tmp_path) as c:
        criar_lista(c)
        incluir(c, company(dona))
        bloquear(c, "telefone", primeira)
        assert pesquisa(c)[dona]["bloqueado"] is False
        bloquear(c, "telefone", ultima)

        assert pesquisa(c)[dona]["bloqueado"] is True


def test_issue_467_leitura_parte_dos_leads_e_nao_do_workspace(base):
    """Pelo plano da consulta: Claims procurados pelo alvo, sem medir tempo."""
    dona = base.empresa("Dona Exemplo")
    consultas: list[str] = []
    base._arm.tx.set_trace_callback(consultas.append)
    base._arm.listas.ler_contatos_dos_alvos(base.ws, [("company", dona)])
    base._arm.tx.set_trace_callback(None)

    plano = [
        linha[3]
        for sql in consultas
        for linha in base._arm.tx.execute("EXPLAIN QUERY PLAN " + sql)
    ]

    # `c`: contatos (original e corrigido). `k`: Claims que ligam ao site lido.
    buscas = [x for x in plano if x.startswith(("SEARCH c ", "SEARCH k "))]
    assert {x.split()[1] for x in buscas} == {"c", "k"} and len(buscas) == 3
    assert all("alvo_id=?" in x for x in buscas), buscas
    assert not any(x.startswith(("SCAN c", "SCAN k")) for x in plano)
