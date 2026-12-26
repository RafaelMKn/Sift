"""Mudança de página na consulta de Claims (#394), sem rede ou dados reais."""

import hashlib
import json
from datetime import timedelta, timezone

import pytest
from evidencias_sinteticas import (
    ALVO,
    INICIO,
    OUTRO_ALVO,
    POLITICA_RESTRITA,
    TEL_1,
    URL,
    WS_A,
    WS_B,
    ObservacoesSinteticas,
)
from evidencias_sqlite_suporte import AGORA, abrir_backend, servico_sobre

from raio_x import cli
from raio_x.db.sqlite import pasta_do_banco
from raio_x.evidencias import EstadoClaim, TrechoNaoEncontrado
from raio_x.execucao.cadastro import FONTE as CADASTRO
from raio_x.execucao.cadastro import POLITICA as RFB
from raio_x.frescor import PoliticaFrescor
from raio_x.oportunidades.entrada import conferir_claims, sustentacao
from raio_x.rubricas import avaliar_cobertura
from raio_x.site.manifesto import FONTE_SITES

DIA = timedelta(days=1)
NOVA = INICIO + DIA
OUTRA = URL + "/outra"
POLITICA = PoliticaFrescor(
    "teste", {"telefone": 20, "razao_social": 20}, {"site": 10, "rfb": 3}, 2
)
NOME = "Exemplo Antigo"
NOVO = "Exemplo Atual"


@pytest.fixture(params=["memoria", "sqlite"])
def c(request, tmp_path):
    backend = abrir_backend(request.param, tmp_path)
    try:
        yield Cenario(backend)
    finally:
        backend.fechar()


class Cenario:
    def __init__(self, backend):
        self.obs = backend.observacoes
        self.banco = backend._abertos[0] if backend.pasta else None
        self.s, self.relogio = servico_sobre(backend.armazenamento, self.obs)
        self.relogio.avancar(DIA)

    def claim(self, valor=TEL_1, *, alvo=ALVO, ws=WS_A):
        return self.s.registrar_claim(
            ws,
            alvo=alvo,
            campo="telefone" if valor == TEL_1 else "razao_social",
            valor=valor,
            dimensao="comercial",
            natureza="fato",
        ).entidade

    def pagina(
        self,
        claim,
        sid,
        em,
        *,
        url=URL,
        fonte=FONTE_SITES,
        politica=FONTE_SITES,
        referencia=None,
        observar=True,
        alvo_obs=None,
        falhar=False,
    ):
        ws = claim.workspace_id
        texto = f"Cadastro: {claim.valor}"
        conteudo = f"<p>{texto}</p>".encode()
        oid = f"obs-{sid}" if observar else None
        origem = url if referencia is None else referencia
        if isinstance(self.obs, ObservacoesSinteticas):
            snapshot = self.obs.adicionar_snapshot(
                ws, sid, conteudo, politica=politica, capturado_em=em
            )
            oc = snapshot["occurrence_id"]
            self.obs.ocorrencias[ws, oc].update(
                fonte=fonte, referencia_de_origem=origem
            )
            if oid:
                self.obs.adicionar_observacao(
                    ws, oid, sid, claim.campo, claim.valor, alvo_obs
                )
                self.obs.observacoes[ws, oid]["occurrence_id"] = oc
        else:
            self._pagina_sqlite(
                claim, sid, em, origem, fonte, politica, conteudo, oid, alvo_obs
            )
        ev = self.s.registrar_evidencia(
            ws,
            snapshot_id=sid,
            url_origem=url,
            tipo="observado",
            observation_id=oid,
            trecho="Texto ausente" if falhar else texto,
        ).entidade
        self.s.vincular(ws, claim.claim_id, ev.evidence_id)
        return ev

    def _pagina_sqlite(
        self, claim, sid, em, origem, fonte, politica, conteudo, oid, alvo
    ):
        ws = claim.workspace_id
        assert self.obs.inserir_ocorrencia(
            ws, sid, "dominio", "example.com", fonte, origem, sid, politica, AGORA
        )
        assert self.obs.gravar_snapshot(
            ws,
            sid,
            sid,
            hashlib.sha256(conteudo).hexdigest(),
            conteudo,
            em.isoformat(),
            AGORA,
        )
        if not oid:
            return
        if alvo:
            self.banco.empresas.inserir_company(ws, alvo.id, "Exemplo", None, AGORA)
        assert self.obs.inserir_observacao(
            ws,
            oid,
            dict(
                snapshot_id=sid,
                occurrence_id=sid,
                recurso_tipo="dominio",
                recurso_valor="example.com",
                alvo_tipo=alvo.tipo if alvo else None,
                alvo_id=alvo.id if alvo else None,
                campo=claim.campo,
                valor=claim.valor,
                politica_fonte=politica,
                versao_extracao="1",
                lido_em=em.isoformat(),
            ),
            AGORA,
        )

    def conferir(
        self, claim, estado, *historico, atuais=None, vence=None, prazo=10 * DIA
    ):
        chave = claim.workspace_id, claim.claim_id
        fixo = self.s.situacao(*chave, prazo=prazo)
        atual = self.s.situacao_por_politica(*chave, politica=POLITICA)
        assert fixo.estado is atual.estado is estado
        assert atual.vence_em == vence
        assert atual.politica == POLITICA.hash
        vinculos = self.s.evidencias_do_claim(*chave)
        assert tuple(e.evidencia for e in vinculos) == historico
        esperadas = historico if atuais is None else atuais
        assert fixo.evidencias == atual.evidencias
        assert tuple(e.evidencia for e in atual.evidencias) == esperadas
        return atual


@pytest.mark.parametrize("inverter", [False, True])
def test_issue_394_razao_social_por_coleta_sem_regravar(c, inverter):
    antiga, nova = c.claim(NOME), c.claim(NOVO)
    ordem = [(antiga, "antiga", INICIO), (nova, "nova", NOVA)]
    if inverter:
        ordem.reverse()
    primeiro, sid, coleta = ordem[0]
    e1 = c.pagina(primeiro, sid, coleta)
    antes = c.conferir(primeiro, EstadoClaim.OBSERVADO, e1, vence=coleta + 10 * DIA)
    revisoes = c.s.historico(WS_A, primeiro.claim_id)
    e2 = c.pagina(*ordem[1])
    velha, recente = (e2, e1) if inverter else (e1, e2)
    assert (velha.coletada_em, recente.coletada_em) == (
        INICIO.isoformat(),
        NOVA.isoformat(),
    )
    if c.banco:
        conexoes = c.banco.tx, c.banco.snap
        mudancas = [db.total_changes for db in conexoes]
        for db in conexoes:
            db.execute("PRAGMA query_only=ON")
    for _ in range(2):
        historica = c.conferir(antiga, EstadoClaim.DESATUALIZADO, velha, atuais=())
        assert historica.prazo is None
        c.conferir(nova, EstadoClaim.OBSERVADO, recente, vence=NOVA + 10 * DIA)
        assert c.s.historico(WS_A, primeiro.claim_id) == revisoes
        assert c.s.evidencias_do_claim(WS_A, primeiro.claim_id) == antes.evidencias
    if c.banco:
        assert [db.total_changes for db in conexoes] == mudancas
        for db in conexoes:
            db.execute("PRAGMA query_only=OFF")


@pytest.mark.parametrize("por_politica", [False, True])
def test_issue_394_retorno_ao_valor_inicial_cita_so_a_terceira_coleta(c, por_politica):
    a, b = c.claim(NOME), c.claim(NOVO)
    chave = WS_A, a.claim_id

    def consultar():
        if por_politica:
            return c.s.situacao_por_politica(*chave, politica=POLITICA)
        return c.s.situacao(*chave, prazo=10 * DIA)

    primeira = c.pagina(a, "primeira", INICIO)
    antes = consultar()
    assert avaliar_cobertura("outro", [antes]).evidencias == (primeira.evidence_id,)
    c.pagina(b, "segunda", NOVA)
    assert consultar().estado is EstadoClaim.DESATUALIZADO
    c.relogio.avancar(DIA)
    terceira = c.pagina(a, "terceira", NOVA + DIA)
    retorno = consultar()
    assert retorno.estado is EstadoClaim.OBSERVADO
    assert avaliar_cobertura("outro", [retorno]).evidencias == (terceira.evidence_id,)
    (entrada,) = conferir_claims([retorno], WS_A, a.alvo)
    assert sustentacao(entrada) == (terceira.evidence_id,)
    assert tuple(e.evidencia for e in retorno.evidencias) == (terceira,)
    assert c.s.evidencias_do_claim(*chave) == antes.evidencias + retorno.evidencias


def test_issue_394_cli_preserva_revisoes_e_cita_so_a_terceira_coleta(tmp_path, capsys):
    banco = abrir_backend("sqlite", tmp_path)
    try:
        c = Cenario(banco)
        a = c.claim(NOME)
        c.pagina(a, "primeira", INICIO)
        c.pagina(c.claim(NOVO), "segunda", NOVA)
        c.relogio.avancar(DIA)
        terceira = c.pagina(a, "terceira", NOVA + DIA)
        c.s.registrar_revisao(
            WS_A,
            a.claim_id,
            revisor="teste",
            motivo="Grafia",
            valor_corrigido="Exemplo Revisto",
        )
    finally:
        banco.fechar()
    saida = tmp_path / "saida"
    saida.mkdir()
    banco.pasta.rename(pasta_do_banco(saida))
    args = [
        "evidencias",
        "claim",
        a.claim_id,
        "--workspace",
        WS_A,
        "--saida",
        str(saida),
    ]
    for prazo in ([], ["--prazo-dias", "3650"]):
        assert cli.main([*args, *prazo]) == 0
        dados = json.loads(capsys.readouterr().out)
        assert [e["evidence_id"] for e in dados["evidencias"]] == [terceira.evidence_id]
        assert [v["valor"] for v in dados["historico"]] == [NOME, "Exemplo Revisto"]


def test_issue_394_telefone_retirado_e_observacao_compartilhada(c):
    a, b = c.claim(), c.claim(alvo=OUTRO_ALVO)
    tel = c.pagina(a, "tel", INICIO)
    c.s.vincular(WS_A, b.claim_id, tel.evidence_id)
    c.pagina(c.claim(NOVO), "sem-telefone", NOVA)
    c.conferir(a, EstadoClaim.DESATUALIZADO, tel, atuais=())
    c.conferir(b, EstadoClaim.OBSERVADO, tel, vence=INICIO + 10 * DIA)


def test_issue_394_telefone_mantido(c):
    claim = c.claim()
    velha = c.pagina(claim, "anterior", INICIO)
    nova = c.pagina(claim, "atual", NOVA)
    c.relogio.avancar(10 * DIA)
    c.conferir(
        claim, EstadoClaim.OBSERVADO, velha, nova, atuais=(nova,), vence=NOVA + 10 * DIA
    )


def test_issue_394_apoio_independente_no_limite_e_depois(c):
    claim = c.claim()
    outra = c.pagina(
        claim, "cadastro", INICIO - DIA, url=OUTRA, fonte=CADASTRO, politica=RFB
    )
    tel = c.pagina(claim, "telefone", INICIO)
    c.pagina(c.claim(NOVO), "sem-telefone", NOVA)
    c.relogio.avancar(DIA)
    for estado in (EstadoClaim.OBSERVADO, EstadoClaim.DESATUALIZADO):
        atual = c.conferir(
            claim,
            estado,
            outra,
            tel,
            atuais=(outra,),
            vence=INICIO + 2 * DIA,
            prazo=3 * DIA,
        )
        assert atual.prazo.dias == 3
        assert atual.prazo.regra == "fonte"
        c.relogio.avancar(timedelta(microseconds=1))


@pytest.mark.parametrize("cadastro_primeiro", [False, True])
def test_issue_394_mesma_url_nao_substitui_fonte_independente(c, cadastro_primeiro):
    claim = c.claim()
    rfb = {"fonte": CADASTRO, "politica": RFB}
    primeiro, segundo = (rfb, {}) if cadastro_primeiro else ({}, rfb)
    antiga = c.pagina(claim, "antiga", INICIO, **primeiro)
    nova = c.pagina(claim, "nova", NOVA, **segundo)
    coleta_site = NOVA if cadastro_primeiro else INICIO
    c.conferir(claim, EstadoClaim.OBSERVADO, antiga, nova, vence=coleta_site + 10 * DIA)


def test_issue_394_duas_edicoes_de_cadastro_mantem_os_dois_apoios(c):
    claim = c.claim()
    antiga = c.pagina(claim, "anterior", INICIO, fonte=CADASTRO, politica=RFB)
    nova = c.pagina(claim, "seguinte", NOVA, fonte=CADASTRO, politica=RFB)
    c.conferir(claim, EstadoClaim.OBSERVADO, antiga, nova, vence=NOVA + 3 * DIA)


@pytest.mark.parametrize("origem", [{"fonte": "incerta"}, {"referencia": OUTRA}])
def test_issue_394_origem_incerta_nao_substitui_pagina_restrita(c, origem):
    claim = c.claim()
    restrita = c.pagina(claim, "restrita", INICIO, politica=POLITICA_RESTRITA)
    c.pagina(c.claim(NOVO), "outra", NOVA, **origem)
    atual = c.conferir(claim, EstadoClaim.RESTRITO, restrita)
    assert atual.evidencias[0].ref.valor_evidenciado is None
    assert restrita.trecho is None


@pytest.mark.parametrize("parcial", [False, True])
def test_issue_394_falha_preserva_pagina_do_telefone(c, parcial):
    claim = c.claim()
    tel = c.pagina(claim, "inicial", INICIO)
    nome = c.claim(NOVO)
    with pytest.raises(TrechoNaoEncontrado):
        c.pagina(nome, "falhou", NOVA, falhar=True)
    c.conferir(nome, EstadoClaim.DESCONHECIDO)
    if parcial:
        c.pagina(nome, "outra", NOVA, url=OUTRA)
    c.conferir(claim, EstadoClaim.OBSERVADO, tel, vence=INICIO + 10 * DIA)


@pytest.mark.parametrize("mesma_url", [True, False])
def test_issue_394_empate_ou_outra_pagina_conflitam(c, mesma_url):
    a, b = c.claim(NOME), c.claim(NOVO)
    primeira = c.pagina(a, "primeira", INICIO)
    mesmo_instante = INICIO.astimezone(timezone(timedelta(hours=-3)))
    segunda = c.pagina(b, "segunda", mesmo_instante, url=URL if mesma_url else OUTRA)
    c.conferir(a, EstadoClaim.CONFLITANTE, primeira)
    c.conferir(b, EstadoClaim.CONFLITANTE, segunda)


@pytest.mark.parametrize(
    "caso", ["workspace", "alvo", "observacao_alheia", "sem_anterior", "sem_nova"]
)
def test_issue_394_sem_prova_da_atualizacao(c, caso):
    claim = c.claim()
    tel = c.pagina(claim, "inicio", INICIO, observar=caso != "sem_anterior")
    nome = c.claim(
        NOVO,
        ws=WS_B if caso == "workspace" else WS_A,
        alvo=OUTRO_ALVO if caso == "alvo" else ALVO,
    )
    c.pagina(
        nome,
        "nova",
        NOVA,
        observar=caso != "sem_nova",
        alvo_obs=OUTRO_ALVO if caso == "observacao_alheia" else None,
    )
    c.conferir(claim, EstadoClaim.OBSERVADO, tel, vence=INICIO + 10 * DIA)


def test_issue_394_livre_substituida_nao_libera_restrita(c):
    claim = c.claim()
    livre = c.pagina(claim, "livre", INICIO)
    restrita = c.pagina(
        claim, "restrita", NOVA, fonte="site", politica=POLITICA_RESTRITA
    )
    atual = c.conferir(claim, EstadoClaim.RESTRITO, livre, restrita, atuais=(restrita,))
    assert atual.evidencias[-1].ref.valor_evidenciado is None
    assert restrita.trecho is None


def test_issue_394_alvo_explicito_so_substitui_apos_coleta(c):
    claim = c.claim()
    tel = c.pagina(claim, "tel", INICIO, alvo_obs=ALVO)
    c.pagina(c.claim(NOVO), "posterior", NOVA + DIA, alvo_obs=ALVO)
    c.conferir(claim, EstadoClaim.OBSERVADO, tel, vence=INICIO + 10 * DIA)
    c.relogio.avancar(DIA)
    c.conferir(claim, EstadoClaim.DESATUALIZADO, tel, atuais=())


def test_issue_394_vinculo_divergente_nao_ressuscita_conflito(c):
    antiga, nova = c.claim(NOME), c.claim(NOVO)
    anterior = c.pagina(antiga, "antiga", INICIO)
    c.s.vincular(WS_A, nova.claim_id, anterior.evidence_id)
    atual = c.pagina(nova, "nova", NOVA)
    c.s.vincular(WS_A, antiga.claim_id, atual.evidence_id)
    c.conferir(antiga, EstadoClaim.DESATUALIZADO, anterior, atual, atuais=(atual,))
    c.conferir(
        nova,
        EstadoClaim.OBSERVADO,
        anterior,
        atual,
        atuais=(atual,),
        vence=NOVA + 10 * DIA,
    )
