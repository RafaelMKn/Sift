"""`GET /api/confirmacoes-de-site`: o que a tela pode oferecer antes de confirmar (#502).

Todos os dados são inventados para o teste.
"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import quote

import pytest
import test_qualificacao_servico
from duravel_sintetico import WS, Relogio
from fastapi.testclient import TestClient
from test_analise_duravel import OFERTAS, correr
from test_confirmacao_de_site import (
    MOTIVO,
    NOME,
    SEM_CNPJ,
    _corrigir_o_cnpj_do_site,
    cenario,
    confirmacoes,
    outra_evidencia,
    reler,
)
from test_investigacao_servico import A, Servidor
from test_qualificacao_execucao import analise_de
from test_qualificacao_servico import CNPJ, OUTRO_CNPJ, TRECHO, pagina

from raio_x import cli, migracao_beta
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.empresas import ServicoEmpresas
from raio_x.evidencias import ServicoEvidencias
from raio_x.execucao import confirmacao_de_site
from raio_x.execucao.qualificacao import ServicoQualificacao
from raio_x.listas import MotivoDoBloqueio, TipoDeBloqueio
from raio_x.listas.servico import ListasGravadas
from raio_x.mascara_cpf import CPF_MASCARA
from raio_x.web import empresas_dossie
from raio_x.web.app import criar_app
from raio_x.web.confirmacoes import CONFIRMACOES
from raio_x.web.empresas_contatos import TEXTO_BLOQUEADO

pytestmark = pytest.mark.integracao

ENDERECO = "Rua das Palmeiras Sintéticas, 123, Centro"
COMUM = "Equipe dedicada ao suporte de pedidos sintéticos"

PAGINAS = {
    "com_o_cnpj": pagina(),
    "divergente": pagina(taxID=OUTRO_CNPJ),
    "corrigida": pagina(),
    "varias_unidades": SEM_CNPJ + f"<p>CNPJ {CNPJ}</p><p>CNPJ {OUTRO_CNPJ}</p>",
}


@pytest.fixture
def ambiente(monkeypatch):
    """O mesmo Workspace e o mesmo Portfólio para o cenário e para o app.

    O app lê o relógio real e a leitura de um site tem prazo: por isso o cenário
    parte de ontem, e nunca de uma data escrita no código (#580).
    """
    relogio_em(monkeypatch, 1)
    monkeypatch.setattr(migracao_beta, "WORKSPACE_BETA", WS)
    ofertas = [
        {
            "id": o.oferta_id,
            "nome": o.nome,
            "categoria": o.categoria,
            "descricao": o.descricao,
            "criterio_3": o.criterio_3,
            "criterio_7": o.criterio_7,
            "versao_matriz": o.versao_matriz,
        }
        for o in OFERTAS
    ]
    monkeypatch.setattr(
        cli,
        "Portfolio",
        lambda _saida: SimpleNamespace(listar=lambda *_: ofertas),
    )
    return monkeypatch


def relogio_em(monkeypatch, dias_atras):
    inicio = datetime.now(UTC) - timedelta(days=dias_atras)
    monkeypatch.setattr(
        test_qualificacao_servico,
        "relogio",
        lambda: Relogio(inicio=inicio, passo=timedelta()),
    )


def forcar_leitura(monkeypatch, *, cnpj=..., situacoes=None, mais_snapshots=()):
    """Muda o que as duas rotas leem, no único ponto por onde ambas passam."""
    original = confirmacao_de_site.ler_site

    def ler_site(arm, ws, alvo, lido, snapshot_ids, resultados, **opcoes):
        if situacoes is not None:
            resultados = [{"conteudo": {"situacao_do_site": s}} for s in situacoes]
        return original(
            arm,
            ws,
            alvo,
            lido if cnpj is ... else cnpj,
            [*snapshot_ids, *mais_snapshots],
            resultados,
            **opcoes,
        )

    monkeypatch.setattr(confirmacao_de_site, "ler_site", ler_site)


def abrir(tmp_path):
    return ArmazenamentoSqlite.abrir(pasta_do_banco(tmp_path))


def app_de(tmp_path, *, fonte_restrita=None):
    return criar_app(
        tmp_path,
        empresas=cli.ligar_empresas(tmp_path, WS, fonte_restrita=fonte_restrita),
        confirmacoes=cli.ligar_confirmacoes(tmp_path, WS),
    )


def evidence_ids(c):
    """Os trechos do site gravados, do primeiro ao último."""
    return [
        eid
        for (eid,) in c.arm.tx.execute(
            "SELECT evidence_id FROM claim_evidence WHERE workspace_id=?"
            " AND url_origem LIKE 'https://example.com%' ORDER BY rowid",
            (WS,),
        )
    ]


def vincular(c, eid):
    [claim_id, *_] = [
        linha["claim_id"]
        for linha in c.arm.evidencias.listar_claims_do_alvo(WS, c.alvo.tipo, c.alvo.id)
    ]
    c.evidencias.vincular(WS, claim_id, eid)


def trecho_do_site(c, texto, url=None):
    """Mais um trecho de uma página que a unidade leu, ligado a uma afirmação dela."""
    [snapshot_id, origem] = c.arm.tx.execute(
        "SELECT snapshot_id, url_origem FROM claim_evidence WHERE workspace_id=?"
        " AND url_origem LIKE 'https://example.com%' ORDER BY rowid LIMIT 1",
        (WS,),
    ).fetchone()
    eid = c.evidencias.registrar_evidencia(
        WS,
        snapshot_id=snapshot_id,
        trecho=texto,
        url_origem=url or origem,
        tipo="observado",
    ).entidade.evidence_id
    vincular(c, eid)
    return eid


def consultar(cliente, alvo_id):
    resposta = cliente.get(CONFIRMACOES, params={"alvo_id": alvo_id})
    assert resposta.status_code == 200, resposta.text
    return resposta.json()


def confirmar(cliente, alvo_id, eid, motivo=MOTIVO):
    return cliente.post(
        CONFIRMACOES,
        json={"alvo_id": alvo_id, "evidence_id": eid, "nome": NOME, "motivo": motivo},
    )


def desfazer(cliente, confirmacao_id):
    return cliente.post(
        f"{CONFIRMACOES}/{confirmacao_id}/desfazer",
        json={"nome": "a", "motivo": "b"},
    )


def banco(tmp_path):
    with abrir(tmp_path) as arm:
        return list(arm.tx.iterdump())


# Situação gravada -> impedimento que o GET diz. Nos nomes com `+`, valem os dois e a
# precedência da issue escolhe um.
SITUACOES = {
    "sem_cnpj": None,
    "sem_icp": None,
    "com_o_cnpj": "site_com_cnpj",
    "divergente": "site_com_cnpj",
    "varias_unidades": "site_com_cnpj",
    "corrigida": "cnpj_corrigido",
    # A correção e o CNPJ ainda no site: a precedência escolhe o site.
    "corrigida+ainda_com_o_cnpj": "site_com_cnpj",
    "nao_lido": "site_nao_lido",
    "sem_analise": "site_nao_lido",
    "vencida": "leitura_vencida",
    "confirmada": "confirmacao_ja_existe",
    "empresa_sem_cnpj": "empresa_sem_cnpj",
    "empresa_sem_cnpj+site_nao_lido": "empresa_sem_cnpj",
    "empresa_sem_cnpj+site_com_cnpj": "empresa_sem_cnpj",
    "site_nao_lido+vencida": "site_nao_lido",
    "com_o_cnpj+vencida": "site_com_cnpj",
    "corrigida+vencida": "cnpj_corrigido",
}


def preparar(tmp_path, monkeypatch, situacao):
    """Devolve o alvo e um trecho dele (ou um id qualquer, se não há nenhum)."""
    partes = situacao.split("+")
    atras = (800 if "vencida" in partes else 0) + (16 if "corrigida" in partes else 0)
    relogio_em(monkeypatch, atras)
    if "nao_lido" in partes:
        monkeypatch.setattr(
            test_qualificacao_servico, "Servidor", lambda **_: Servidor(**{A: None})
        )
    paginas = [PAGINAS[p] for p in partes if p in PAGINAS]
    with abrir(tmp_path) as arm:
        c = cenario(
            arm,
            pag=paginas[0] if paginas else SEM_CNPJ,
            icp_antes="sem_icp" not in partes,
        )
        if "sem_analise" not in partes:
            correr(analise_de(c))
        ids = evidence_ids(c)
        if "corrigida" in partes:
            _corrigir_o_cnpj_do_site(c)
            reler(c, pagina() if "ainda_com_o_cnpj" in partes else SEM_CNPJ)
            c.qualificar()
        alvo_id = c.alvo.id
    if "sem_analise" in partes:
        monkeypatch.setattr(ServicoQualificacao, "site_lido", lambda *_: None)
    if "empresa_sem_cnpj" in partes:
        forcar_leitura(
            monkeypatch,
            cnpj=None,
            situacoes=[] if "site_nao_lido" in partes else None,
        )
    if "site_com_cnpj" in partes:
        forcar_leitura(monkeypatch, cnpj=None, situacoes=["confirmada"])
    if partes[0] == "site_nao_lido":
        forcar_leitura(monkeypatch, situacoes=[])
    return alvo_id, ids[0] if ids else "sem-trecho"


@pytest.mark.parametrize("situacao", SITUACOES)
def test_get_e_post_concordam_em_cada_situacao(tmp_path, ambiente, situacao):
    alvo_id, eid = preparar(tmp_path, ambiente, situacao)
    with TestClient(app_de(tmp_path)) as cliente:
        if situacao == "confirmada":
            assert confirmar(cliente, alvo_id, eid).status_code == 200
        lido = consultar(cliente, alvo_id)
        assert lido["alvo_id"] == alvo_id
        assert lido["impedimento"] == SITUACOES[situacao]
        assert lido["pode_confirmar"] is (SITUACOES[situacao] is None)
        if lido["pode_confirmar"]:
            assert lido["trechos"] and lido["dominio"] == "example.com"
            assert lido["confirmacao"] is None
            for trecho in lido["trechos"]:
                feito = confirmar(cliente, alvo_id, trecho["evidence_id"])
                assert feito.status_code == 200, feito.text
                assert desfazer(cliente, feito.json()["id"]).status_code == 200
        else:
            assert lido["trechos"] == [] and lido["trechos_total"] == 0
            # Outro motivo: repetir o mesmo pedido devolveria a confirmação que existe.
            recusado = confirmar(cliente, alvo_id, eid, motivo="outro")
            assert recusado.status_code == 409, recusado.text
            assert recusado.json()["detail"]["codigo"] == (
                "confirmacao_ja_existe"
                if situacao == "confirmada"
                else "confirmacao_nao_permitida"
            )


def test_confirmar_mostra_a_vigente_e_desfazer_volta_a_oferecer(tmp_path, ambiente):
    alvo_id, _ = preparar(tmp_path, ambiente, "sem_cnpj")
    with TestClient(app_de(tmp_path)) as cliente:
        antes = consultar(cliente, alvo_id)
        primeiro = antes["trechos"][0]
        assert set(primeiro) == {"evidence_id", "trecho", "url", "lido_em"}
        assert primeiro["url"].startswith("https://example.com")
        assert antes["trechos_total"] == len(antes["trechos"])

        feita = confirmar(cliente, alvo_id, primeiro["evidence_id"]).json()
        depois = consultar(cliente, alvo_id)
        atual = depois["confirmacao"]
        vence_em = datetime.fromisoformat(atual.pop("vence_em"))
        assert vence_em > datetime.now(UTC)
        assert atual.pop("trecho") == primeiro["trecho"]
        assert atual == feita

        assert desfazer(cliente, feita["id"]).status_code == 200
        assert consultar(cliente, alvo_id) == antes


@pytest.mark.parametrize(
    "pag,dominio,impedimento",
    [(pagina(), A, "site_com_cnpj"), (SEM_CNPJ, "example.org", None)],
    ids=["com_cnpj", "outro_dominio"],
)
def test_confirmacao_encerrada_por_leitura_nova_nao_aparece(
    tmp_path, ambiente, pag, dominio, impedimento
):
    relogio_em(ambiente, 16)
    with abrir(tmp_path) as arm:
        c = cenario(arm)
        correr(analise_de(c))
        eid, alvo_id = evidence_ids(c)[0], c.alvo.id
    with TestClient(app_de(tmp_path)) as cliente:
        assert confirmar(cliente, alvo_id, eid).status_code == 200
        assert consultar(cliente, alvo_id)["confirmacao"] is not None
    with abrir(tmp_path) as arm:
        c.arm = arm
        _reconectar(c, arm)
        reler(c, pag, dominio=dominio)
    with TestClient(app_de(tmp_path)) as cliente:
        lido = consultar(cliente, alvo_id)
    assert lido["confirmacao"] is None
    assert lido["dominio"] == dominio
    assert lido["impedimento"] == impedimento
    assert eid not in [t["evidence_id"] for t in lido["trechos"]]


def _reconectar(c, arm):
    """O cenário guarda serviços presos à conexão que já fechou."""
    c.evidencias = ServicoEvidencias(
        arm.evidencias,
        arm.observacoes,
        fonte_restrita=lambda _: False,
        agora=c.agora,
    )


@pytest.mark.parametrize("oculto", [False, True], ids=["comum", "com_endereco"])
def test_endereco_protegido_nao_sai_em_trecho_nem_url(tmp_path, ambiente, oculto):
    """A regra do dossiê vale quando o nome da empresa traz CPF mascarado (#313)."""
    with abrir(tmp_path) as arm:
        c = cenario(arm, pag=SEM_CNPJ + f"<p>{ENDERECO}</p><p>{COMUM}</p>")
        correr(analise_de(c))
        barrado = trecho_do_site(c, ENDERECO)
        comum = trecho_do_site(c, COMUM)
        if oculto:
            with arm.execucao.transacao():
                arm.tx.execute(
                    "UPDATE company SET nome = ?", (f"Oficina {CPF_MASCARA}",)
                )
        alvo_id = c.alvo.id
    with TestClient(app_de(tmp_path)) as cliente:
        lido = consultar(cliente, alvo_id)
        por_id = {t["evidence_id"]: t for t in lido["trechos"]}
        assert por_id[comum]["trecho"] == COMUM
        assert (barrado in por_id) is not oculto
        assert (
            ENDERECO in cliente.get(CONFIRMACOES, params={"alvo_id": alvo_id}).text
        ) is not oculto
        assert lido["trechos_total"] == len(lido["trechos"])

        # A confirmação feita com o trecho barrado aparece, sem o trecho.
        assert confirmar(cliente, alvo_id, barrado).status_code == 200
        atual = consultar(cliente, alvo_id)["confirmacao"]
        assert atual["evidence_id"] == barrado
        assert atual["trecho"] == (None if oculto else ENDERECO)


def test_sem_trecho_pela_regra_de_privacidade(tmp_path, ambiente):
    """A única diferença permitida: o POST aceitaria um trecho que o GET não mostra."""
    alvo_id, eid = preparar(tmp_path, ambiente, "sem_cnpj")
    app = app_de(tmp_path, fonte_restrita=lambda _: True)
    with TestClient(app) as cliente:
        lido = consultar(cliente, alvo_id)
        assert lido["impedimento"] == "sem_trecho"
        assert lido["pode_confirmar"] is False
        assert (lido["trechos"], lido["trechos_total"]) == ([], 0)
        assert confirmar(cliente, alvo_id, eid).status_code == 200
        depois = consultar(cliente, alvo_id)
        assert depois["impedimento"] == "confirmacao_ja_existe"
        assert depois["confirmacao"]["trecho"] is None


def test_trecho_fora_do_dossie_nao_e_oferecido(tmp_path, ambiente):
    """A Evidence do Fit não entra nas afirmações do dossiê: sem a regra dele, não sai."""
    alvo_id, _ = preparar(tmp_path, ambiente, "sem_cnpj")
    with abrir(tmp_path) as arm:
        [fora] = arm.tx.execute(
            "SELECT evidence_id FROM claim_evidence WHERE workspace_id=?"
            " AND instr(trecho, ?) > 0",
            (WS, TRECHO),
        ).fetchone()
    with TestClient(app_de(tmp_path)) as cliente:
        oferecidos = [t["evidence_id"] for t in consultar(cliente, alvo_id)["trechos"]]
        assert oferecidos and fora not in oferecidos
        assert confirmar(cliente, alvo_id, fora).status_code == 200
        assert consultar(cliente, alvo_id)["confirmacao"]["trecho"] is None


def test_unidade_de_outro_workspace_responde_como_a_inexistente(tmp_path, ambiente):
    alvo_id, _ = preparar(tmp_path, ambiente, "sem_cnpj")
    outro = criar_app(
        tmp_path,
        empresas=cli.ligar_empresas(tmp_path, "outro-workspace"),
        confirmacoes=cli.ligar_confirmacoes(tmp_path, "outro-workspace"),
    )
    with TestClient(outro) as cliente:
        alheia = cliente.get(CONFIRMACOES, params={"alvo_id": alvo_id})
        inexistente = cliente.get(CONFIRMACOES, params={"alvo_id": "nao-existe"})
    assert alheia.status_code == inexistente.status_code == 404
    assert alheia.json() == inexistente.json()
    assert alheia.json()["detail"]["codigo"] == "lead_inexistente"


def test_consultar_nao_grava_nada(tmp_path, ambiente):
    alvo_id, eid = preparar(tmp_path, ambiente, "sem_cnpj")
    with TestClient(app_de(tmp_path)) as cliente:
        antes = banco(tmp_path)
        consultar(cliente, alvo_id)
        assert banco(tmp_path) == antes
        assert confirmar(cliente, alvo_id, eid).status_code == 200
        antes = banco(tmp_path)
        consultar(cliente, alvo_id)
        cliente.get(CONFIRMACOES, params={"alvo_id": "nao-existe"})
        assert banco(tmp_path) == antes


@pytest.mark.parametrize("quantos", [20, 21])
def test_sai_no_maximo_vinte_os_mais_novos_com_o_total(tmp_path, ambiente, quantos):
    with abrir(tmp_path) as arm:
        c = cenario(arm)
        correr(analise_de(c))
        ja_havia = len(confirmacoes(c).ler(c.alvo.id).trechos)
        novos = []
        for n in range(quantos - ja_havia):
            c.agora.avancar(minutes=1)
            eid = outra_evidencia(c, dominio=A, trecho=f"{TRECHO} número {n:02d}")
            vincular(c, eid)
            novos.append(eid)
        snapshots = [c.evidencias.obter_evidencia(WS, eid).snapshot_id for eid in novos]
        alvo_id = c.alvo.id
    forcar_leitura(ambiente, mais_snapshots=snapshots)
    # A política sintética dos trechos extras é desconhecida: liberada só aqui.
    app = app_de(tmp_path, fonte_restrita=lambda _: False)
    with TestClient(app) as cliente:
        lido = consultar(cliente, alvo_id)
    saiu = [t["evidence_id"] for t in lido["trechos"]]
    assert lido["trechos_total"] == quantos
    assert len(saiu) == 20
    assert saiu[: len(novos)] == novos[::-1][:20]
    lidos_em = [datetime.fromisoformat(t["lido_em"]) for t in lido["trechos"]]
    assert lidos_em == sorted(lidos_em, reverse=True)


@pytest.mark.parametrize("alvo_id", [None, "", "a b", "x" * 201])
def test_alvo_invalido_e_422_sem_repetir_o_valor(tmp_path, ambiente, alvo_id):
    params = {} if alvo_id is None else {"alvo_id": alvo_id}
    with TestClient(app_de(tmp_path)) as cliente:
        resposta = cliente.get(CONFIRMACOES, params=params)
    assert resposta.status_code == 422, resposta.text
    assert resposta.json()["detail"]["codigo"] == "pedido_invalido"
    assert "a b" not in resposta.text and "xxxx" not in resposta.text


def test_sem_banco_ligado_e_503(tmp_path):
    with TestClient(criar_app(tmp_path)) as cliente:
        resposta = cliente.get(CONFIRMACOES, params={"alvo_id": "a"})
    assert resposta.status_code == 503, resposta.text
    assert resposta.json()["detail"]["codigo"] == "confirmacoes_indisponiveis"


def test_sem_o_dossie_ligado_nenhum_trecho_sai(tmp_path, ambiente):
    """Sem quem aplique a regra de privacidade, a rota falha fechada."""
    alvo_id, eid = preparar(tmp_path, ambiente, "sem_cnpj")
    app = criar_app(tmp_path, confirmacoes=cli.ligar_confirmacoes(tmp_path, WS))
    with TestClient(app) as cliente:
        lido = consultar(cliente, alvo_id)
        assert lido["impedimento"] == "sem_trecho"
        assert (lido["trechos"], lido["trechos_total"]) == ([], 0)
        assert confirmar(cliente, alvo_id, eid).status_code == 200
        atual = consultar(cliente, alvo_id)["confirmacao"]
        assert atual["trecho"] is None
        assert atual["confirmado_por"] == atual["motivo"] == "Texto oculto."


@pytest.mark.parametrize("situacao,vezes", [("sem_cnpj", 1), ("com_o_cnpj", 0)])
def test_o_dossie_e_montado_so_quando_ha_o_que_mostrar(
    tmp_path, ambiente, situacao, vezes
):
    alvo_id, _ = preparar(tmp_path, ambiente, situacao)
    chamadas = []
    montar = empresas_dossie.montar
    ambiente.setattr(
        empresas_dossie,
        "montar",
        lambda *a, **k: chamadas.append(1) or montar(*a, **k),
    )
    with TestClient(app_de(tmp_path)) as cliente:
        consultar(cliente, alvo_id)
    assert len(chamadas) == vezes


def bloquear(tmp_path, tipo, valor):
    with abrir(tmp_path) as arm:
        ListasGravadas(
            arm.listas, vigente=lambda *_: None, contatos=lambda *_: None
        ).bloquear(WS, tipo, valor, MotivoDoBloqueio.PEDIDO_DO_CONTATO, autor="pessoa")


@pytest.mark.parametrize("bloqueado", [False, True], ids=["livre", "bloqueado"])
@pytest.mark.parametrize(
    "tipo,contato",
    [
        (TipoDeBloqueio.TELEFONE, "(11) 5555-0101"),
        (TipoDeBloqueio.EMAIL, "vendas@example.org"),
    ],
    ids=["telefone", "email"],
)
def test_contato_bloqueado_nao_sai_na_leitura(
    tmp_path, ambiente, tipo, contato, bloqueado
):
    """O trecho, a URL, o nome e o motivo: com o bloqueio somem, sem ele aparecem."""
    com_contato = f"Peça o orçamento sintético em {contato}"
    with abrir(tmp_path) as arm:
        c = cenario(arm, pag=SEM_CNPJ + f"<p>{com_contato}</p><p>{COMUM}</p>")
        correr(analise_de(c))
        do_contato = trecho_do_site(c, com_contato)
        comum = trecho_do_site(c, COMUM)
        alvo_id = c.alvo.id
    if bloqueado:
        bloquear(tmp_path, tipo, contato)
    with TestClient(app_de(tmp_path)) as cliente:
        antes = cliente.get(CONFIRMACOES, params={"alvo_id": alvo_id})
        por_id = {t["evidence_id"]: t for t in antes.json()["trechos"]}
        assert por_id[comum]["trecho"] == COMUM
        assert (do_contato in por_id) is not bloqueado
        assert (contato in antes.text) is not bloqueado

        # A confirmação feita com o trecho do contato, que também o cita no motivo.
        motivo = f"Falei pelo {contato}"
        assert confirmar(cliente, alvo_id, do_contato, motivo).status_code == 200
        depois = cliente.get(CONFIRMACOES, params={"alvo_id": alvo_id})
    atual = depois.json()["confirmacao"]
    assert atual["trecho"] == (None if bloqueado else com_contato)
    assert atual["motivo"] == (TEXTO_BLOQUEADO if bloqueado else motivo)
    assert atual["confirmado_por"] == NOME
    assert (contato in depois.text) is not bloqueado


@pytest.mark.parametrize("bloqueado", [False, True], ids=["livre", "bloqueado"])
def test_issue_511_contato_so_no_link_da_prova_nao_sai(tmp_path, ambiente, bloqueado):
    """O trecho não traz o e-mail; o link, codificado, traz."""
    email = "vendas@example.org"
    link = f"https://example.com/?m={quote(email)}"
    botao = "Atendimento sintético pelo botão ao lado"
    with abrir(tmp_path) as arm:
        c = cenario(arm, pag=SEM_CNPJ + f"<p>{botao}</p><p>{COMUM}</p>")
        correr(analise_de(c))
        do_link = trecho_do_site(c, botao, url=link)
        comum = trecho_do_site(c, COMUM)
        alvo_id = c.alvo.id
    if bloqueado:
        bloquear(tmp_path, TipoDeBloqueio.EMAIL, email)
    with TestClient(app_de(tmp_path)) as cliente:
        resposta = cliente.get(CONFIRMACOES, params={"alvo_id": alvo_id})
    oferecidos = [t["evidence_id"] for t in resposta.json()["trechos"]]
    assert comum in oferecidos
    assert (do_link in oferecidos) is not bloqueado
    assert (link in resposta.text) is not bloqueado


def test_issue_511_relido_o_site_o_get_so_oferece_o_que_o_post_aceita(
    tmp_path, ambiente
):
    """Os trechos da leitura anterior seguem ligados à unidade, mas já não valem."""
    relogio_em(ambiente, 16)
    with abrir(tmp_path) as arm:
        c = cenario(arm)
        correr(analise_de(c))
        antigos = set(evidence_ids(c))
        reler(c, SEM_CNPJ)
        c.qualificar()
        alvo_id, todos = c.alvo.id, evidence_ids(c)
    with TestClient(app_de(tmp_path)) as cliente:
        oferecidos = {t["evidence_id"] for t in consultar(cliente, alvo_id)["trechos"]}
        aceitos = set()
        for eid in todos:
            feito = confirmar(cliente, alvo_id, eid)
            if feito.status_code == 200:
                aceitos.add(eid)
                assert desfazer(cliente, feito.json()["id"]).status_code == 200
    assert antigos and not antigos & aceitos
    assert oferecidos and oferecidos <= aceitos


# Sintéticos: o telefone que o texto cita nunca é o bloqueado.
_CITA = "Falei pelo (11) 5555-0199"
_VISITA = f"Visitei a {ENDERECO}"
# Inválido nos dígitos, como em empresas_web/base_sintetica: a máscara olha o formato.
_CPF = "123.456.789-01"
TEXTOS = {
    # nome do caso: (texto, o que se bloqueia, a página oculta o endereço, o que sai)
    "telefone_sem_bloqueio": (_CITA, None, False, _CITA),
    "unidade_do_alvo_bloqueada": (_CITA, "alvo", False, TEXTO_BLOQUEADO),
    "outra_unidade_bloqueada": (_CITA, "outra", False, TEXTO_BLOQUEADO),
    "endereco_liberado": (_VISITA, None, False, _VISITA),
    "endereco_protegido": (
        _VISITA,
        None,
        True,
        "Texto oculto: pode conter o endereço.",
    ),
    "cnpj_fica": ("CNPJ 11.222.333/0001-81", None, False, "CNPJ 11.222.333/0001-81"),
    "cpf_mascarado": (f"Titular {_CPF}", None, False, f"Titular {CPF_MASCARA}"),
}


@pytest.mark.parametrize("caso", TEXTOS)
def test_issue_511_nome_e_motivo_seguem_a_regra_do_dossie(tmp_path, ambiente, caso):
    texto, bloqueio, oculta, esperado = TEXTOS[caso]
    with abrir(tmp_path) as arm:
        c = cenario(arm)
        correr(analise_de(c))
        eid, alvo_id = evidence_ids(c)[0], c.alvo.id
        [company_id] = arm.tx.execute(
            "SELECT company_id FROM establishment WHERE establishment_id=?", (alvo_id,)
        ).fetchone()
        ServicoEmpresas(
            arm.empresas, agora=c.agora, novo_id=lambda: "unidade-2"
        ).registrar_estabelecimento(WS, company_id, establishment_id="unidade-2")
    with TestClient(app_de(tmp_path)) as cliente:
        feito = cliente.post(
            CONFIRMACOES,
            json={
                "alvo_id": alvo_id,
                "evidence_id": eid,
                "nome": texto,
                "motivo": texto,
            },
        )
        assert feito.status_code == 200, feito.text
        if bloqueio is not None:
            unidade = {"alvo": alvo_id, "outra": "unidade-2"}[bloqueio]
            bloquear(tmp_path, TipoDeBloqueio.ESTABLISHMENT, unidade)
        if oculta:
            with abrir(tmp_path) as arm, arm.execucao.transacao():
                arm.tx.execute(
                    "UPDATE company SET nome = ?", (f"Oficina {CPF_MASCARA}",)
                )
        atual = consultar(cliente, alvo_id)["confirmacao"]
    assert atual["confirmado_por"] == atual["motivo"] == esperado


_EMAIL = "vendas@example.org"


@pytest.mark.parametrize("par", ["comum", "com_contato", "sem_o_dossie"])
def test_issue_499_detalhe_e_desfazer_seguem_a_regra_do_dossie(tmp_path, ambiente, par):
    """O nome e o motivo no detalhe e na resposta do desfazer; na lista saem ocultos."""
    nome, motivo, quem_desfez = NOME, MOTIVO, "Outra pessoa sintética"
    if par == "com_contato":
        nome = f"Pessoa sintética {_EMAIL}"
        motivo = f"Falei por {_EMAIL}"
        quem_desfez = f"Quem desfez, {_EMAIL}"
    with abrir(tmp_path) as arm:
        c = cenario(arm)
        correr(analise_de(c))
        eid, alvo_id, run = evidence_ids(c)[0], c.alvo.id, c.run
    bloquear(tmp_path, TipoDeBloqueio.EMAIL, _EMAIL)
    ligado = (
        {} if par == "sem_o_dossie" else {"empresas": cli.ligar_empresas(tmp_path, WS)}
    )
    app = criar_app(
        tmp_path,
        execucao=cli.ligar_execucao_web(tmp_path),
        investigacao=cli.ligar_investigacao(tmp_path, WS),
        confirmacoes=cli.ligar_confirmacoes(tmp_path, WS),
        **ligado,
    )
    esperado = {
        "comum": (nome, motivo, quem_desfez),
        "com_contato": (TEXTO_BLOQUEADO,) * 3,
        "sem_o_dossie": ("Texto oculto.",) * 3,
    }[par]
    with TestClient(app) as cliente:
        feito = cliente.post(
            CONFIRMACOES,
            json={
                "alvo_id": alvo_id,
                "evidence_id": eid,
                "nome": nome,
                "motivo": motivo,
            },
        )
        assert feito.status_code == 200, feito.text
        detalhe = cliente.get("/api/tarefas/" + run)
        lista = cliente.get(
            f"/api/prospeccoes/{detalhe.json()['prospecting_run_id']}/investigacoes"
        )
        desfeita = cliente.post(
            f"{CONFIRMACOES}/{feito.json()['id']}/desfazer",
            json={"nome": quem_desfez, "motivo": "Engano sintético"},
        )
    lida = detalhe.json()["investigacao"]["qualificacao"]["confirmacao"]
    assert (lida["confirmado_por"], lida["motivo"]) == esperado[:2]
    # O contrato de sempre: a Company que escolhe a regra não sai.
    assert set(lida) == {"id", "confirmado_por", "motivo", "em", "trecho", "dominio"}
    # O item da lista é o detalhe, fora o nome e o motivo: a regra leria o banco por item.
    [item] = [i for i in lista.json()["itens"] if i["id"] == run]
    na_lista = item["investigacao"]["qualificacao"]["confirmacao"]
    assert na_lista == lida | {
        "confirmado_por": "Texto oculto.",
        "motivo": "Texto oculto.",
    }
    na_lista.update(lida)
    assert item == detalhe.json()
    assert desfeita.status_code == 200, desfeita.text
    volta = desfeita.json()
    assert (volta["confirmado_por"], volta["motivo"], volta["desfeita_por"]) == esperado
    if par != "comum":
        for resposta in (detalhe, lista, desfeita):
            assert _EMAIL not in resposta.text


def test_issue_499_a_lista_nao_consulta_o_dossie_por_item(tmp_path, ambiente):
    """Com o site confirmado, ligar o dossiê não acrescenta consulta à lista (#471)."""
    with abrir(tmp_path) as arm:
        c = cenario(arm)
        correr(analise_de(c))
        eid, alvo_id, run = evidence_ids(c)[0], c.alvo.id, c.run
    lido: list[str] = []
    original = ArmazenamentoSqlite.abrir

    def contando(pasta, **opcoes):
        armazenamento = original(pasta, **opcoes)
        lido.append("abertura")
        armazenamento.tx.set_trace_callback(lido.append)
        armazenamento.snap.set_trace_callback(lido.append)
        return armazenamento

    medidas = []
    for ligado in ({}, {"empresas": cli.ligar_empresas(tmp_path, WS)}):
        app = criar_app(
            tmp_path,
            execucao=cli.ligar_execucao_web(tmp_path),
            investigacao=cli.ligar_investigacao(tmp_path, WS),
            confirmacoes=cli.ligar_confirmacoes(tmp_path, WS),
            **ligado,
        )
        with TestClient(app) as cliente:
            if not medidas:
                corpo = {"alvo_id": alvo_id, "evidence_id": eid}
                feito = cliente.post(
                    CONFIRMACOES, json=corpo | {"nome": NOME, "motivo": MOTIVO}
                )
                assert feito.status_code == 200, feito.text
            prospeccao = cliente.get("/api/tarefas/" + run).json()["prospecting_run_id"]
            with ambiente.context() as contagem:
                contagem.setattr(ArmazenamentoSqlite, "abrir", contando)
                lido.clear()
                lista = cliente.get(f"/api/prospeccoes/{prospeccao}/investigacoes")
        assert lista.status_code == 200, lista.text
        medidas.append((len(lido), lista.json()))
    assert medidas[0] == medidas[1]
    [item] = [i for i in medidas[0][1]["itens"] if i["id"] == run]
    confirmacao = item["investigacao"]["qualificacao"]["confirmacao"]
    assert confirmacao["confirmado_por"] == confirmacao["motivo"] == "Texto oculto."
