"""A pessoa confirma que um site sem CNPJ é da empresa (#372).

Todos os dados são inventados para o teste.
"""

import hashlib
import json
import logging
import multiprocessing
import socket
import sqlite3
import sys
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
import test_qualificacao_servico
from catalogo_sintetico import estabelecimento
from duravel_sintetico import WS, Relogio
from fastapi.testclient import TestClient
from prospeccao_sintetica import dados_do_candidato, gravar_prospeccao, novo_servico
from test_analise_duravel import OFERTAS, contar, correr
from test_investigacao_servico import A, B, P, Servidor, servico, site
from test_issue_480_requalificacao import _por_prospeccao, _requalificar_tudo
from test_qualificacao_execucao import analise_de
from test_qualificacao_servico import (
    CASOS,
    CNPJ,
    OUTRO_CNPJ,
    TELEFONE,
    TRECHO,
    Cenario,
    pagina,
    resultados,
)

from raio_x import cli, migracao_beta
from raio_x.catalogo import Estabelecimento, fonte_rfb
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.db.sqlite_analise import AnaliseSqlite
from raio_x.empresas import ServicoEmpresas
from raio_x.erros import ErroPersistencia
from raio_x.execucao import gates
from raio_x.execucao.analise import ServicoAnalise
from raio_x.execucao.cadastro import LinhaDoCadastro
from raio_x.execucao.confirmacao_de_site import (
    ConfirmacaoRecusada,
    ServicoDeConfirmacao,
    ler_site,
    marca,
)
from raio_x.execucao.investigacao_modelo import OrcamentoDaInvestigacao
from raio_x.execucao.qualificacao import ServicoQualificacao
from raio_x.exportar import Exportacoes, Finalidade, Unidade
from raio_x.frescor import PoliticaFrescor
from raio_x.observacoes import ServicoObservacoes
from raio_x.qualificacao import Estado
from raio_x.web.app import criar_app
from raio_x.web.confirmacoes import CONFIRMACOES, Confirmacoes

pytestmark = pytest.mark.integracao

NOME = "Nome-Marcador-Sintetico-372"
MOTIVO = "Motivo-Marcador-Sintetico-372"
SEM_CNPJ = pagina(taxID=None)


def cenario(arm, **opcoes):
    opcoes.setdefault("pag", SEM_CNPJ)
    opcoes.setdefault("icp_antes", True)
    return Cenario(arm, **opcoes)


def confirmacoes(c, arm=None, **opcoes):
    arm = arm or c.arm
    qualificacao = ServicoQualificacao(
        arm,
        WS,
        ofertas=lambda: c.ofertas,
        fonte_restrita=lambda _: False,
        agora=c.agora,
    )
    return ServicoDeConfirmacao(
        arm,
        WS,
        site_lido=qualificacao.site_lido,
        fonte_restrita=lambda _: False,
        agora=c.agora,
        **opcoes,
    )


def evidencia(c, contendo=""):
    """O `evidence_id` de um trecho do site; `contendo` escolhe qual."""
    for eid, trecho in c.arm.tx.execute(
        "SELECT evidence_id, trecho FROM claim_evidence WHERE workspace_id=?"
        " AND url_origem LIKE 'https://example.com%' ORDER BY rowid",
        (WS,),
    ):
        if contendo in trecho:
            return eid
    raise AssertionError("sem trecho no cenário")


def evidencia_atual(c, dominio=A):
    """O trecho da leitura mais nova deste domínio."""
    [eid] = c.arm.tx.execute(
        "SELECT evidence_id FROM claim_evidence WHERE workspace_id=?"
        " AND url_origem LIKE ? AND instr(trecho, ?) > 0"
        " ORDER BY rowid DESC LIMIT 1",
        (WS, f"https://{dominio}%", TRECHO),
    ).fetchone()
    return eid


def confirmar(c, eid=None, nome=NOME, motivo=MOTIVO):
    return confirmacoes(c).confirmar(
        c.alvo.id, eid or evidencia(c), nome=nome, motivo=motivo
    )


def leitura(c, servico=None):
    return (servico or c.servico).leitura(c.alvo)


def oferta(c, servico=None):
    [lida] = leitura(c, servico)["ofertas"]
    return lida


def identidade(c):
    return next(g for g in oferta(c)["gates"] if g["gate"] == "identidade")


def recusa(chamada):
    with pytest.raises(ConfirmacaoRecusada) as erro:
        chamada()
    return erro.value.codigo


def gravadas(c):
    return contar(c.arm, "confirmacao_de_site"), contar(
        c.arm, "confirmacao_de_site_desfeita"
    )


def test_sem_cnpj_fica_pendente_e_vira_acionavel_depois_de_confirmar(arm):
    c = cenario(arm)
    analise = analise_de(c)
    correr(analise)
    assert oferta(c)["estado"] == "pending"
    assert identidade(c)["acao"] == "informar_site"
    assert identidade(c)["acao_adicional"] == "confirmar_site"
    assert "confirmacao" not in leitura(c)

    feita = confirmar(c)
    correr(analise)  # requalifica sozinho, como no bloqueio

    lida = leitura(c)
    assert lida["ofertas"][0]["estado"] == "actionable"
    assert lida["ofertas"][0]["ranking"]["posicao"] == 1
    assert identidade(c).get("acao_adicional") is None
    assert lida["confirmacao"] == {
        "id": feita.confirmacao_id,
        "confirmado_por": NOME,
        "motivo": MOTIVO,
        "em": feita.criado_em,
        "trecho": c.evidencias.obter_evidencia(WS, feita.evidence_id).trecho,
        "dominio": "example.com",
    }


def test_a_referencia_e_a_evidence_escolhida_com_a_marca_da_confirmacao(arm):
    c = cenario(arm)
    feita = confirmar(c)
    feito = c.qualificar()
    [gate] = [g for g in feito.qualificacao.gates if g.gate.value == "identidade"]
    [referencia] = gate.referencias
    trecho = c.evidencias.obter_evidencia(WS, feita.evidence_id).trecho_sha256
    assert referencia.id == feita.evidence_id
    esperada = hashlib.sha256(
        json.dumps([trecho, feita.confirmacao_id]).encode()
    ).hexdigest()
    assert referencia.marca == marca(trecho, feita.confirmacao_id) == esperada
    assert c.estado() is Estado.ACTIONABLE


OUTROS = {
    nome: caso
    for nome, caso in CASOS.items()
    if caso[2] != "identidade" and "pag" not in caso[0]
}


@pytest.mark.parametrize("nome", [*OUTROS, "contato_ausente", "email_de_agencia"])
def test_confirmar_nao_aprova_nenhum_dos_outros_sete_gates(arm, nome):
    opcoes, preparar, gate, esperado = CASOS[nome]
    opcoes = dict(opcoes)
    if "ia" in opcoes:
        opcoes["ia"] = opcoes["ia"]()
    if "pag" in opcoes:  # o caso muda a página: mantém-na sem CNPJ
        extra = (
            {"telephone": None, "email": "contato@agencia.example"}
            if nome == "email_de_agencia"
            else {"telephone": None}
        )
        opcoes["pag"] = pagina(taxID=None, **extra)
    c = cenario(arm, icp_antes=False, **opcoes)
    preparar(c)
    confirmar(c)
    feito = c.qualificar()
    lidos = resultados(feito.qualificacao)
    assert lidos["identidade"] == "passou"
    assert lidos[gate] == esperado
    assert c.estado() is not Estado.ACTIONABLE


def test_ha_um_caso_para_cada_um_dos_outros_sete_gates():
    cobertos = {caso[2] for caso in CASOS.values()} - {"identidade"}
    assert len(cobertos) == 7


@pytest.mark.parametrize("caso", ["varias_unidades", "divergente", "com_o_cnpj"])
def test_situacao_que_nao_permite_recusa_sem_gravar_e_sem_aviso(arm, caso):
    paginas = {
        "varias_unidades": pagina(taxID=None)
        + f"<p>CNPJ {CNPJ}</p><p>CNPJ {OUTRO_CNPJ}</p>",
        "divergente": pagina(taxID=OUTRO_CNPJ),
        "com_o_cnpj": pagina(),
    }
    c = cenario(arm, pag=paginas[caso])
    assert recusa(lambda: confirmar(c)) == "confirmacao_nao_permitida"
    assert gravadas(c) == (0, 0)
    assert not any(g.get("acao_adicional") for g in oferta(c)["gates"])


@pytest.mark.parametrize(
    "cnpj,situacoes",
    [(CNPJ, []), (None, ["sem_cnpj"])],
    ids=["site_nao_lido", "alvo_sem_cnpj"],
)
def test_site_nao_lido_ou_alvo_sem_cnpj_nao_permite(arm, cnpj, situacoes):
    c = cenario(arm)
    lido = c.servico.site_lido(c.alvo)
    assert lido.permite
    negado = ler_site(
        arm,
        WS,
        c.alvo,
        cnpj,
        lido.snapshot_ids,
        [{"conteudo": {"situacao_do_site": s}} for s in situacoes],
    )
    servico = ServicoDeConfirmacao(
        arm,
        WS,
        site_lido=lambda _: negado,
        fonte_restrita=lambda _: False,
        agora=c.agora,
    )
    eid = evidencia(c)
    assert (
        recusa(lambda: servico.confirmar(c.alvo.id, eid, nome=NOME, motivo=MOTIVO))
        == "confirmacao_nao_permitida"
    )
    assert gravadas(c) == (0, 0)


@pytest.mark.parametrize(
    "nome,motivo",
    [
        ("", MOTIVO),
        ("   ", MOTIVO),
        (NOME, ""),
        ("n" * 201, MOTIVO),
        (NOME, "m" * 2001),
        ("a\x00b", MOTIVO),
        ("a\ud800", MOTIVO),
        (None, MOTIVO),
    ],
)
def test_nome_ou_motivo_invalido_recusa_sem_gravar(arm, nome, motivo):
    c = cenario(arm)
    assert recusa(lambda: confirmar(c, nome=nome, motivo=motivo)) == "pedido_invalido"
    assert gravadas(c) == (0, 0)


def test_nome_e_motivo_no_limite_sao_aceitos(arm):
    c = cenario(arm)
    feita = confirmar(c, nome=f"  {'n' * 200}  ", motivo="m" * 2000)
    assert feita.confirmado_por == "n" * 200 and len(feita.motivo) == 2000


def test_trecho_que_a_unidade_nao_leu_recusa_sem_gravar(arm):
    c = cenario(arm)
    for eid in ("evidencia-que-nao-existe", ""):
        assert recusa(lambda e=eid: confirmar(c, e or "x")) == "trecho_inexistente"
    assert gravadas(c) == (0, 0)


def test_unidade_de_outro_workspace_nao_e_alcancada(arm):
    c = cenario(arm)
    eid = evidencia(c)
    outro = ServicoDeConfirmacao(
        arm,
        "outro-workspace",
        site_lido=lambda _: None,
        fonte_restrita=lambda _: False,
        agora=c.agora,
    )
    assert (
        recusa(lambda: outro.confirmar(c.alvo.id, eid, nome=NOME, motivo=MOTIVO))
        == "lead_inexistente"
    )
    assert gravadas(c) == (0, 0)


def test_repetir_o_mesmo_pedido_nao_grava_de_novo_e_outro_e_recusado(arm):
    c = cenario(arm)
    primeira = confirmar(c)
    assert confirmar(c) == primeira
    assert recusa(lambda: confirmar(c, motivo="outro")) == "confirmacao_ja_existe"
    assert gravadas(c) == (1, 0)


def test_reler_sem_mudanca_mantem_e_desfazer_remove_com_o_banco_reaberto(arm, tmp_path):
    c = cenario(arm)
    analise = analise_de(c)
    feita = confirmar(c)
    correr(analise)
    pasta = c.arm.caminho_transacional.parent

    with ArmazenamentoSqlite.abrir(pasta) as outro:
        reaberto = ServicoQualificacao(
            outro,
            WS,
            ofertas=lambda: c.ofertas,
            fonte_restrita=lambda _: False,
            agora=c.agora,
        )
        assert reaberto.situacao_vigente(c.alvo, "oferta").estado is Estado.ACTIONABLE
        assert oferta(c, reaberto)["motivos_de_stale"] == []

    desfeita = confirmacoes(c).desfazer(
        feita.confirmacao_id, nome="Outra pessoa", motivo="engano"
    )

    with ArmazenamentoSqlite.abrir(pasta) as outro:
        reaberto = ServicoQualificacao(
            outro,
            WS,
            ofertas=lambda: c.ofertas,
            fonte_restrita=lambda _: False,
            agora=c.agora,
        )
        assert oferta(c, reaberto)["estado"] == "stale"
        assert "confirmacao" not in leitura(c, reaberto)
    [historico] = confirmacoes(c).historico(c.alvo.id)
    assert (historico.confirmado_por, historico.criado_em) == (NOME, feita.criado_em)
    assert (historico.desfeito_por, historico.desfeita_em) == (
        "Outra pessoa",
        desfeita.desfeita_em,
    )
    correr(analise)
    assert oferta(c)["estado"] == "pending"
    assert identidade(c)["acao_adicional"] == "confirmar_site"


def test_desfazer_de_novo_mantem_o_primeiro_e_id_desconhecido_recusa(arm):
    c = cenario(arm)
    feita = confirmar(c)
    servico = confirmacoes(c)
    primeira = servico.desfazer(feita.confirmacao_id, nome="a", motivo="b")
    assert servico.desfazer(feita.confirmacao_id, nome="c", motivo="d") == primeira
    assert (
        recusa(lambda: servico.desfazer("nao-existe", nome="a", motivo="b"))
        == "confirmacao_inexistente"
    )
    assert gravadas(c) == (1, 1)


def test_desfazer_a_nova_nao_ressuscita_a_anterior(arm):
    c = cenario(arm)
    servico = confirmacoes(c)
    primeira = confirmar(c)
    servico.desfazer(primeira.confirmacao_id, nome="a", motivo="b")
    segunda = confirmar(c, motivo="segunda")
    servico.desfazer(segunda.confirmacao_id, nome="a", motivo="b")
    assert "confirmacao" not in leitura(c)


def test_o_banco_recusa_update_delete_e_troca(arm):
    c = cenario(arm)
    feita = confirmar(c)
    confirmacoes(c).desfazer(feita.confirmacao_id, nome="a", motivo="b")
    for tabela in ("confirmacao_de_site", "confirmacao_de_site_desfeita"):
        for sql in (
            f"UPDATE {tabela} SET motivo='x'",  # noqa: S608
            f"DELETE FROM {tabela}",  # noqa: S608
            f"INSERT OR REPLACE INTO {tabela} SELECT * FROM {tabela}",  # noqa: S608
        ):
            with pytest.raises(sqlite3.DatabaseError, match="registro_imutavel"):
                arm.tx.execute(sql)
    assert gravadas(c) == (1, 1)


@pytest.mark.parametrize(
    "coluna,valor",
    [
        ("workspace_id", "outro-workspace"),
        ("establishment_id", "outra-unidade"),
        ("evidence_id", "outra-evidence"),
    ],
)
def test_o_banco_confere_unidade_e_evidence_do_mesmo_workspace(arm, coluna, valor):
    c = cenario(arm)
    linha = {
        "workspace_id": WS,
        "establishment_id": c.alvo.id,
        "dominio": "example.com",
        "ordem": 1,
        "confirmacao_id": "c-1",
        "evidence_id": evidencia(c),
        "confirmado_por": "a",
        "motivo": "b",
        "criado_em": "2026-12-27T10:00:00+00:00",
        coluna: valor,
    }
    externa = sqlite3.connect(c.arm.caminho_transacional)  # sem `foreign_keys`
    try:
        with pytest.raises(sqlite3.DatabaseError, match="referencia_inexistente"):
            externa.execute(
                f"INSERT INTO confirmacao_de_site ({','.join(linha)})"  # noqa: S608
                f" VALUES ({','.join('?' * len(linha))})",
                tuple(linha.values()),
            )
    finally:
        externa.close()


def test_trecho_no_prazo_passa_e_vencido_fica_desconhecido(arm):
    c = cenario(arm)
    feita = confirmar(c)
    capturado = datetime.fromisoformat(
        arm.tx.execute("SELECT max(capturado_em) FROM snapshot").fetchone()[0]
    )
    limite = c.servico._frescor.avaliar(
        "cnpj", "site", coletado_em=capturado, agora=capturado
    ).vence_em
    c.agora.avancar(seconds=(limite - c.agora()).total_seconds())
    assert c.agora() == limite
    assert leitura(c)["confirmacao"]["id"] == feita.confirmacao_id
    assert resultados(c.qualificar().qualificacao)["identidade"] == "passou"

    c.agora.avancar(seconds=1)
    assert "confirmacao" not in leitura(c)
    assert identidade(c).get("acao_adicional") is None
    assert oferta(c)["estado"] == "stale"
    assert resultados(c.qualificar().qualificacao)["identidade"] == "desconhecido"
    assert recusa(lambda: confirmar(c)) == "confirmacao_nao_permitida"


def test_nome_e_motivo_nao_saem_em_log_nem_no_pedido_a_ia(arm, caplog, monkeypatch):
    c = cenario(arm, icp_antes=False)
    caplog.set_level(logging.DEBUG)
    pedidos = []
    original = c.ia.fit

    def fit(*args):
        pedidos.append(repr(args))
        return original(*args)

    monkeypatch.setattr(c.ia, "fit", fit)
    feita = confirmar(c)
    c.ativar_icp()
    analise = analise_de(c)
    correr(analise)
    confirmacoes(c).desfazer(feita.confirmacao_id, nome=NOME, motivo=MOTIVO)
    correr(analise)
    leitura(c)
    assert recusa(lambda: confirmar(c, nome=NOME, motivo="")) == "pedido_invalido"
    for texto in (caplog.text, repr(pedidos), repr(feita), repr(c.qualificar())):
        assert "Marcador-Sintetico" not in texto


def test_requalificar_nao_usa_rede(arm, monkeypatch):
    c = cenario(arm)
    analise = analise_de(c)
    correr(analise)

    def sem_rede(*_a, **_k):
        raise AssertionError("rede")

    monkeypatch.setattr(socket.socket, "connect", sem_rede)
    monkeypatch.setattr(socket, "getaddrinfo", sem_rede)
    feita = confirmar(c)
    correr(analise)
    assert analise.acionaveis(P) == (1, 1)
    confirmacoes(c).desfazer(feita.confirmacao_id, nome="a", motivo="b")
    correr(analise)
    assert analise.acionaveis(P) == (0, 0)
    assert analise.pendente() is None


def outra_evidencia(c, *, dominio, trecho=TRECHO, fonte="site"):
    """Um trecho gravado fora das páginas que a unidade leu."""
    observacoes = ServicoObservacoes(c.arm.observacoes)
    origem = f"https://{dominio}/outra"
    recurso = ServicoEmpresas(c.arm.empresas).registrar_recurso(WS, "dominio", dominio)
    ocorrencia = observacoes.registrar_ocorrencia(
        WS,
        recurso.entidade,
        fonte=fonte,
        referencia_de_origem=origem,
        execucao="execucao-sintetica",
        politica_fonte="politica-sintetica",
    ).entidade
    snapshot = observacoes.registrar_snapshot(
        WS,
        ocorrencia,
        f"<p>{trecho}</p>".encode(),
        capturado_em=c.agora(),
    )
    return c.evidencias.registrar_evidencia(
        WS,
        snapshot_id=snapshot.entidade.snapshot_id,
        trecho=trecho,
        url_origem=origem,
        tipo="observado",
    ).entidade.evidence_id


@pytest.mark.parametrize("dominio", ["example.org", "example.com"])
def test_evidence_fora_das_paginas_da_unidade_e_recusada(arm, dominio):
    """Outro site ou o mesmo domínio em outra leitura (outra unidade)."""
    c = cenario(arm)
    eid = outra_evidencia(c, dominio=dominio)
    assert recusa(lambda: confirmar(c, eid)) == "trecho_inexistente"
    assert gravadas(c) == (0, 0)


# --------------------------------------------------------------- o site muda


def reler(c, pag, dominio=A, prospeccao="p-2", *, analisar=True):
    """Outra prospecção da mesma unidade, com o site como está agora.

    Sem `analisar`, a análise fica criada e quem chama a executa depois.
    """
    c.agora.avancar(days=15)  # passou o prazo de reaproveitar a leitura
    candidatos = [(f"osm:node:{n}", dados_do_candidato(n)) for n in (1, 2, 3)]
    candidatos[0][1]["candidato"].update(cnpj=CNPJ, dominio=dominio)
    gravar_prospeccao(c.arm, WS, run_id=prospeccao, candidatos=candidatos)
    # Outro gerador de ids: o do cenário repetiria os da primeira prospecção.
    selecao = novo_servico(
        c.arm, None, WS, gerar_id=lambda: f"releitura-{uuid4().hex}"
    ).selecionar(prospeccao, modo="automatica", identidades=None)
    run, *_ = [execucao for _, execucao in selecao.execucoes]
    investigacao = servico(
        c.arm, Servidor(**{dominio: pag}), agora=c.agora, ia_com_limite=True
    )
    investigacao.iniciar(
        prospeccao,
        orcamento=OrcamentoDaInvestigacao(8, 30 * 1024**2, 400_000),
        sites=[site(1, dominio)],
    )
    investigacao.executar(run)
    # Direto, sem `pendente()`: a requalificação entra nos testes do outro caminho.
    linha = LinhaDoCadastro(
        Estabelecimento(
            **estabelecimento(
                374, situacao_cadastral="ativa", nome_empresarial="Oficina Modelo"
            )
        ),
        fonte=fonte_rfb("").fonte,
        versao_fonte="2026-12",  # a de novembro já venceu em 15 dias
    )
    analise = ServicoAnalise(
        c.arm,
        WS,
        ofertas=lambda: c.ofertas,
        fonte_restrita=lambda _: False,
        ia=lambda: c.ia.ia,
        agora=c.agora,
        ler_cadastro=lambda: nullcontext(lambda n: linha if n == CNPJ else None),
    )
    criada = analise.criar(run)
    if analisar:
        analise.executar(criada)
    return analise, criada


@pytest.fixture
def confirmado(arm):
    c = cenario(arm)
    analise = analise_de(c)
    correr(analise)
    feita = confirmar(c, evidencia(c, TRECHO))
    correr(analise)
    assert oferta(c)["estado"] == "actionable"
    return c, feita


def test_o_mesmo_trecho_numa_releitura_mantem_a_confirmacao(confirmado):
    c, feita = confirmado
    reler(c, SEM_CNPJ + "<p>Novidade da semana</p>")
    assert leitura(c)["confirmacao"]["id"] == feita.confirmacao_id
    assert oferta(c)["estado"] == "actionable"


@pytest.mark.parametrize(
    "pag,identidade_passa",
    [
        (pagina(taxID=OUTRO_CNPJ), False),
        (SEM_CNPJ + f"<p>CNPJ {CNPJ}</p><p>CNPJ {OUTRO_CNPJ}</p>", True),
        (pagina(), True),
    ],
    ids=["outro_cnpj", "varios_cnpjs", "o_cnpj_do_alvo"],
)
def test_site_que_passa_a_mostrar_cnpj_derruba_a_confirmacao(
    confirmado, pag, identidade_passa
):
    c, feita = confirmado
    reler(c, pag)
    assert "confirmacao" not in leitura(c)
    assert identidade(c).get("acao_adicional") is None
    [gate] = [
        g for g in c.qualificar().qualificacao.gates if g.gate.value == "identidade"
    ]
    assert (gate.resultado.value == "passou") is identidade_passa
    # Passando, é pela regra normal: a referência não leva a marca da confirmação.
    for referencia in gate.referencias:
        lida = c.evidencias.obter_evidencia(WS, referencia.id)
        if lida is not None:
            assert referencia.marca != marca(lida.trecho_sha256, feita.confirmacao_id)


@pytest.mark.parametrize(
    "pag,dominio",
    [(SEM_CNPJ.replace(TRECHO, "Outro texto"), A), (SEM_CNPJ, B)],
    ids=["trecho_sumiu", "outro_dominio"],
)
def test_sem_o_trecho_ou_com_outro_dominio_fica_desconhecido(confirmado, pag, dominio):
    c, _feita = confirmado
    reler(c, pag, dominio)
    assert "confirmacao" not in leitura(c)
    assert oferta(c)["estado"] != "actionable"
    assert resultados(c.qualificar().qualificacao)["identidade"] == "desconhecido"


def _estado(c):
    c.qualificar()
    return oferta(c)["estado"]


def _nao_vale(c, identidade_fica="desconhecido"):
    assert resultados(c.qualificar().qualificacao)["identidade"] == identidade_fica
    assert oferta(c)["estado"] != "actionable"
    assert "confirmacao" not in leitura(c)


@pytest.mark.parametrize(
    "pag,dominio",
    [
        (pagina(), A),
        (pagina(taxID=OUTRO_CNPJ), A),
        (SEM_CNPJ.replace(TRECHO, "Outro texto"), A),
        (SEM_CNPJ, B),
    ],
    ids=["cnpj_do_alvo", "outro_cnpj", "trecho_sumiu", "outro_dominio"],
)
def test_confirmacao_encerrada_pelo_site_nao_volta_sozinha(confirmado, pag, dominio):
    c, feita = confirmado
    reler(c, pag, dominio)
    reler(c, SEM_CNPJ, prospeccao="p-3")
    _nao_vale(c)
    # Volta só por um ato novo da pessoa.
    assert identidade(c)["acao_adicional"] == "confirmar_site"
    nova = confirmar(c, evidencia_atual(c))
    assert nova.confirmacao_id != feita.confirmacao_id
    assert _estado(c) == "actionable"


def test_leitura_que_falha_nao_encerra_a_confirmacao(confirmado):
    c, feita = confirmado
    reler(c, None)
    reler(c, SEM_CNPJ, prospeccao="p-3")
    assert leitura(c)["confirmacao"]["id"] == feita.confirmacao_id


def _corrigir_o_cnpj_do_site(c):
    claims = [
        linha["claim_id"]
        for linha in c.arm.evidencias.listar_claims_do_alvo(WS, c.alvo.tipo, c.alvo.id)
        if linha["campo"] == "cnpj" and linha["valor"] == CNPJ
    ]
    assert claims
    for claim in claims:
        c.corrigir(claim, OUTRO_CNPJ)


@pytest.mark.parametrize(
    "relida", [SEM_CNPJ, pagina()], ids=["sem_cnpj", "cnpj_do_alvo"]
)
def test_correcao_anterior_continua_valendo_depois_da_releitura(arm, relida):
    c = cenario(arm, pag=pagina())
    correr(analise_de(c))
    _corrigir_o_cnpj_do_site(c)
    reler(c, relida)
    _nao_vale(c, "falhou")
    assert identidade(c).get("acao_adicional") is None
    codigo = recusa(lambda: confirmar(c, evidencia_atual(c)))
    assert codigo == "confirmacao_nao_permitida"
    assert gravadas(c) == (0, 0)


def test_correcao_posterior_derruba_a_confirmacao_mesmo_com_releitura(arm):
    c = cenario(arm, pag=pagina())
    correr(analise_de(c))
    reler(c, SEM_CNPJ)
    confirmar(c, evidencia_atual(c))
    assert _estado(c) == "actionable"
    _corrigir_o_cnpj_do_site(c)
    _nao_vale(c, "falhou")
    reler(c, SEM_CNPJ, prospeccao="p-3")
    _nao_vale(c, "falhou")
    assert identidade(c).get("acao_adicional") is None
    codigo = recusa(lambda: confirmar(c, evidencia_atual(c)))
    assert codigo == "confirmacao_nao_permitida"


def test_vale_a_correcao_mais_recente(arm):
    c = cenario(arm, pag=pagina())
    correr(analise_de(c))
    _corrigir_o_cnpj_do_site(c)
    reler(c, SEM_CNPJ)
    _nao_vale(c, "falhou")
    for linha in c.arm.evidencias.listar_claims_do_alvo(WS, c.alvo.tipo, c.alvo.id):
        if linha["campo"] == "cnpj" and linha["valor"] == CNPJ:
            c.corrigir(linha["claim_id"], CNPJ)
    assert resultados(c.qualificar().qualificacao)["identidade"] == "desconhecido"
    assert identidade(c)["acao_adicional"] == "confirmar_site"
    confirmar(c, evidencia_atual(c))
    assert resultados(c.qualificar().qualificacao)["identidade"] == "passou"


def test_prazo_vencido_nao_encerra_e_volta_quando_o_site_e_relido(confirmado):
    c, feita = confirmado
    c.agora.avancar(seconds=400 * 86400)
    assert "confirmacao" not in leitura(c)
    reler(c, SEM_CNPJ)
    assert leitura(c)["confirmacao"]["id"] == feita.confirmacao_id


def test_depois_de_desfazer_vale_a_confirmacao_nova(confirmado):
    c, feita = confirmado
    desfazer = confirmacoes(c).desfazer
    desfazer(feita.confirmacao_id, nome=NOME, motivo=MOTIVO)
    nova = confirmar(c, motivo="outro motivo")
    assert _estado(c) == "actionable"
    assert leitura(c)["confirmacao"]["id"] == nova.confirmacao_id
    desfazer(nova.confirmacao_id, nome=NOME, motivo=MOTIVO)
    _nao_vale(c)


def test_issue_499_confirmar_de_novo_a_mesma_evidence_vence_a_qualificacao_antiga(
    confirmado,
):
    c, feita = confirmado
    confirmacoes(c).desfazer(feita.confirmacao_id, nome=NOME, motivo=MOTIVO)
    nova = confirmar(c, feita.evidence_id)
    assert nova.confirmacao_id != feita.confirmacao_id
    # A gravada leva a marca da confirmação desfeita: só vale depois de requalificar.
    assert oferta(c)["estado"] == "stale"
    assert _estado(c) == "actionable"


def test_issue_499_correcao_humana_do_cnpj_so_vale_no_dominio_em_que_foi_feita(arm):
    c = cenario(arm, pag=pagina())
    correr(analise_de(c))
    _corrigir_o_cnpj_do_site(c)  # o CNPJ lido em example.com está errado
    _nao_vale(c, "falhou")
    reler(c, SEM_CNPJ, dominio=B)
    assert resultados(c.qualificar().qualificacao)["identidade"] == "desconhecido"
    assert identidade(c)["acao_adicional"] == "confirmar_site"
    confirmar(c, evidencia_atual(c, B))
    assert _estado(c) == "actionable"


@pytest.mark.parametrize(
    "inicial,contato,trecho",
    [
        (SEM_CNPJ, "<p>Fale conosco</p>", TRECHO),
        (f"<p>{TRECHO}</p>", SEM_CNPJ, TELEFONE),
    ],
    ids=["trecho_na_inicial", "trecho_so_no_contato"],
)
def test_issue_499_leitura_parcial_sem_o_trecho_encerra_a_confirmacao(
    arm, inicial, contato, trecho
):
    """Na releitura a página de contato falha: encerra só se o trecho estava só nela."""
    paginas = {"/": '<a href="/contato">Contato</a>' + inicial, "/contato": contato}
    c = cenario(arm, pag=paginas)
    analise = analise_de(c)
    correr(analise)
    feita = confirmar(c, evidencia(c, trecho))
    origem = c.evidencias.obter_evidencia(WS, feita.evidence_id).url_origem
    assert origem.endswith("/contato") is (trecho == TELEFONE)
    correr(analise)
    assert oferta(c)["estado"] == "actionable"

    reler(c, {**paginas, "/contato": None})
    if trecho == TRECHO:  # a inicial respondeu e ainda traz o trecho
        assert leitura(c)["confirmacao"]["id"] == feita.confirmacao_id
        assert _estado(c) == "actionable"
        return
    _nao_vale(c)
    reler(c, paginas, prospeccao="p-3")  # a página voltar a responder não basta
    _nao_vale(c)
    assert identidade(c)["acao_adicional"] == "confirmar_site"


@pytest.mark.parametrize(
    "atrasada", [pagina(), pagina(taxID=OUTRO_CNPJ)], ids=["do_alvo", "outro_cnpj"]
)
def test_issue_499_analise_criada_antes_e_concluida_depois_encerra_a_confirmacao(
    arm, atrasada
):
    c = cenario(arm)
    correr(analise_de(c))
    analise, criada = reler(c, atrasada, analisar=False)  # mostra CNPJ
    reler(c, SEM_CNPJ, prospeccao="p-3")
    confirmar(c, evidencia_atual(c))
    assert _estado(c) == "actionable"

    c.agora.avancar(seconds=1)
    analise.executar(criada)
    assert "confirmacao" not in leitura(c)
    reler(c, SEM_CNPJ, prospeccao="p-4")  # o que se encerrou não volta
    assert "confirmacao" not in leitura(c)


@pytest.mark.parametrize(
    "atrasada,dominio,antes",
    [
        (pagina(taxID=OUTRO_CNPJ), A, True),  # quem confirmou já a tinha
        ("<p>Fale conosco</p>", A, False),  # sem o trecho, mas é leitura mais velha
        (pagina(taxID=OUTRO_CNPJ), B, False),  # o CNPJ é de outro site
    ],
    ids=["com_cnpj_concluida_antes", "sem_cnpj_concluida_depois", "outro_dominio"],
)
def test_issue_499_analise_anterior_sem_cnpj_novo_no_site_nao_encerra(
    arm, atrasada, dominio, antes
):
    c = cenario(arm)
    correr(analise_de(c))
    analise, criada = reler(c, atrasada, dominio=dominio, analisar=False)
    if antes:
        analise.executar(criada)
    reler(c, SEM_CNPJ, prospeccao="p-3")
    confirmar(c, evidencia_atual(c))
    if not antes:
        c.agora.avancar(seconds=1)
        analise.executar(criada)
    # A análise mais velha pode mudar o fit; a identidade continua confirmada.
    assert resultados(c.qualificar().qualificacao)["identidade"] == "passou"
    assert "confirmacao" in leitura(c)


def test_erro_de_banco_na_rota_fala_da_confirmacao(tmp_path):
    def abrir():
        raise ErroPersistencia("falha sintética")

    app = criar_app(tmp_path, confirmacoes=Confirmacoes(abrir))
    with TestClient(app) as cliente:
        resposta = cliente.post(
            CONFIRMACOES + "/c-1/desfazer", json={"nome": "a", "motivo": "b"}
        )
    assert resposta.status_code == 500, resposta.text
    assert resposta.json()["detail"] == {
        "codigo": "listas_falharam",
        "mensagem": "Não foi possível ler ou gravar a confirmação do site.",
    }


_CORPO_DE_ANULACAO = {"nome": "a", "motivo": "b"}


@pytest.mark.parametrize(
    ("metodo", "rota", "corpo"),
    [
        ("GET", "?alvo_id=a-1", None),
        ("POST", "", {"alvo_id": "a-1", "evidence_id": "e-1", **_CORPO_DE_ANULACAO}),
        ("POST", "/c-1/desfazer", _CORPO_DE_ANULACAO),
    ],
    ids=["ler", "confirmar", "desfazer"],
)
def test_issue_499_erro_de_banco_na_confirmacao_sai_no_log_com_nome_proprio(
    tmp_path, caplog, metodo, rota, corpo
):
    def abrir():
        raise ErroPersistencia("falha sintética")

    app = criar_app(tmp_path, confirmacoes=Confirmacoes(abrir))
    with TestClient(app) as cliente:
        resposta = cliente.request(metodo, CONFIRMACOES + rota, json=corpo)
    assert resposta.status_code == 500, resposta.text
    assert "confirmacao_de_site_falhou: ErroPersistencia em " in caplog.text
    assert "listas_falharam" not in caplog.text


# ------------------------------------------------------------- dois processos


def _servico_de_outro_processo(arm, instante):
    def agora():
        return datetime.fromisoformat(instante)

    qualificacao = ServicoQualificacao(
        arm, WS, ofertas=lambda: (), fonte_restrita=lambda _: False, agora=agora
    )
    return ServicoDeConfirmacao(
        arm,
        WS,
        site_lido=qualificacao.site_lido,
        fonte_restrita=lambda _: False,
        agora=agora,
    )


def _confirmar_em_outro_processo(pasta, alvo_id, eid, instante, tentando, feito):
    with ArmazenamentoSqlite.abrir(pasta) as arm:
        servico_ = _servico_de_outro_processo(arm, instante)
        tentando.set()
        try:
            servico_.confirmar(alvo_id, eid, nome="Outra pessoa", motivo="outro")
        except ConfirmacaoRecusada as erro:
            feito.set()
            sys.exit(0 if erro.codigo == "confirmacao_ja_existe" else 2)
        sys.exit(1)


def _desfazer_em_outro_processo(pasta, confirmacao_id, instante, tentando, feito):
    with ArmazenamentoSqlite.abrir(pasta) as arm:
        servico_ = _servico_de_outro_processo(arm, instante)
        tentando.set()
        servico_.desfazer(confirmacao_id, nome="a", motivo="b")
        feito.set()


def _no_meio(alvo, *args):
    ctx = multiprocessing.get_context("spawn")
    tentando, feito = ctx.Event(), ctx.Event()
    outro = ctx.Process(target=alvo, args=(*args, tentando, feito))

    def entrar():
        outro.start()
        assert tentando.wait(30)
        # A transação está aberta: o outro processo espera, não entra no meio.
        assert not feito.wait(0.5)

    def terminar():
        outro.join(30)
        assert outro.exitcode == 0 and feito.is_set()

    return entrar, terminar


def test_duas_confirmacoes_ao_mesmo_tempo_gravam_uma_so(arm, monkeypatch):
    c = cenario(arm)
    eid = evidencia(c)
    entrar, terminar = _no_meio(
        _confirmar_em_outro_processo,
        c.arm.caminho_transacional.parent,
        c.alvo.id,
        eid,
        c.agora().isoformat(),
    )
    inserir = c.arm.confirmacoes_de_site.inserir

    def inserir_com_outro_no_meio(*args, **kwargs):
        entrar()
        inserir(*args, **kwargs)

    monkeypatch.setattr(
        c.arm.confirmacoes_de_site, "inserir", inserir_com_outro_no_meio
    )
    confirmar(c, eid)
    terminar()
    assert gravadas(c) == (1, 0)


def test_desfazer_durante_a_qualificacao_de_outro_processo_nao_fica_acionavel(
    arm, monkeypatch
):
    c = cenario(arm)
    feita = confirmar(c)
    entrar, terminar = _no_meio(
        _desfazer_em_outro_processo,
        c.arm.caminho_transacional.parent,
        feita.confirmacao_id,
        c.agora().isoformat(),
    )
    montar = gates.montar

    def montar_com_outro_no_meio(*args, **kwargs):
        entrar()
        return montar(*args, **kwargs)

    monkeypatch.setattr(gates, "montar", montar_com_outro_no_meio)
    c.qualificar()
    monkeypatch.undo()
    terminar()
    assert c.estado() is not Estado.ACTIONABLE
    assert c.servico.ranquear("oferta") is None


def test_confirmar_e_desfazer_requalificam_as_duas_prospeccoes(arm):
    c = cenario(arm)
    correr(analise_de(c))
    reler(c, SEM_CNPJ)
    analise = analise_de(c)
    _requalificar_tudo(c, analise)
    uma_cada = [(P, "concluida"), ("p-2", "concluida")]
    assert oferta(c)["estado"] != "actionable"

    feita = confirmar(c, evidencia_atual(c))
    depois_de_confirmar = _requalificar_tudo(c, analise)
    # A primeira oferta acionável ativa a política de ranking, que faz parte do contexto:
    # a primeira prospecção é refeita uma vez mais e a fila se esgota.
    assert _por_prospeccao(arm, depois_de_confirmar) == [(P, "concluida"), *uma_cada]
    assert oferta(c)["estado"] == "actionable"
    c.agora.avancar(seconds=1)
    assert analise.pendente() is None

    confirmacoes(c).desfazer(feita.confirmacao_id, nome="a", motivo="b")
    depois_de_desfazer = _requalificar_tudo(c, analise)
    assert _por_prospeccao(arm, depois_de_desfazer) == uma_cada
    assert not set(depois_de_confirmar) & set(depois_de_desfazer)
    assert oferta(c)["estado"] != "actionable"
    c.agora.avancar(seconds=1)
    assert analise.pendente() is None


# ------------------------------------------------- banco antigo e exportação


def test_contagens_gravadas_antes_desta_mudanca_requalificam_sem_erro_nem_rede(
    arm, monkeypatch
):
    c = cenario(arm)
    analise = analise_de(c)
    correr(analise)
    atual = AnaliseSqlite.contexto_da_qualificacao
    # Como o código anterior gravava: sem a contagem das confirmações.
    monkeypatch.setattr(
        AnaliseSqlite, "contexto_da_qualificacao", lambda self: atual(self)[:-1]
    )
    c.ativar_icp(versao=2)
    antiga = analise.pendente()
    assert antiga is not None and antiga.startswith("req-")
    correr(analise)
    monkeypatch.undo()

    def sem_rede(*_a, **_k):
        raise AssertionError("rede")

    monkeypatch.setattr(socket.socket, "connect", sem_rede)
    monkeypatch.setattr(socket, "getaddrinfo", sem_rede)
    nova = analise.pendente()
    assert nova is not None and nova.startswith("req-") and nova != antiga
    correr(analise)
    assert analise.pendente() is None
    estados = [
        linha[0]
        for linha in arm.tx.execute(
            "SELECT estado FROM investigation_run WHERE investigation_run_id IN (?,?)",
            (antiga, nova),
        )
    ]
    assert estados == ["concluida", "concluida"]


def test_a_entrega_exportada_nao_leva_nome_nem_motivo(arm):
    c = cenario(arm)
    confirmar(c)
    c.qualificar()
    exportacoes = Exportacoes(
        arm.exportacoes,
        empresas=arm.empresas,
        evidencias=c.evidencias,
        frescor=PoliticaFrescor.ler(),
        fonte_restrita=lambda _: False,
        vigente=c.historico.vigente,
        analise=lambda *_: None,
        bloqueios=lambda _ws: [],
        agora=c.agora,
    )
    entrega = exportacoes.gerar(
        WS,
        [Unidade(c.alvo, "oferta")],
        finalidade=next(iter(Finalidade)),
        autor="pessoa",
    )
    assert "Ponto Sint" in entrega.arquivo  # o Lead saiu na entrega
    assert "Marcador-Sintetico" not in entrega.arquivo + repr(entrega)


# ----------------------------------------------------------------------- API


@pytest.mark.parametrize(
    "situacao",
    [
        "sem_cnpj",
        "sem_icp",
        "com_o_cnpj",
        "divergente",
        "varias_unidades",
        "nao_lido",
        "vencida",
        "confirmada",
        "corrigida",
    ],
)
def test_acao_adicional_e_a_rota_concordam_em_cada_situacao(
    tmp_path, monkeypatch, situacao
):
    atras = {"vencida": 800, "corrigida": 16}.get(
        situacao, 0
    )  # a releitura avança 15 dias
    inicio = datetime.now(UTC) - timedelta(days=atras)
    monkeypatch.setattr(
        test_qualificacao_servico,
        "relogio",
        lambda: Relogio(inicio=inicio, passo=timedelta()),
    )
    if situacao == "nao_lido":
        monkeypatch.setattr(
            test_qualificacao_servico, "Servidor", lambda **_: Servidor(**{A: None})
        )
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
        cli, "Portfolio", lambda _saida: SimpleNamespace(listar=lambda: ofertas)
    )
    paginas = {
        "com_o_cnpj": pagina(),
        "divergente": pagina(taxID=OUTRO_CNPJ),
        "corrigida": pagina(),
        "varias_unidades": SEM_CNPJ + f"<p>CNPJ {CNPJ}</p><p>CNPJ {OUTRO_CNPJ}</p>",
    }
    with ArmazenamentoSqlite.abrir(pasta_do_banco(tmp_path)) as arm:
        c = cenario(
            arm,
            pag=paginas.get(situacao, SEM_CNPJ),
            icp_antes=situacao != "sem_icp",
        )
        correr(analise_de(c))
        eid = (
            "sem-trecho"
            if situacao == "nao_lido"
            else arm.tx.execute(
                "SELECT evidence_id FROM claim_evidence WHERE workspace_id=?"
                " ORDER BY url_origem LIKE 'https://example.com%' DESC, rowid",
                (WS,),
            ).fetchone()[0]
        )
        if situacao == "corrigida":
            _corrigir_o_cnpj_do_site(c)
            reler(c, SEM_CNPJ)  # a releitura sem CNPJ não apaga a correção
            c.qualificar()  # aqui não há worker que requalifique sozinho
        alvo_id, run = c.alvo.id, c.run
    app = criar_app(
        tmp_path,
        execucao=cli.ligar_execucao_web(tmp_path),
        investigacao=cli.ligar_investigacao(tmp_path, WS),
        confirmacoes=cli.ligar_confirmacoes(tmp_path, WS),
    )
    pedido = {"alvo_id": alvo_id, "evidence_id": eid, "nome": NOME, "motivo": MOTIVO}
    with TestClient(app) as cliente:

        def ler():
            resposta = cliente.get("/api/tarefas/" + run)
            assert resposta.status_code == 200, resposta.text
            tarefa = resposta.json()
            lista = f"/api/prospeccoes/{tarefa['prospecting_run_id']}/investigacoes"
            # A lista e o detalhe mandam os mesmos campos, com e sem confirmação.
            assert tarefa in cliente.get(lista).json()["itens"]
            return tarefa["investigacao"]["qualificacao"]

        def oferecida():
            return any(
                g.get("acao_adicional") == "confirmar_site"
                for o in ler()["ofertas"]
                for g in o["gates"]
            )

        if situacao == "confirmada":
            assert cliente.post(CONFIRMACOES, json=pedido).status_code == 200
        ofereceu = oferecida()
        assert ofereceu is (situacao in ("sem_cnpj", "sem_icp"))
        resposta = cliente.post(CONFIRMACOES, json=pedido)
        if ofereceu or situacao == "confirmada":
            assert resposta.status_code == 200, resposta.text
            assert ler()["confirmacao"]["id"] == resposta.json()["id"]
            assert not oferecida()
            outro = cliente.post(CONFIRMACOES, json={**pedido, "motivo": "outro"})
            assert outro.json()["detail"]["codigo"] == "confirmacao_ja_existe"
            desfeita = cliente.post(
                f"{CONFIRMACOES}/{resposta.json()['id']}/desfazer",
                json={"nome": "a", "motivo": "b"},
            )
            assert desfeita.status_code == 200
            assert ler().get("confirmacao") is None and oferecida()
        else:
            assert resposta.status_code == 409, resposta.text
            assert resposta.json()["detail"]["codigo"] == "confirmacao_nao_permitida"
            assert ler().get("confirmacao") is None


def test_pedido_invalido_na_rota_nao_devolve_o_que_recebeu(tmp_path):
    app = criar_app(tmp_path, confirmacoes=cli.ligar_confirmacoes(tmp_path, WS))
    with TestClient(app) as cliente:
        for corpo in (
            {"alvo_id": "a", "evidence_id": "e", "nome": NOME},
            {"alvo_id": "a b", "evidence_id": "e", "nome": NOME, "motivo": MOTIVO},
            {"alvo_id": "a", "evidence_id": "e", "nome": NOME, "motivo": "  "},
            {"nome": NOME, "extra": MOTIVO},
        ):
            resposta = cliente.post(CONFIRMACOES, json=corpo)
            assert resposta.status_code == 422, resposta.text
            assert resposta.json()["detail"]["codigo"] == "pedido_invalido"
            assert "Marcador-Sintetico" not in resposta.text
        sem_banco = cliente.post(
            CONFIRMACOES + "/nao-existe/desfazer", json={"nome": "a", "motivo": "b"}
        )
        assert sem_banco.json()["detail"]["codigo"] == "confirmacao_inexistente"
