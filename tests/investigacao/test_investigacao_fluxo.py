"""O leitor, o objetivo e os limites dentro do orquestrador durável, sobre SQLite (#350)."""

import json
from typing import Any

import httpx
import pytest
from captura_sintetica import DOMINIO, RUN, WS, Cenario, cenario
from site_conector import CNPJ, CNPJ_OUTRO, SITE, formatado
from transporte_falso import FluxoLento

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.erros import ErroPersistencia
from raio_x.execucao.investigacao_limites import LimitesDaInvestigacao
from raio_x.execucao.investigacao_objetivo import OBJETIVO, CnpjConfirmadoNoSite
from raio_x.orquestracao import Dimensoes
from raio_x.orquestracao.orquestrador import Retrato
from raio_x.pistas import Node


def investigar(c: Cenario, cnpj: str | None = CNPJ, **leitor: Any) -> Retrato:
    sugestao = LimitesDaInvestigacao.ler().sugestao(1, ia_com_teto_de_saida=False)
    limites = Dimensoes(ms=1, **sugestao.como_dict())
    c.duravel.criar_run(RUN)
    com_captura = c.leitor(**leitor)
    orquestrador = c.duravel.orquestrador(
        RUN,
        [com_captura],
        orcamento=c.duravel.livro(RUN, limites),
        objetivo=OBJETIVO,
        estimador=com_captura,
        medidor=com_captura,
        extrator=CnpjConfirmadoNoSite([DOMINIO], cnpj),
    )
    return orquestrador.executar([Node("dominio", DOMINIO)])


def codigo_da_parada(c: Cenario) -> str:
    (carga,) = c.duravel.paradas(RUN)
    return str(carga["codigo"])


def test_o_cnpj_do_candidato_atinge_a_meta_e_o_gasto_e_o_medido(
    arm: ArmazenamentoSqlite,
) -> None:
    c = cenario(arm)
    retrato = investigar(c)
    assert codigo_da_parada(c) == "meta_atingida"
    assert c.duravel.estado(RUN) == "concluida"
    assert retrato.gasto.acoes == 1
    assert 0 < retrato.gasto.bytes < 10 * 1024**2
    assert (retrato.gasto.ms, retrato.gasto.tokens) == (0, 0)
    assert len(c.snapshots()) == 5


def test_outro_cnpj_para_sem_atingir_a_meta_e_sem_reprovar(
    arm: ArmazenamentoSqlite,
) -> None:
    c = cenario(arm)
    retrato = investigar(c, CNPJ_OUTRO)
    assert codigo_da_parada(c) == "sem_pistas"
    assert c.duravel.estado(RUN) == "concluida"
    assert not retrato.reprovado
    assert len(c.snapshots()) == 5


def test_corpo_acima_do_teto_nao_fecha_o_orcamento(arm: ArmazenamentoSqlite) -> None:
    c = cenario(arm)
    pedaco = b"a" * (3 * 1024**2)
    corpo = FluxoLento(c.site.relogio, [pedaco] * 5)
    c.site.servidor.rotas = {
        f"{SITE}/": lambda _: httpx.Response(
            200, headers={"content-type": "text/html"}, stream=corpo
        )
    }
    retrato = investigar(c)
    assert retrato.violacoes == ()
    assert codigo_da_parada(c) == "sem_pistas"
    livro = c.duravel.livro("outra", Dimensoes(acoes=8, bytes=10 * 1024**2, ms=1))
    assert not livro.fechado


def test_nenhum_evento_traz_o_site_nem_o_cnpj(arm: ArmazenamentoSqlite) -> None:
    c = cenario(arm)
    investigar(c)
    eventos = json.dumps(c.duravel.eventos_da_run(RUN), ensure_ascii=False)
    assert "orquestracao_parada" in eventos
    for marca in (DOMINIO, "https://", CNPJ, formatado(CNPJ), "Clínica"):
        assert marca not in eventos


def test_falha_de_gravacao_fica_como_erro_e_preserva_o_que_ja_foi_lido(
    arm: ArmazenamentoSqlite,
) -> None:
    c = cenario(arm)

    class Falha:
        def __getattr__(self, nome: str) -> Any:
            return getattr(c.observacoes, nome)

        def registrar_snapshot(self, *args: Any, **kwargs: Any) -> Any:
            if c.snapshots():
                raise ErroPersistencia("disco cheio")
            return c.observacoes.registrar_snapshot(*args, **kwargs)

    with pytest.raises(ErroPersistencia):
        investigar(c, observacoes=Falha())
    assert codigo_da_parada(c) == "erro"
    assert c.duravel.estado(RUN) == "falhou"
    assert [s["url"] for s in c.snapshots(WS)] == [f"{SITE}/"]
    assert len(c.ocorrencias()) == 1


def test_candidato_sem_cnpj_aceita_o_unico_declarado(arm: ArmazenamentoSqlite) -> None:
    c = cenario(arm)
    investigar(c, None)
    assert codigo_da_parada(c) == "meta_atingida"
