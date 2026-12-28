"""Gravação, ligação com empresas e teste por versão do histórico de ganhos e perdidos (#543).

A ligação de cada linha a uma empresa é refeita a cada leitura, numa foto só do banco
(`ExecucaoSqlite.leitura`), e nunca é gravada; o número de consultas não depende do número de
linhas. Só as três tabelas do histórico são escritas. Nenhum log ou erro leva valor do arquivo.
Contrato: `docs/engenharia/icp-historico.md`.
"""

import json
import logging
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Protocol
from uuid import uuid4

from raio_x.catalogo import ErroCatalogo, Estabelecimento, VersaoCatalogo
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.db.sqlite_historico import HistoricoSqlite
from raio_x.db.sqlite_historico_ligacao import LeituraDoHistorico
from raio_x.empresas import Alvo
from raio_x.erros import ErroSift
from raio_x.evidencias import (
    EstadoClaim,
    Natureza,
    ServicoEvidencias,
    SituacaoPorPolitica,
)
from raio_x.execucao import criterios_icp
from raio_x.execucao.analise_modelo import Passo
from raio_x.execucao.eventos import agora_utc
from raio_x.execucao.historico_icp_modelo import (
    DescarteAgrupado,
    GrupoDoTeste,
    HistoricoGuardado,
    MotivoSemRanking,
    OfertaDoHistorico,
    ParametrosDaTela,
    RankingDoTeste,
    RecusaDoHistorico,
    SituacaoDoHistorico,
    TesteDoHistorico,
)
from raio_x.frescor import FrescorRecusado, PoliticaFrescor
from raio_x.icp_historico import (
    Descarte,
    ErroHistorico,
    Grupo,
    Historico,
    Linha,
    ParametrosIniciais,
    Planilha,
    Referencia,
    Resultado,
    Validacao,
    ler_csv_historico,
    ler_parametros,
    resolver_historico,
    validar_versao,
)
from raio_x.icp_historico.criterios import aviso_de_amostra
from raio_x.observabilidade import NOME_LOGGER
from raio_x.ranking.servico import HistoricoDeRankings

_LOG = logging.getLogger(f"{NOME_LOGGER}.historico")
_ICP = "icp"
_VERSAO_MAXIMA = 2**63 - 1
_DO_CATALOGO = "catalogo:"
_CAMPOS_DO_CATALOGO = ("uf", "municipio_codigo", "cnae_principal")
_TIPO = "tipo_negocio"
_CNPJ = re.compile(r"[0-9]{14}")
_LINHAS_POR_CODIGO = 50
_SEM_VALOR: Mapping[str, None] = dict.fromkeys(
    ("referencia_tipo", "referencia", "resultado", "oferta", "data")
)


class OfertaDoPortfolio(Protocol):
    @property
    def oferta_id(self) -> str: ...

    @property
    def nome(self) -> str: ...


@dataclass(frozen=True, slots=True)
class HistoricoLigado:
    """As linhas de uma oferta ligadas às empresas e o que se sabe de cada uma."""

    historico_id: str
    resolvido: Historico
    """Só as linhas da oferta pedida; `total` é o número delas."""
    observados: Mapping[Alvo, Mapping[str, tuple[str, ...]]]
    """Por empresa e campo; `()` é sem dado."""
    versao_catalogo: str | None


@dataclass(frozen=True, slots=True)
class _Ligacao:
    vinculos: Mapping[Referencia, tuple[Alvo, ...]]
    cnpjs: Mapping[Alvo, str]
    """CNPJ das unidades ligadas, para buscar no catálogo o que falta na base."""
    do_catalogo: Mapping[str, Estabelecimento]
    so_do_catalogo: frozenset[Alvo]


def _sem_escrita(_politica: str) -> bool:
    raise ErroSift("A leitura do histórico não grava Evidence.")


def _linhas_a_guardar(planilha: Planilha) -> list[Mapping[str, Any]]:
    aceitas: list[dict[str, Any]] = [
        {
            "linha": r.linha,
            "referencia_tipo": r.referencia.tipo,
            "referencia": r.referencia.valor,
            "resultado": r.resultado.value,
            "oferta": r.oferta,
            "data": None if r.data is None else r.data.isoformat(),
            "codigo": None,
        }
        for r in planilha.registros
    ]
    recusadas: list[dict[str, Any]] = [
        {**_SEM_VALOR, "linha": d.linha, "codigo": d.codigo} for d in planilha.descartes
    ]
    return sorted([*aceitas, *recusadas], key=lambda x: int(x["linha"]))


def _planilha(workspace_id: str, linhas: Sequence[Mapping[str, Any]]) -> Planilha:
    """A leitura do arquivo como foi guardada."""
    registros: list[Linha] = []
    descartes: list[Descarte] = []
    for x in linhas:
        if x["codigo"] is not None:
            descartes.append(Descarte(x["linha"], x["codigo"]))
            continue
        referencia = Referencia(workspace_id, x["referencia_tipo"], x["referencia"])
        resultado = Resultado(x["resultado"])
        data = None if x["data"] is None else date.fromisoformat(x["data"])
        registros.append(
            Linha(x["linha"], referencia, resultado, None, x["oferta"], data)
        )
    return Planilha(workspace_id, tuple(registros), tuple(descartes), len(linhas))


def _alvos_dos_dominios(
    leitura: LeituraDoHistorico,
    dominios: set[str],
    de_plataforma: Callable[[str], bool],
) -> dict[str, tuple[tuple[Alvo, str | None], ...]]:
    """(alvo, CNPJ) de cada domínio: as unidades da empresa dona ou, sem unidade, ela."""
    proprios = {d for d in dominios if not de_plataforma(f"https://{d}/")}
    if not proprios:
        return {}
    donos = leitura.donos_dos_dominios(de_plataforma)
    unidades = leitura.unidades_das_empresas(
        {c for d in proprios for c in donos.get(d, ())}
    )
    achados: dict[str, tuple[tuple[Alvo, str | None], ...]] = {}
    for dominio in proprios:
        alvos: list[tuple[Alvo, str | None]] = []
        for company_id in donos.get(dominio, ()):
            dela = [
                (Alvo("establishment", e), cnpj) for e, cnpj in unidades[company_id]
            ]
            alvos += dela or [(Alvo("company", company_id), None)]
        achados[dominio] = tuple(alvos)
    return achados


def _no_catalogo(
    publicado: VersaoCatalogo | None, cnpjs: Iterable[str | None]
) -> dict[str, Estabelecimento]:
    if publicado is None:
        return {}
    return publicado.por_cnpjs(sorted({c for c in cnpjs if c and _CNPJ.fullmatch(c)}))


def _ligar(
    leitura: LeituraDoHistorico,
    publicado: VersaoCatalogo | None,
    referencias: Collection[Referencia],
    de_plataforma: Callable[[str], bool],
) -> _Ligacao:
    cnpjs = {r.valor for r in referencias if r.tipo == "cnpj"}
    da_base = leitura.unidades_por_cnpj(cnpjs)
    dos_dominios = _alvos_dos_dominios(
        leitura, {r.valor for r in referencias if r.tipo == "dominio"}, de_plataforma
    )
    das_unidades = [c for pares in dos_dominios.values() for _, c in pares]
    do_catalogo = _no_catalogo(publicado, [*cnpjs, *das_unidades])
    vinculos: dict[Referencia, tuple[Alvo, ...]] = {}
    cnpj_dos_alvos: dict[Alvo, str] = {}
    so_do_catalogo: set[Alvo] = set()
    for ref in referencias:
        pares: tuple[tuple[Alvo, str | None], ...] = ()
        if ref.tipo == "dominio":
            pares = dos_dominios.get(ref.valor, ())
        elif ref.valor in da_base:
            pares = ((Alvo("establishment", da_base[ref.valor]), ref.valor),)
        elif ref.valor in do_catalogo:
            alvo = Alvo("establishment", _DO_CATALOGO + ref.valor)
            so_do_catalogo.add(alvo)
            pares = ((alvo, ref.valor),)
        vinculos[ref] = tuple(alvo for alvo, _ in pares)
        cnpj_dos_alvos.update((a, c) for a, c in pares if c is not None)
    return _Ligacao(vinculos, cnpj_dos_alvos, do_catalogo, frozenset(so_do_catalogo))


def _da_base(
    situacoes: Sequence[SituacaoPorPolitica], instante: datetime
) -> tuple[str, ...] | None:
    """A regra dos gates: `()` no conflito, `None` sem fato observado dentro do prazo."""
    if any(s.estado is EstadoClaim.CONFLITANTE for s in situacoes):
        return ()
    valores = {
        s.valor_vigente
        for s in situacoes
        if s.estado is EstadoClaim.OBSERVADO
        and s.claim.natureza is Natureza.FATO
        and s.vence_em is not None
        and instante <= s.vence_em
    }
    return tuple(sorted(valores)) or None


def _completar(
    alvo: Alvo, campo: str, da_base: tuple[str, ...] | None, ligacao: _Ligacao
) -> tuple[str, ...]:
    """Sem valor na base, estado, município e atividade principal vêm do catálogo."""
    if da_base is not None:
        return da_base
    achado = ligacao.do_catalogo.get(ligacao.cnpjs.get(alvo, ""))
    if achado is None or campo not in _CAMPOS_DO_CATALOGO:
        return ()
    valor = str(getattr(achado, campo)).strip()
    return (valor,) if valor else ()


def atendido(criterio_id: str, observados: Collection[str]) -> bool | None:
    """A regra dos gates: o tipo de negócio vem da pesquisa, e `presente` pede um Claim."""
    criterio = criterios_icp.ler(criterio_id)
    if criterio is None or (
        criterio.campo == _TIPO and criterio.operador is criterios_icp.Operador.PRESENTE
    ):
        return None
    return criterios_icp.avaliar(criterio, observados)


def _ofertas(
    planilha: Planilha, resolvido: Historico, minimo_amostra: int
) -> tuple[OfertaDoHistorico, ...]:
    """Toda oferta do arquivo, também a que não ligou nenhuma linha."""
    contadas: dict[str | None, Counter[Resultado]] = {
        r.oferta: Counter() for r in planilha.registros
    }
    for registro in resolvido.registros:
        contadas[registro.oferta][registro.resultado] += 1
    em_ordem = sorted(contadas.items(), key=lambda x: (x[0] is not None, x[0] or ""))
    return tuple(
        OfertaDoHistorico(
            oferta,
            contagem[Resultado.GANHO],
            contagem[Resultado.PERDIDO],
            aviso_de_amostra(contagem.total(), minimo_amostra),
        )
        for oferta, contagem in em_ordem
    )


def _agrupar(descartes: Iterable[Descarte]) -> tuple[DescarteAgrupado, ...]:
    linhas: dict[str, list[int]] = defaultdict(list)
    for d in descartes:
        linhas[d.codigo].append(d.linha)
    return tuple(
        DescarteAgrupado(
            codigo, len(numeros), tuple(sorted(numeros)[:_LINHAS_POR_CODIGO])
        )
        for codigo, numeros in sorted(linhas.items())
    )


def _grupo(g: Grupo) -> GrupoDoTeste:
    return GrupoDoTeste(
        g.total, g.passam, g.barrados, g.sem_dado, g.com_posicao, g.no_topo
    )


def _versao_do_icp(
    arm: ArmazenamentoSqlite, workspace_id: str, versao: int
) -> tuple[str, Mapping[str, Any]]:
    """O ICP ativo é o da tela de estratégia; a versão pode ser um rascunho dele."""
    ativacoes = arm.qualificacoes.listar_ativacoes(workspace_id, _ICP)
    icp_id = ativacoes[-1]["id"] if ativacoes else _ICP
    linha = None
    if 1 <= versao <= _VERSAO_MAXIMA:
        linha = arm.qualificacoes.obter_versao(workspace_id, _ICP, icp_id, versao)
    if linha is None:
        raise RecusaDoHistorico("versao_inexistente")
    return icp_id, linha


@dataclass(frozen=True, slots=True, kw_only=True)
class HistoricoDoIcp:
    """O histórico de um Workspace. Abre o banco e o catálogo a cada operação."""

    workspace_id: str
    abrir: Callable[[], AbstractContextManager[ArmazenamentoSqlite]]
    de_plataforma: Callable[[str], bool]
    ofertas: Callable[[], Iterable[OfertaDoPortfolio]]
    catalogo: Callable[[], VersaoCatalogo] | None = None
    ia_configurada: Callable[[], bool] = lambda: False
    parametros: ParametrosIniciais = field(default_factory=ler_parametros)
    validar: Callable[..., Validacao] = validar_versao
    politica: PoliticaFrescor = field(default_factory=PoliticaFrescor.ler)
    agora: Callable[[], datetime] = agora_utc
    novo_id: Callable[[], str] = lambda: uuid4().hex

    # ------------------------------------------------------------------ operações
    def ler(self) -> SituacaoDoHistorico:
        with self.foto() as (arm, publicado):
            return self._situacao(arm, publicado)

    def enviar(self, conteudo: bytes, substitui: str | None) -> SituacaoDoHistorico:
        try:
            planilha = ler_csv_historico(self.workspace_id, conteudo)
        except ErroHistorico as erro:
            raise RecusaDoHistorico(erro.codigo, erro.linha) from None
        if planilha.total > self.parametros.parametros.maximo_de_linhas:
            raise RecusaDoHistorico("historico_grande")
        # O catálogo abre antes de gravar: sem ele, o envio não muda nada.
        with self.abrir() as arm, self._catalogo() as publicado:
            gravado = HistoricoSqlite(arm).gravar_historico(
                self.workspace_id,
                self.novo_id(),
                self.agora().isoformat(),
                _linhas_a_guardar(planilha),
                substitui=substitui,
            )
            if not gravado:
                raise RecusaDoHistorico("historico_ja_existe")
            with arm.execucao.leitura():
                return self._situacao(arm, publicado)

    def remover(self, historico_id: str) -> None:
        with self.abrir() as arm:
            removido = HistoricoSqlite(arm).remover_historico(
                self.workspace_id, historico_id
            )
        if not removido:
            raise RecusaDoHistorico("historico_inexistente")

    def testar(self, versao: int, oferta: str | None) -> TesteDoHistorico:
        with self.foto() as (arm, publicado):
            return self._testar(arm, publicado, versao, oferta)

    # ------------------------------------------------------------------ leitura
    @contextmanager
    def foto(self) -> Iterator[tuple[ArmazenamentoSqlite, VersaoCatalogo | None]]:
        """O banco numa foto só de leitura e o catálogo publicado, `None` sem catálogo."""
        with (
            self.abrir() as arm,
            self._catalogo() as publicado,
            arm.execucao.leitura(),
        ):
            yield arm, publicado

    def ligado(
        self,
        arm: ArmazenamentoSqlite,
        publicado: VersaoCatalogo | None,
        oferta: str | None,
        campos: Collection[str] = criterios_icp.CAMPOS,
    ) -> HistoricoLigado:
        """As linhas da oferta como o `testar` as vê; `None` são as sem oferta.

        Chame dentro de `foto`. Recusa com `historico_inexistente` e `oferta_inexistente`.
        """
        return self._ligar_oferta(arm, publicado, self._lido(arm), oferta, campos)

    def _lido(self, arm: ArmazenamentoSqlite) -> Mapping[str, Any]:
        lido = HistoricoSqlite(arm).ler_historico(self.workspace_id)
        if lido is None:
            raise RecusaDoHistorico("historico_inexistente")
        return lido

    def _ligar_oferta(
        self,
        arm: ArmazenamentoSqlite,
        publicado: VersaoCatalogo | None,
        lido: Mapping[str, Any],
        oferta: str | None,
        campos: Collection[str],
    ) -> HistoricoLigado:
        ws = self.workspace_id
        registros = _planilha(ws, lido["linhas"]).registros
        da_oferta = tuple(r for r in registros if r.oferta == oferta)
        if not da_oferta:
            raise RecusaDoHistorico("oferta_inexistente")
        leitura = LeituraDoHistorico(arm, ws)
        referencias = {r.referencia for r in da_oferta}
        ligacao = _ligar(leitura, publicado, referencias, self.de_plataforma)
        # As linhas recusadas pelo leitor não têm oferta guardada e ficam de fora.
        resolvido = resolver_historico(
            Planilha(ws, da_oferta, (), len(da_oferta)), ligacao.vinculos
        )
        alvos = [r.alvo for r in resolvido.registros]
        return HistoricoLigado(
            lido["historico_id"],
            resolvido,
            self._observados(leitura, ligacao, alvos, campos),
            None if publicado is None else publicado.versao,
        )

    @contextmanager
    def _catalogo(self) -> Iterator[VersaoCatalogo | None]:
        if self.catalogo is None:
            yield None
            return
        try:
            with self.catalogo() as publicado:
                yield publicado
        except (ErroCatalogo, OSError) as erro:
            _LOG.warning(
                "historico_catalogo_indisponivel",
                extra={"tipo_erro": type(erro).__name__},
            )
            raise RecusaDoHistorico("fonte_indisponivel") from None

    def _situacao(
        self, arm: ArmazenamentoSqlite, publicado: VersaoCatalogo | None
    ) -> SituacaoDoHistorico:
        p = self.parametros.parametros
        parametros = ParametrosDaTela(
            self.parametros.versao,
            self.parametros.hipotese,
            p.minimo_amostra,
            p.topo,
            p.maximo_de_linhas,
            p.limite_de_tokens,
        )
        lido = HistoricoSqlite(arm).ler_historico(self.workspace_id)
        guardado = None
        if lido is not None:
            planilha = _planilha(self.workspace_id, lido["linhas"])
            ligacao = _ligar(
                LeituraDoHistorico(arm, self.workspace_id),
                publicado,
                {r.referencia for r in planilha.registros},
                self.de_plataforma,
            )
            resolvido = resolver_historico(planilha, ligacao.vinculos)
            guardado = HistoricoGuardado(
                lido["historico_id"],
                lido["criado_em"],
                resolvido.total,
                len(resolvido.registros),
                _ofertas(planilha, resolvido, p.minimo_amostra),
                _agrupar(resolvido.descartes),
            )
        return SituacaoDoHistorico(
            guardado, parametros, self.catalogo is not None, self.ia_configurada()
        )

    # ------------------------------------------------------------------ teste
    def _testar(
        self,
        arm: ArmazenamentoSqlite,
        publicado: VersaoCatalogo | None,
        versao: int,
        oferta: str | None,
    ) -> TesteDoHistorico:
        ws, p = self.workspace_id, self.parametros.parametros
        # O histórico é conferido antes da versão, e as linhas são lidas uma vez só.
        lido = self._lido(arm)
        icp_id, icp = _versao_do_icp(arm, ws, versao)
        obrigatorios = json.loads(icp["obrigatorios"])
        impeditivos = json.loads(icp["impeditivos"])
        campos = {c.partition(":")[0] for c in (*obrigatorios, *impeditivos)}
        ligado = self._ligar_oferta(
            arm, publicado, lido, oferta, campos & criterios_icp.CAMPOS
        )
        ranking, motivo, posicoes = self._posicoes(arm, oferta, (icp_id, versao))
        validacao = self.validar(
            ligado.resolvido,
            ligado.observados,
            atendido=atendido,
            obrigatorios=obrigatorios,
            impeditivos=impeditivos,
            workspace_id=ws,
            minimo_amostra=p.minimo_amostra,
            topo=p.topo,
            posicoes=posicoes,
            oferta=oferta,
        )
        return TesteDoHistorico(
            ligado.historico_id,
            oferta,
            versao,
            self.parametros.versao,
            ligado.versao_catalogo,
            ranking,
            motivo,
            p.topo,
            validacao.aviso,
            _grupo(validacao.ganhos),
            _grupo(validacao.perdidos),
        )

    def _observados(
        self,
        leitura: LeituraDoHistorico,
        ligacao: _Ligacao,
        alvos: Sequence[Alvo],
        campos: Collection[str],
    ) -> dict[Alvo, dict[str, tuple[str, ...]]]:
        """O valor de cada campo pedido pelo critério, para cada empresa ligada."""
        da_base = [a for a in alvos if a not in ligacao.so_do_catalogo]
        valores = self._dos_claims(leitura, da_base, set(campos) - {_TIPO})
        if _TIPO in campos:
            tipos = leitura.tipos_de_negocio(
                Passo.PREPARAR.value, [(a.tipo, a.id) for a in da_base]
            )
            for alvo in da_base:
                if tipo := tipos.get((alvo.tipo, alvo.id)):
                    valores[alvo][_TIPO] = (tipo,)
        return {
            alvo: {
                campo: _completar(
                    alvo, campo, valores.get(alvo, {}).get(campo), ligacao
                )
                for campo in campos
            }
            for alvo in alvos
        }

    def _dos_claims(
        self,
        leitura: LeituraDoHistorico,
        alvos: Sequence[Alvo],
        campos: Collection[str],
    ) -> dict[Alvo, dict[str, tuple[str, ...] | None]]:
        leitura.adiantar_claims([(a.tipo, a.id) for a in alvos])
        instante = self.agora()
        servico = ServicoEvidencias(
            leitura.evidencias,
            leitura.observacoes,
            fonte_restrita=_sem_escrita,
            agora=lambda: instante,
        )
        valores: dict[Alvo, dict[str, tuple[str, ...] | None]] = {}
        for alvo in alvos:
            situacoes: dict[str, list[SituacaoPorPolitica]] = defaultdict(list)
            claims = leitura.evidencias.listar_claims_do_alvo(
                self.workspace_id, alvo.tipo, alvo.id
            )
            for claim in claims:
                if claim["campo"] not in campos:
                    continue
                situacao = self._situacao_do_claim(servico, claim["claim_id"])
                if situacao is not None:
                    situacoes[claim["campo"]].append(situacao)
            valores[alvo] = {
                campo: _da_base(achadas, instante)
                for campo, achadas in situacoes.items()
            }
        return valores

    def _situacao_do_claim(
        self, servico: ServicoEvidencias, claim_id: str
    ) -> SituacaoPorPolitica | None:
        try:
            return servico.situacao_por_politica(
                self.workspace_id, claim_id, politica=self.politica
            )
        except FrescorRecusado:
            return None  # fonte sem prazo conhecido: não vale como fato

    # ------------------------------------------------------------------ ranking
    def _posicoes(
        self,
        arm: ArmazenamentoSqlite,
        oferta: str | None,
        icp: tuple[str, int],
    ) -> tuple[RankingDoTeste | None, MotivoSemRanking | None, dict[Alvo, int] | None]:
        """As posições do ranking vigente da oferta, se ele usou esta versão do ICP."""
        if oferta is None:
            return None, "sem_oferta", None
        ids = [o.oferta_id for o in self.ofertas() if oferta in (o.oferta_id, o.nome)]
        if len(ids) != 1:
            return None, "oferta_fora_do_portfolio", None
        historico = HistoricoDeRankings(arm.rankings, agora=self.agora)
        vigente = historico.vigente(self.workspace_id, ids[0])
        if vigente is None or vigente.resultado.icp is None:
            return None, "sem_ranking", None
        usado = vigente.resultado.icp
        if (usado.icp_id, usado.versao) != icp:
            return None, "ranking_de_outra_versao", None
        ranking = RankingDoTeste(
            vigente.ranking_id,
            vigente.criado_em.isoformat(),
            vigente.resultado.politica.versao,
        )
        posicoes = {c.unidade.alvo: c.posicao for c in vigente.resultado.ordem}
        return ranking, None, posicoes
