"""Proposta de cliente ideal pela web (#544), sobre o histórico guardado (#543).

A chamada à IA acontece fora de qualquer conexão, foto ou transação: lê, solta, chama e reabre.
Uma proposta por vez, sem fila. Da proposta só se grava o critério, o papel e a justificativa;
contagens, linhas, aviso e teste são refeitos a cada leitura, com o mesmo histórico e a base do
momento. Nenhum log ou erro leva valor do arquivo. Contrato: `docs/engenharia/icp-historico.md`.
"""

import threading
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from typing import Any

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.db.sqlite_historico import HistoricoSqlite
from raio_x.db.sqlite_historico_ligacao import LeituraDoHistorico
from raio_x.empresas import Alvo
from raio_x.erros import BancoOcupado
from raio_x.execucao.analise_passos import IA
from raio_x.execucao.historico_icp import HistoricoDoIcp, HistoricoLigado, atendido
from raio_x.execucao.historico_icp_modelo import RecusaDoHistorico
from raio_x.execucao.proposta_icp_modelo import (
    Aviso,
    ContagemComLinhas,
    ContagemDoCriterio,
    CriterioContado,
    CriterioDaProposta,
    EmpresaDaAmostra,
    GrupoDaValidacao,
    PropostaPedida,
    SituacaoDaProposta,
    Tentativa,
    TesteDaProposta,
    UltimaProposta,
)
from raio_x.icp_historico import (
    Avaliacao,
    Contagem,
    Grupo,
    Resultado,
    validar_versao,
)
from raio_x.icp_historico.criterios import aviso_de_amostra
from raio_x.proposta_icp_ia import (
    PropostaICP,
    ResultadoDaPropostaICP,
    avaliar_observados,
    contar_candidatos,
    propor_icp,
)

_FALHOU = "historico_falhou"


def _sem_ia() -> IA | None:
    return None


@dataclass(frozen=True, slots=True, kw_only=True)
class HistoricoComProposta(HistoricoDoIcp):
    """O serviço do histórico (#543) com a leitura e o pedido de proposta."""

    ia: Callable[[], IA | None] = _sem_ia
    _trava: threading.Lock = field(default_factory=threading.Lock)

    def ler_proposta(self, oferta: str | None) -> SituacaoDaProposta:
        with self.foto() as (arm, publicado):
            lido = self.ligado(arm, publicado, oferta)
            return self._montar(arm, lido, oferta)

    def propor(self, oferta: str | None, limite_de_tokens: int) -> PropostaPedida:
        if not 1 <= limite_de_tokens <= self.parametros.parametros.limite_de_tokens:
            raise RecusaDoHistorico("limite_invalido")
        with _falhando_fechado():
            ia = self.ia()
        if ia is None:
            raise RecusaDoHistorico("ia_indisponivel")
        if not self._trava.acquire(blocking=False):
            raise RecusaDoHistorico("proposta_em_andamento")
        try:
            return self._propor(ia, oferta, limite_de_tokens)
        finally:
            self._trava.release()

    def _propor(
        self, ia: IA, oferta: str | None, limite_de_tokens: int
    ) -> PropostaPedida:
        with self.foto() as (arm, publicado):
            lido = self.ligado(arm, publicado, oferta)
        # Daqui até a resposta da IA não há conexão, foto nem transação abertas.
        with _falhando_fechado():
            resultado = self._chamar(ia, lido, oferta, limite_de_tokens)
        if resultado.proposta is not None:
            self._gravar(lido.historico_id, resultado.proposta, ia.modelo)
        with self.foto() as (arm, publicado):
            if _historico_atual(arm, self.workspace_id) != lido.historico_id:
                raise RecusaDoHistorico("historico_mudou")
            lido_agora = self.ligado(arm, publicado, oferta)
            situacao = self._montar(arm, lido_agora, oferta)
        tentativa = Tentativa(
            resultado.codigo.value, resultado.tentativas, resultado.tokens_reservados
        )
        campos = {nome: getattr(situacao, nome) for nome in situacao.__slots__}
        return PropostaPedida(**campos, tentativa=tentativa)

    def _chamar(
        self, ia: IA, lido: HistoricoLigado, oferta: str | None, limite: int
    ) -> ResultadoDaPropostaICP:
        parametros = self.parametros.parametros
        return propor_icp(
            lido.resolvido,
            lido.observados,
            atendido=atendido,
            oferta=oferta,
            workspace_id=self.workspace_id,
            minimo_amostra=parametros.minimo_amostra,
            limite_de_tokens=limite,
            tentativas=parametros.tentativas,
            prazo=parametros.prazo_s,
            provedor=ia.provedor,
            modelo=ia.modelo,
            executar=ia.executar,
        )

    def _gravar(self, historico_id: str, proposta: PropostaICP, modelo: str) -> None:
        """Os critérios escolhidos; os de pouca amostra são recalculados na leitura."""
        criterios = [
            {
                "criterio": c.criterio,
                "papel": c.papel.value,
                "justificativa": c.justificativa,
            }
            for c in proposta.criterios
            if c.papel is not None
        ]
        with self.abrir() as arm:
            gravada = HistoricoSqlite(arm).gravar_proposta(
                self.workspace_id,
                historico_id,
                proposta.oferta,
                criado_em=self.agora().isoformat(),
                modelo=modelo,
                parametros_versao=self.parametros.versao,
                criterios=criterios,
            )
        if not gravada:
            raise RecusaDoHistorico("historico_mudou")

    # ------------------------------------------------------------------ leitura
    def _montar(
        self,
        arm: ArmazenamentoSqlite,
        lido: HistoricoLigado,
        oferta: str | None,
    ) -> SituacaoDaProposta:
        """A resposta das duas rotas, dentro da foto de `lido`. Não chama a IA."""
        repositorio = HistoricoSqlite(arm)
        historico = repositorio.ler_historico(self.workspace_id)
        if historico is None:
            raise RecusaDoHistorico("historico_inexistente")
        referencias = {x["linha"]: x["referencia"] for x in historico["linhas"]}
        parametros = self.parametros.parametros
        candidatos = contar_candidatos(
            lido.resolvido,
            lido.observados,
            atendido=atendido,
            oferta=oferta,
            workspace_id=self.workspace_id,
            minimo_amostra=parametros.minimo_amostra,
        )
        ganhos, perdidos, aviso = _tamanhos(lido, parametros.minimo_amostra)
        avaliacoes = (
            () if candidatos.contagens is None else candidatos.contagens.criterios
        )
        gravada = repositorio.ler_ultima_proposta(
            self.workspace_id, lido.historico_id, oferta
        )
        return SituacaoDaProposta(
            lido.historico_id,
            oferta,
            self.ia_configurada(),
            parametros.limite_de_tokens,
            ganhos,
            perdidos,
            aviso,
            tuple(_contado(a) for a in avaliacoes),
            candidatos.candidatos_omitidos,
            _empresas(arm, self.workspace_id, lido, referencias),
            None
            if gravada is None
            else self._ultima(lido, gravada, avaliacoes, oferta),
        )

    def _ultima(
        self,
        lido: HistoricoLigado,
        gravada: dict[str, Any],
        avaliacoes: tuple[Avaliacao, ...],
        oferta: str | None,
    ) -> UltimaProposta:
        escolhidos = gravada["criterios"]
        textos = tuple(c["criterio"] for c in escolhidos)
        minimo = self.parametros.parametros.minimo_amostra
        linhas = {
            r.alvo: r.linha for r in lido.resolvido.registros if r.oferta == oferta
        }
        refeitas = avaliar_observados(
            lido.resolvido, lido.observados, atendido, textos, oferta, minimo
        ).criterios
        criterios = [
            _criterio(a, c["papel"], c["justificativa"], linhas)
            for a, c in zip(refeitas, escolhidos, strict=True)
        ]
        criterios += [
            _criterio(a, None, None, linhas)
            for a in avaliacoes
            if a.aviso is not None and a.criterio not in textos
        ]
        validacao = validar_versao(
            lido.resolvido,
            lido.observados,
            atendido=atendido,
            obrigatorios=_do_papel(escolhidos, "obrigatorio"),
            impeditivos=_do_papel(escolhidos, "impeditivo"),
            workspace_id=self.workspace_id,
            minimo_amostra=minimo,
            topo=1,  # sem `posicoes`, o topo não muda o resultado
            oferta=oferta,
        )
        return UltimaProposta(
            gravada["criado_em"],
            gravada["modelo"],
            gravada["parametros_versao"],
            tuple(criterios),
            TesteDaProposta(
                validacao.aviso,
                _grupo(validacao.ganhos),
                _grupo(validacao.perdidos),
            ),
        )


@contextmanager
def _falhando_fechado() -> Iterator[None]:
    """Falha ao preparar ou ler a IA sai com um código, sem o conteúdo dela."""
    try:
        yield
    except (RecusaDoHistorico, BancoOcupado):
        raise
    except Exception as exc:
        raise RecusaDoHistorico(_FALHOU) from exc


def _historico_atual(arm: ArmazenamentoSqlite, workspace_id: str) -> str | None:
    historico = HistoricoSqlite(arm).ler_historico(workspace_id)
    return None if historico is None else historico["historico_id"]


def _tamanhos(lido: HistoricoLigado, minimo_amostra: int) -> tuple[int, int, Aviso]:
    """Empresas da oferta por resultado; vale também sem nenhum candidato a critério."""
    resultados = [r.resultado for r in lido.resolvido.registros]
    return (
        resultados.count(Resultado.GANHO),
        resultados.count(Resultado.PERDIDO),
        aviso_de_amostra(len(resultados), minimo_amostra),
    )


def _do_papel(escolhidos: Sequence[dict[str, str]], papel: str) -> list[str]:
    return [c["criterio"] for c in escolhidos if c["papel"] == papel]


def _contagem(contagem: Contagem) -> ContagemDoCriterio:
    return ContagemDoCriterio(
        contagem.presentes, contagem.ausentes, contagem.desconhecidos
    )


def _contado(a: Avaliacao) -> CriterioContado:
    return CriterioContado(
        a.criterio, a.aviso, _contagem(a.ganhos), _contagem(a.perdidos)
    )


def _criterio(
    a: Avaliacao,
    papel: Any,
    justificativa: str | None,
    linhas: dict[Alvo, int],
) -> CriterioDaProposta:
    def com_linhas(contagem: Contagem) -> ContagemComLinhas:
        return ContagemComLinhas(
            **asdict(_contagem(contagem)),
            linhas=tuple(sorted(linhas[alvo] for alvo in contagem.apoiadores)),
        )

    return CriterioDaProposta(
        a.criterio,
        papel,
        justificativa,
        a.aviso,
        com_linhas(a.ganhos),
        com_linhas(a.perdidos),
    )


def _grupo(grupo: Grupo) -> GrupoDaValidacao:
    return GrupoDaValidacao(grupo.total, grupo.passam, grupo.barrados, grupo.sem_dado)


def _empresas(
    arm: ArmazenamentoSqlite,
    workspace_id: str,
    lido: HistoricoLigado,
    referencias: dict[int, str],
) -> tuple[EmpresaDaAmostra, ...]:
    """Uma entrada por empresa da amostra; `company_id` só quando ela está na base."""
    registros = sorted(lido.resolvido.registros, key=lambda r: r.linha)
    donas = LeituraDoHistorico(arm, workspace_id).empresas_das_unidades(
        [r.alvo.id for r in registros if r.alvo.tipo == "establishment"]
    )
    return tuple(
        EmpresaDaAmostra(
            r.linha,
            r.resultado.value,
            referencias[r.linha],
            r.alvo.id if r.alvo.tipo == "company" else donas.get(r.alvo.id),
        )
        for r in registros
    )
