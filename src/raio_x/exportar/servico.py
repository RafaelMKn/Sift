"""Prévia e geração da entrega de uma lista (#331).

As duas passam pela mesma avaliação, feita no instante do pedido, com a leitura em lote da
qualificação (#471). A geração avalia fora da transação de escrita (#509). Dentro dela ficam a
gravação e a releitura do que pode impedir a saída: os bloqueios ativos, os contatos e domínios de
quem vai sair e quem ainda está na lista. Se os bloqueios ou os contatos mudaram, ela avalia de
novo. O arquivo só é devolvido depois de confirmado. O registro guarda códigos, `claim_id` e
versão, nunca o valor de um contato. O texto livre que pareça trazer endereço fica de fora pela
mesma função do dossiê (#459).
"""

import csv
import io
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Protocol
from uuid import uuid4

from raio_x.empresas import Alvo, validar_workspace
from raio_x.erros import BancoOcupado
from raio_x.exportar.armazenamento import ArmazenamentoExportacoes, LeitorDeEmpresas
from raio_x.exportar.atribuicao import creditos, fontes_do_nome
from raio_x.exportar.endereco import parece_endereco
from raio_x.exportar.fila import sanitizar
from raio_x.exportar.modelo import (
    COLUNAS_DA_ENTREGA,
    DIREITOS,
    VERSAO_DAS_COLUNAS,
    Campo,
    CodigoDeRecusa,
    Colocacao,
    Entrega,
    ExportacaoRecusada,
    Finalidade,
    Membro,
    MotivoDeExclusao,
    MotivoDoCampo,
    Previa,
    Unidade,
)
from raio_x.exportar.texto import Contatos, legivel
from raio_x.frescor import FrescorRecusado
from raio_x.listas.bloqueio import (
    Bloqueio,
    ContatosDoAlvo,
    TipoDeBloqueio,
    tipos_bloqueados,
)
from raio_x.listas.erros import ListaRecusada
from raio_x.listas.normalizacao import (
    normalizar_dominio,
    normalizar_email,
    normalizar_telefone,
)
from raio_x.mascara_cpf import mascarar_cpf_no_nome

if TYPE_CHECKING:
    from raio_x.evidencias import ServicoEvidencias
    from raio_x.evidencias.tipos import EvidenciaDoClaim
    from raio_x.frescor import PoliticaFrescor
    from raio_x.oportunidades.servico import AnaliseGravada
    from raio_x.qualificacao import Qualification

# Leads por pedido. Com 2.000 a geração passa de 10 s; o teto é o que cabe no tempo (#509).
LIMITE = 500
# Avaliações por geração antes de desistir, quando bloqueios ou contatos mudam sem parar.
_TENTATIVAS = 3
_SEPARADOR = " | "
_NORMALIZAR = {"telefone": normalizar_telefone, "email": normalizar_email}


class ArmazenamentoDaGeracao(ArmazenamentoExportacoes, Protocol):
    """O que a geração relê na transação de escrita, antes de gravar."""

    def escopos_na_lista(
        self, workspace_id: str, list_id: str
    ) -> dict[tuple[str, str], list[str]]:
        """Por alvo que está na lista agora, os escopos dele nela."""
        ...

    def contatos_dos_alvos(
        self,
        workspace_id: str,
        alvos: Sequence[tuple[str, str]],
        de_plataforma: Callable[[str], bool],
    ) -> Mapping[str, Sequence[Mapping[str, Any]]]:
        """Os contatos e domínios pelos quais o bloqueio de cada alvo é conferido."""
        ...


class LeitorDeEmpresasEmLote(LeitorDeEmpresas, Protocol):
    """A avaliação lê as Companies de todos os alvos de uma vez (#509)."""

    def ler_dos_alvos(
        self,
        workspace_id: str,
        alvos: Sequence[tuple[str, str]],
        campos: Sequence[str],
    ) -> Mapping[str, Sequence[Mapping[str, Any]]]:
        """Companies, unidades, apelidos e leituras dos alvos e das donas das unidades."""
        ...


@dataclass(frozen=True, slots=True)
class _Situacao:
    """O Claim no instante do pedido. `vale`: observado e dentro do prazo."""

    campo: str
    original: str = field(repr=False)
    vigente: str = field(repr=False)
    vale: bool = False
    evidencias: "tuple[EvidenciaDoClaim, ...]" = field(default=(), repr=False)


@dataclass(frozen=True, slots=True)
class _Identidade:
    company_id: str
    nome: str
    cnpj: str | None
    dominios: tuple[str, ...]
    fontes_do_nome: frozenset[str]
    estabelecimentos: tuple[str, ...]
    # Os das unidades e os lidos em páginas. Só servem para comparar.
    enderecos: tuple[str | None, ...] = field(repr=False)


def _normalizado(normalizar: Callable[[object], str], valor: object) -> str | None:
    try:
        return normalizar(valor)
    except ListaRecusada:
        return None


# Campos cujo trecho pode sair nas colunas `evidencia` e `fonte`. Campo novo fica fora.
_CAMPOS_DE_EVIDENCIA = frozenset(
    {
        "cnpj",
        "situacao_cadastral",
        "cnae_principal",
        "uf",
        "municipio_codigo",
        "municipio_nome",
        "canal_de_atendimento",
        "meio_de_pagamento",
        "planos_publicados",
    }
)
# Lidos do site e que nem o texto livre pode repetir (#293).
_CAMPOS_VEDADOS = ("endereco", "descricao_institucional", "perfil_social")


def _corrido(texto: str) -> str:
    return " ".join(legivel(texto).split()).casefold()


@dataclass(frozen=True, slots=True)
class ResumoDaExportacao:
    """Uma linha do histórico: só o que a exportação contou, sem Leads e sem valores."""

    export_id: str
    finalidade: Finalidade
    criado_em: datetime
    criado_por: str
    versao_das_colunas: int
    incluidos: int
    excluidos: int
    campos_omitidos: int

    @classmethod
    def de(cls, entrega: Entrega) -> "ResumoDaExportacao":
        previa = entrega.previa
        return cls(
            entrega.export_id,
            entrega.finalidade,
            entrega.criado_em,
            entrega.criado_por,
            VERSAO_DAS_COLUNAS,
            len(previa.incluidos),
            len(previa.excluidos),
            previa.campos_omitidos,
        )


def celulas_do_arquivo(membro: Membro) -> dict[str, str]:
    """As células de um Lead como saem no CSV, na ordem das colunas."""
    return {
        coluna: sanitizar(membro.celulas.get(coluna, ""))
        for coluna in COLUNAS_DA_ENTREGA
    }


class _Lead:
    """Junta as células e o registro de um Lead que passou."""

    def __init__(
        self,
        contatos: Contatos,
        vedados: Collection[str],
        enderecos: Collection[str],
    ) -> None:
        self.contatos = contatos
        self.enderecos = tuple(enderecos)
        self.vedados = {_corrido(v) for v in vedados if _corrido(v)}
        self.celulas: dict[str, str] = {}
        self.campos: list[Campo] = []
        # Por coluna, as fontes de onde o valor veio. Só a coluna que sai é creditada.
        self.fontes: dict[str, set[str]] = {}

    def creditar(self, coluna: str, fontes: Iterable[str]) -> None:
        self.fontes.setdefault(coluna, set()).update(fontes)

    def texto(
        self, coluna: str, valor: str | None, *, do_sistema: str = "", **origem: Any
    ) -> None:
        """Texto livre: sai mascarado, sem contato que não foi liberado e sem endereço.

        `do_sistema` é o que o próprio Sift gravou, como o horário: entra depois, sem filtro.
        """
        if not valor:
            return
        if self.contatos.em(valor):
            self.omitir(coluna, MotivoDoCampo.CONTATO_NO_TEXTO, **origem)
            return
        vedado = any(v in _corrido(valor) for v in self.vedados)
        if vedado or parece_endereco(
            valor, self.enderecos, nome_de_empresa=coluna == "nome"
        ):
            self.omitir(coluna, MotivoDoCampo.DADO_VEDADO_NO_TEXTO, **origem)
            return
        self.celulas[coluna] = mascarar_cpf_no_nome(valor) + do_sistema
        self.campos.append(Campo(coluna, **origem))

    def valor(self, coluna: str, valor: str | None, **origem: Any) -> None:
        if valor:
            self.celulas[coluna] = valor
            self.campos.append(Campo(coluna, **origem))

    def omitir(self, coluna: str, motivo: MotivoDoCampo, **origem: Any) -> None:
        self.campos.append(Campo(coluna, motivo=motivo, **origem))


class Exportacoes:
    """Entregas de um banco. Qualificação, análise, ranking e bloqueios vêm de quem chama.

    `fonte_restrita` é `raio_x.execucao.analise.fonte_restrita_por_politica`: só um `False`
    explícito libera o valor. `em_lote` devolve, para as unidades de um pedido, uma instância que
    lê o que elas precisam em lote e vale para uma leitura só; sem ele, lê um Lead por vez.
    """

    def __init__(
        self,
        armazenamento: ArmazenamentoDaGeracao,
        *,
        empresas: LeitorDeEmpresasEmLote,
        evidencias: "ServicoEvidencias",
        frescor: "PoliticaFrescor",
        fonte_restrita: Callable[[str], bool],
        vigente: "Callable[[str, Alvo, str], Qualification | None]",
        analise: "Callable[[str, Alvo, str], AnaliseGravada | None]",
        bloqueios: Callable[[str], Iterable[Bloqueio]],
        colocacoes: Callable[[str, str], Mapping[Alvo, Colocacao]] | None = None,
        agora: Callable[[], datetime] = lambda: datetime.now(UTC),
        novo_id: Callable[[], str] = lambda: uuid4().hex,
        em_lote: "Callable[[Sequence[Unidade]], Exportacoes] | None" = None,
    ) -> None:
        self._arm = armazenamento
        self._empresas = empresas
        self._evidencias = evidencias
        self._frescor = frescor
        self._fonte_restrita = fonte_restrita
        self._vigente = vigente
        self._analise = analise
        self._bloqueios = bloqueios
        self._colocacoes = colocacoes
        self._agora = agora
        self._novo_id = novo_id
        self._em_lote = em_lote

    # ------------------------------------------------------------------ usos
    def previa(self, workspace_id: str, unidades: Sequence[Unidade]) -> Previa:
        """O que sai, o que fica fora e o motivo. Nada é gravado."""
        ws = validar_workspace(workspace_id)
        pedidas = _conferir(unidades)
        with self._arm.lendo():
            return self._leitor(pedidas)._avaliar(ws, pedidas, self._instante())

    def gerar(
        self,
        workspace_id: str,
        unidades: Sequence[Unidade],
        *,
        finalidade: Finalidade,
        autor: str,
    ) -> Entrega:
        """Avalia e grava as unidades pedidas, sem olhar lista nenhuma: é o caso de `repetir`."""
        return self._gerar(workspace_id, unidades, finalidade, autor, None)[0]

    def gerar_da_lista(
        self,
        workspace_id: str,
        list_id: str,
        unidades: Sequence[Unidade],
        *,
        finalidade: Finalidade,
        autor: str,
    ) -> tuple[Entrega, Mapping[tuple[str, str], Sequence[str]]] | None:
        """Como `gerar`, sem quem ia sair e foi retirado da lista antes da gravação.

        Quem já ficava fora continua no registro, com o motivo. Devolve também os escopos que cada
        alvo tem na lista nessa hora, para a marcação. Nulo quando não sobra ninguém: nada é gravado.
        """
        entrega, escopos = self._gerar(
            workspace_id, unidades, finalidade, autor, list_id
        )
        return (entrega, escopos) if entrega.previa.membros else None

    def repetir(self, workspace_id: str, export_id: str, *, autor: str) -> Entrega:
        """Gera de novo a mesma seleção, conferindo tudo outra vez."""
        antiga = self.obter(workspace_id, export_id)
        return self.gerar(
            workspace_id,
            [m.unidade for m in antiga.previa.membros],
            finalidade=antiga.finalidade,
            autor=autor,
        )

    def obter(self, workspace_id: str, export_id: str) -> Entrega:
        """O registro do que saiu, sem valores e sem arquivo."""
        ws = validar_workspace(workspace_id)
        with self._arm.lendo():
            execucao = self._arm.obter_execucao(ws, export_id)
            if execucao is None:
                raise ExportacaoRecusada(CodigoDeRecusa.EXPORTACAO_DESCONHECIDA)
            campos: dict[int, list[Campo]] = {}
            for x in self._arm.listar_campos(ws, export_id):
                campos.setdefault(x["ordem"], []).append(_campo(x))
            membros = tuple(
                _membro(x, tuple(campos.get(x["ordem"], ())))
                for x in self._arm.listar_membros(ws, export_id)
            )
        return Entrega(
            export_id,
            ws,
            Finalidade(execucao["finalidade"]),
            datetime.fromisoformat(execucao["criado_em"]),
            execucao["criado_por"],
            Previa(membros),
        )

    def resumo(self, workspace_id: str, export_id: str) -> ResumoDaExportacao:
        ws = validar_workspace(workspace_id)
        with self._arm.lendo():
            execucao = self._arm.obter_execucao(ws, export_id)
        if execucao is None:
            raise ExportacaoRecusada(CodigoDeRecusa.EXPORTACAO_DESCONHECIDA)
        return _resumo(execucao)

    def historico(
        self,
        workspace_id: str,
        *,
        limite: int,
        depois_de: tuple[str, str] | None = None,
    ) -> tuple[tuple[ResumoDaExportacao, ...], tuple[str, str] | None]:
        """Da mais nova para a mais antiga.

        O segundo valor é o `depois_de` da página seguinte, ou nulo no fim.
        """
        ws = validar_workspace(workspace_id)
        if type(limite) is not int or not 1 <= limite <= LIMITE:
            raise ExportacaoRecusada(CodigoDeRecusa.ENTRADA_INVALIDA)
        with self._arm.lendo():
            linhas = self._arm.listar_execucoes(ws, limite + 1, depois_de)
        dentro = linhas[:limite]
        proxima = None
        if len(linhas) > limite:
            proxima = (dentro[-1]["criado_em"], dentro[-1]["export_id"])
        return tuple(map(_resumo, dentro)), proxima

    # ------------------------------------------------------------------ geração
    def _gerar(
        self,
        workspace_id: str,
        unidades: Sequence[Unidade],
        finalidade: Finalidade,
        autor: str,
        list_id: str | None,
    ) -> tuple[Entrega, dict[tuple[str, str], list[str]]]:
        """Avalia numa leitura, sem segurar a escrita, e grava se o bloqueio não mudou desde ela.

        Sem nenhum membro depois da releitura da lista, a entrega volta vazia e nada é gravado.
        """
        ws = validar_workspace(workspace_id)
        pedidas = _conferir(unidades)
        if not isinstance(finalidade, Finalidade) or not _e_texto(autor):
            raise ExportacaoRecusada(CodigoDeRecusa.ENTRADA_INVALIDA)
        for _ in range(_TENTATIVAS):
            with self._arm.lendo():
                em = self._instante()
                previa = self._leitor(pedidas)._avaliar(ws, pedidas, em)
                antes = self._do_bloqueio(ws, previa)
            with self._arm.escrevendo():
                if self._do_bloqueio(ws, previa) != antes:
                    continue
                escopos: dict[tuple[str, str], list[str]] = {}
                if list_id is not None:
                    escopos = self._arm.escopos_na_lista(ws, list_id)
                    previa = _so_quem_segue(previa, escopos)
                entrega = Entrega(self._novo_id(), ws, finalidade, em, autor, previa)
                if previa.membros:
                    self._gravar(entrega)
            # O arquivo é montado fora da escrita: sai da mesma prévia que foi gravada.
            return replace(entrega, arquivo=_arquivo(entrega.previa)), escopos
        raise BancoOcupado("Os contatos ou os bloqueios mudaram durante a exportação.")

    def _do_bloqueio(
        self, ws: str, previa: Previa
    ) -> tuple[frozenset[str], frozenset[tuple[Any, ...]]]:
        """O que decide o bloqueio de quem vai sair: os bloqueios ativos, contatos e domínios."""
        alvos = [(m.unidade.alvo.tipo, m.unidade.alvo.id) for m in previa.incluidos]
        lidos = self._arm.contatos_dos_alvos(ws, alvos, self.de_plataforma)
        return (
            frozenset(b.bloqueio_id for b in self._bloqueios(ws) if b.ativo),
            frozenset((t, *x.values()) for t, linhas in lidos.items() for x in linhas),
        )

    # ------------------------------------------------------------------ avaliação
    def _leitor(self, pedidas: tuple[Unidade, ...]) -> "Exportacoes":
        """Quem avalia. A leitura em lote vale uma vez só: cada avaliação pede a sua."""
        return self if self._em_lote is None else self._em_lote(pedidas)

    def _instante(self) -> datetime:
        return self._agora().astimezone(UTC)

    def _avaliar(self, ws: str, unidades: tuple[Unidade, ...], em: datetime) -> Previa:
        bloqueios = tuple(self._bloqueios(ws))
        restritas = frozenset(self._arm.politicas_com_evidencia_restrita(ws))
        colocacoes: dict[str, Mapping[Alvo, Colocacao]] = {}
        if self._colocacoes is not None:
            for oferta in {u.oferta_id for u in unidades}:
                colocacoes[oferta] = self._colocacoes(ws, oferta)
        identidades = self._identidades(ws, [u.alvo for u in unidades])
        return Previa(
            tuple(
                self._membro(
                    ws,
                    u,
                    em,
                    bloqueios,
                    restritas,
                    colocacoes.get(u.oferta_id, {}).get(u.alvo),
                    identidades[u.alvo],
                )
                for u in unidades
            )
        )

    def _identidades(self, ws: str, alvos: Sequence[Alvo]) -> dict[Alvo, _Identidade]:
        """Quem é cada alvo. De outro Workspace ou inexistente dá a mesma recusa.

        As Companies são lidas todas de uma vez: uma leitura por Lead varre o Workspace a cada
        um deles (#509).
        """
        lidas = self._empresas.ler_dos_alvos(
            ws, [(a.tipo, a.id) for a in alvos], ("endereco",)
        )
        companies = {x["company_id"]: x for x in lidas["companies"]}
        unidades = {x["establishment_id"]: x for x in lidas["unidades"]}
        das_unidades = _por_company(lidas["unidades"])
        apelidos = _por_company(lidas["apelidos"])
        leituras = _por_company(lidas["leituras"])
        dominios = self._empresas.dominios_para_bloqueio(
            ws, tuple(companies), self.de_plataforma
        )
        identidades: dict[Alvo, _Identidade] = {}
        for alvo in alvos:
            unidade = None
            company_id: str | None = alvo.id
            if alvo.tipo == "establishment":
                unidade = unidades.get(alvo.id)
                company_id = unidade["company_id"] if unidade else None
            if company_id is None or company_id not in companies:
                raise ExportacaoRecusada(CodigoDeRecusa.ALVO_DESCONHECIDO)
            company = companies[company_id]
            filiais = das_unidades.get(company_id, ())
            cnpj = unidade["cnpj_completo"] if unidade else company["cnpj_raiz"]
            # O nome é da Company: a unidade sem CNPJ próprio vale o da raiz.
            fontes = fontes_do_nome(
                company["nome"],
                apelidos.get(company_id, ()),
                cnpj or company["cnpj_raiz"],
            )
            enderecos = [x["endereco"] for x in filiais]
            enderecos += [x["valor"] for x in leituras.get(company_id, ())]
            identidades[alvo] = _Identidade(
                company_id,
                company["nome"],
                cnpj,
                dominios[company_id],
                frozenset(fontes),
                estabelecimentos=tuple(x["establishment_id"] for x in filiais),
                enderecos=tuple(enderecos),
            )
        return identidades

    @staticmethod
    def de_plataforma(url: str) -> bool:
        """Rede social, marketplace ou agregador de links: não é domínio da empresa (#467)."""
        from raio_x.coleta import _e_plataforma
        from raio_x.site.extracao import _agregador

        return _e_plataforma(url) or _agregador(url)

    def _enderecos(self, ws: str, identidade: _Identidade) -> list[str]:
        """Endereços da Company e das unidades, de qualquer política. Só servem para comparar."""
        valores = list(identidade.enderecos)
        alvos = [("company", identidade.company_id)]
        alvos += [("establishment", x) for x in identidade.estabelecimentos]
        for tipo, id_ in alvos:
            for claim_id in self._arm.claims_do_alvo(ws, tipo, id_, ("endereco",)):
                valores += [v.valor for v in self._evidencias.historico(ws, claim_id)]
        return [v for v in valores if v]

    def _situacoes(
        self, ws: str, alvo: Alvo, campos: Sequence[str], em: datetime
    ) -> dict[str, _Situacao]:
        ids = self._arm.claims_do_alvo(ws, alvo.tipo, alvo.id, campos)
        return {i: self._situacao(ws, i, em) for i in ids}

    def _situacao(self, ws: str, claim_id: str, em: datetime) -> _Situacao:
        try:
            s = self._evidencias.situacao_por_politica(
                ws, claim_id, politica=self._frescor
            )
        except FrescorRecusado:
            # Sem prazo calculável o Claim não vale, mas o valor ainda confere o bloqueio.
            claim = self._evidencias.obter_claim(ws, claim_id)
            if claim is None:
                raise ExportacaoRecusada(CodigoDeRecusa.ALVO_DESCONHECIDO) from None
            vigente = self._evidencias.valor_vigente(ws, claim_id)
            return _Situacao(claim.campo, claim.valor, vigente)
        vale = (
            s.estado.value == "observado"
            and s.vence_em is not None
            and em <= s.vence_em
        )
        return _Situacao(
            s.claim.campo, s.claim.valor, s.valor_vigente, vale, s.evidencias
        )

    def _restrito(self, ws: str, claim_id: str, restritas: frozenset[str]) -> bool:
        linhas = self._arm.politicas_do_claim(ws, claim_id)
        # Sem origem conhecida, conta como restrito.
        return not linhas or any(
            x["restrita"]
            or x["politica_fonte"] in restritas
            or self._fonte_restrita(x["politica_fonte"]) is not False
            for x in linhas
        )

    def _membro(
        self,
        ws: str,
        unidade: Unidade,
        em: datetime,
        bloqueios: tuple[Bloqueio, ...],
        restritas: frozenset[str],
        colocacao: Colocacao | None,
        identidade: _Identidade,
    ) -> Membro:
        alvo, oferta = unidade.alvo, unidade.oferta_id
        contatos = self._situacoes(ws, alvo, tuple(_NORMALIZAR), em)
        qualificacao = self._vigente(ws, alvo, oferta)
        id_ = qualificacao.qualification_id if qualificacao else None

        def fora(motivo: MotivoDeExclusao, detalhe: str | None = None) -> Membro:
            return Membro(unidade, motivo, detalhe, id_)

        # O bloqueio vem primeiro: vale mesmo para quem também deixou de passar.
        try:
            achados = tipos_bloqueados(
                bloqueios,
                ws,
                alvo,
                company_id=identidade.company_id,
                contatos=_contatos_conhecidos(contatos.values(), identidade),
            )
        except ListaRecusada:
            return fora(MotivoDeExclusao.NAO_CONFERIDO)
        if achados:
            return fora(MotivoDeExclusao.BLOQUEADO, achados[0].value)
        if qualificacao is None:
            return fora(MotivoDeExclusao.SEM_QUALIFICACAO)
        recusa = _recusa_da_qualificacao(qualificacao, em)
        if recusa is not None:
            return fora(*recusa)
        lead = self._montar(
            ws, unidade, em, qualificacao, identidade, contatos, bloqueios, restritas
        )
        if colocacao is not None and colocacao.qualification_id == id_:
            lead.valor("posicao", str(colocacao.posicao))
            lead.celulas["versao_do_ranking"] = str(colocacao.versao)
        else:
            lead.omitir(
                "posicao",
                MotivoDoCampo.SEM_POSICAO
                if colocacao is None
                else MotivoDoCampo.RANKING_DE_OUTRA_QUALIFICACAO,
            )
            colocacao = None
        return Membro(
            unidade,
            qualification_id=id_,
            colocacao=colocacao,
            campos=tuple(lead.campos),
            celulas=lead.celulas,
        )

    def _montar(
        self,
        ws: str,
        unidade: Unidade,
        em: datetime,
        qualificacao: "Qualification",
        identidade: _Identidade,
        contatos: "dict[str, _Situacao]",
        bloqueios: tuple[Bloqueio, ...],
        restritas: frozenset[str],
    ) -> _Lead:
        confirmados = {
            r.id
            for g in qualificacao.gates
            if g.gate.value == "contato"
            for r in g.referencias
        }
        liberados, omitidos = self._contatos_do_lead(
            ws, em, contatos, confirmados, restritas
        )
        permitidos = {chave for _, chave, _, _ in liberados}
        todos = {
            chave
            for s in contatos.values()
            for bruto in (s.original, s.vigente)
            if (chave := _normalizado(_NORMALIZAR[s.campo], bruto))
        }
        bloqueados = {
            b.valor
            for b in bloqueios
            if b.ativo
            and b.tipo
            in (TipoDeBloqueio.TELEFONE, TipoDeBloqueio.EMAIL, TipoDeBloqueio.DOMINIO)
        }
        lead = _Lead(
            Contatos(permitidos, (todos - permitidos) | bloqueados, identidade.cnpj),
            [
                valor
                for s in self._situacoes(ws, unidade.alvo, _CAMPOS_VEDADOS, em).values()
                for valor in (s.original, s.vigente)
            ],
            self._enderecos(ws, identidade),
        )
        lead.celulas.update(
            alvo_tipo=unidade.alvo.tipo,
            alvo_id=unidade.alvo.id,
            oferta_id=unidade.oferta_id,
            data=em.date().isoformat(),
        )
        lead.texto("nome", identidade.nome)
        lead.creditar("nome", identidade.fontes_do_nome)
        lead.valor("cnpj", identidade.cnpj)
        lead.creditar("cnpj", ("rfb",))
        for coluna, campo_do_claim in (("telefones", "telefone"), ("emails", "email")):
            do_tipo = [x for x in liberados if x[0] == campo_do_claim]
            if do_tipo:
                lead.celulas[coluna] = _SEPARADOR.join(x[2] for x in do_tipo)
                lead.campos.extend(x[3] for x in do_tipo)
                usados = {x[3].claim_id for x in do_tipo}
                saem = (s for i, s in contatos.items() if i in usados)
                lead.creditar(coluna, self._fontes_dos_claims(ws, saem))
        lead.campos.extend(omitidos)
        self._segmento(ws, unidade.alvo, em, restritas, lead)
        self._da_analise(ws, unidade, em, restritas, lead)
        lead.celulas["atribuicao"] = _SEPARADOR.join(
            creditos(lead.fontes, lead.celulas)
        )
        return lead

    def _contatos_do_lead(
        self,
        ws: str,
        em: datetime,
        contatos: "dict[str, _Situacao]",
        confirmados: set[str],
        restritas: frozenset[str],
    ) -> tuple[list[tuple[str, str, str, Campo]], list[Campo]]:
        """Só sai contato que passou no gate `contato`, ainda vale e é de fonte liberada."""
        liberados: list[tuple[str, str, str, Campo]] = []
        omitidos: list[Campo] = []
        for claim_id, s in contatos.items():
            tipo = s.campo
            chave = _normalizado(_NORMALIZAR[tipo], s.vigente)
            if claim_id not in confirmados or chave is None:
                motivo = MotivoDoCampo.SEM_ORIGEM_CONFIRMADA
            elif self._restrito(ws, claim_id, restritas):
                motivo = MotivoDoCampo.FONTE_RESTRITA
            elif not s.vale:
                motivo = MotivoDoCampo.DESATUALIZADO
            else:
                campo = self._origem(ws, tipo, claim_id)
                liberados.append((tipo, chave, s.vigente, campo))
                continue
            omitidos.append(Campo(tipo, claim_id=claim_id, motivo=motivo))
        return liberados, omitidos

    def _origem(self, ws: str, campo: str, claim_id: str) -> Campo:
        linhas = self._arm.politicas_do_claim(ws, claim_id)
        return Campo(
            campo,
            claim_id=claim_id,
            claim_versao=len(self._evidencias.historico(ws, claim_id)),
            politica_fonte=linhas[0]["politica_fonte"] if linhas else None,
        )

    def _segmento(
        self,
        ws: str,
        alvo: Alvo,
        em: datetime,
        restritas: frozenset[str],
        lead: _Lead,
    ) -> None:
        """O CNAE principal, quando há um só valor vigente e de fonte liberada."""
        usaveis = []
        for claim_id, s in self._situacoes(ws, alvo, ("cnae_principal",), em).items():
            if self._restrito(ws, claim_id, restritas):
                lead.omitir("segmento", MotivoDoCampo.FONTE_RESTRITA, claim_id=claim_id)
            elif s.vale:
                usaveis.append((claim_id, s.vigente))
                lead.creditar("segmento", self._fontes_dos_claims(ws, (s,)))
        if len({valor for _, valor in usaveis}) == 1:
            claim_id, valor = usaveis[0]
            origem = self._origem(ws, "segmento", claim_id)
            lead.texto(
                "segmento",
                valor,
                claim_id=claim_id,
                claim_versao=origem.claim_versao,
                politica_fonte=origem.politica_fonte,
            )

    def _da_analise(
        self,
        ws: str,
        unidade: Unidade,
        em: datetime,
        restritas: frozenset[str],
        lead: _Lead,
    ) -> None:
        """Fit, hipótese, pergunta e Evidência vêm da análise, se o que ela cita ainda vale."""
        analise = self._analise(ws, unidade.alvo, unidade.oferta_id)
        if analise is None:
            return
        oportunidade = analise.oportunidade
        if oportunidade.fit_nota is not None:
            lead.valor("fit", str(oportunidade.fit_nota))
        citados = {
            c.claim_id: self._situacao(ws, c.claim_id, em)
            for c in oportunidade.citacoes()
        }
        motivo = None
        if any(self._restrito(ws, i, restritas) for i in citados):
            motivo = MotivoDoCampo.FONTE_RESTRITA
        elif not citados or not all(s.vale for s in citados.values()):
            motivo = MotivoDoCampo.DESATUALIZADO
        if motivo is not None:
            for coluna in ("hipotese", "pergunta", "evidencia"):
                lead.omitir(coluna, motivo)
            return
        briefing = analise.briefing
        lead.texto("hipotese", _SEPARADOR.join(h.enunciado for h in briefing.hipoteses))
        lead.texto("pergunta", _SEPARADOR.join(p.texto for p in briefing.perguntas))
        self._evidencia(ws, citados, lead)

    def _evidencia(self, ws: str, citados: dict[str, _Situacao], lead: _Lead) -> None:
        """O trecho mais recente que sustenta um Claim citado de um campo permitido."""
        apoios = [
            e
            for s in citados.values()
            if s.campo in _CAMPOS_DE_EVIDENCIA
            for e in s.evidencias
            if e.ref.relevancia.value == "sustenta" and not e.evidencia.restrita
        ]
        if not apoios:
            return
        escolhida = max(
            apoios, key=lambda e: (e.evidencia.coletada_em, e.evidencia.evidence_id)
        )
        ultima = escolhida.evidencia
        fontes = self._fontes(ws, (escolhida,))
        lead.creditar("evidencia", fontes)
        lead.creditar("fonte", fontes)
        origem = {"evidence_id": ultima.evidence_id}
        lead.texto("evidencia", ultima.trecho, **origem)
        coleta = f" ({ultima.coletada_em})"
        lead.texto("fonte", ultima.url_origem, do_sistema=coleta, **origem)

    def _fontes(self, ws: str, ligadas: "Iterable[EvidenciaDoClaim]") -> set[str]:
        """A política de frescor de cada Evidence: diz de qual fonte o trecho veio."""
        return {
            self._evidencias.fonte_de_frescor(ws, e.evidencia.snapshot_id)
            for e in ligadas
        }

    def _fontes_dos_claims(self, ws: str, situacoes: Iterable[_Situacao]) -> set[str]:
        """As fontes dos trechos que sustentam os Claims."""
        apoios = [e for s in situacoes for e in s.evidencias]
        return self._fontes(
            ws, [e for e in apoios if e.ref.relevancia.value == "sustenta"]
        )

    # ------------------------------------------------------------------ registro
    def _gravar(self, entrega: Entrega) -> None:
        ws, previa = entrega.workspace_id, entrega.previa
        self._arm.inserir_execucao(
            ws,
            {
                "export_id": entrega.export_id,
                "finalidade": entrega.finalidade.value,
                "direitos": DIREITOS,
                "versao_das_colunas": VERSAO_DAS_COLUNAS,
                "incluidos": len(previa.incluidos),
                "excluidos": len(previa.excluidos),
                "campos_omitidos": previa.campos_omitidos,
                "criado_em": entrega.criado_em.isoformat(),
                "criado_por": entrega.criado_por,
            },
        )
        for ordem, m in enumerate(previa.membros, 1):
            colocacao = m.colocacao
            self._arm.inserir_membro(
                ws,
                {
                    "export_id": entrega.export_id,
                    "ordem": ordem,
                    "alvo_tipo": m.unidade.alvo.tipo,
                    "alvo_id": m.unidade.alvo.id,
                    "oferta_id": m.unidade.oferta_id,
                    "motivo": None if m.motivo is None else m.motivo.value,
                    "detalhe": m.detalhe,
                    "qualification_id": m.qualification_id,
                    "ranking_id": colocacao.ranking_id if colocacao else None,
                    "posicao": colocacao.posicao if colocacao else None,
                    "ranking_versao": colocacao.versao if colocacao else None,
                },
            )
            for sequencia, c in enumerate(m.campos, 1):
                self._arm.inserir_campo(
                    ws,
                    {
                        "export_id": entrega.export_id,
                        "ordem": ordem,
                        "sequencia": sequencia,
                        "campo": c.campo,
                        "claim_id": c.claim_id,
                        "claim_versao": c.claim_versao,
                        "evidence_id": c.evidence_id,
                        "politica_fonte": c.politica_fonte,
                        "motivo": None if c.motivo is None else c.motivo.value,
                    },
                )


def _por_company(
    linhas: Sequence[Mapping[str, Any]],
) -> dict[str, list[Mapping[str, Any]]]:
    juntas: dict[str, list[Mapping[str, Any]]] = {}
    for linha in linhas:
        juntas.setdefault(linha["company_id"], []).append(linha)
    return juntas


def _e_texto(valor: object) -> bool:
    return isinstance(valor, str) and bool(valor.strip()) and len(valor) <= 200


def _conferir(unidades: Sequence[Unidade]) -> tuple[Unidade, ...]:
    pedidas = tuple(unidades)
    if not pedidas or not all(
        isinstance(u, Unidade) and isinstance(u.alvo, Alvo) and _e_texto(u.oferta_id)
        for u in pedidas
    ):
        raise ExportacaoRecusada(CodigoDeRecusa.ENTRADA_INVALIDA)
    if len(pedidas) > LIMITE:
        raise ExportacaoRecusada(CodigoDeRecusa.LIMITE_EXCEDIDO)
    if len(set(pedidas)) != len(pedidas):
        raise ExportacaoRecusada(CodigoDeRecusa.UNIDADE_REPETIDA)
    return pedidas


def _so_quem_segue(previa: Previa, na_lista: Collection[tuple[str, str]]) -> Previa:
    """Tira quem ia sair e já não está na lista. Quem já ficava fora continua com o motivo."""
    return Previa(
        tuple(
            m
            for m in previa.membros
            if not m.incluido or (m.unidade.alvo.tipo, m.unidade.alvo.id) in na_lista
        )
    )


def _contatos_conhecidos(
    situacoes: Iterable[_Situacao], identidade: _Identidade
) -> ContatosDoAlvo:
    """Valor original e vigente de cada contato: a correção não libera um bloqueado."""
    valores: dict[str, set[str]] = {"telefone": set(), "email": set()}
    for s in situacoes:
        for bruto in (s.original, s.vigente):
            # O que não normaliza não sai nem casaria com um bloqueio.
            chave = _normalizado(_NORMALIZAR[s.campo], bruto)
            if chave is not None:
                valores[s.campo].add(chave)
    dominios = {_normalizado(normalizar_dominio, d) for d in identidade.dominios}
    return ContatosDoAlvo(
        tuple(sorted(d for d in dominios if d)),
        tuple(sorted(valores["telefone"])),
        tuple(sorted(valores["email"])),
    )


def _recusa_da_qualificacao(
    qualificacao: "Qualification", em: datetime
) -> tuple[MotivoDeExclusao, str | None] | None:
    estado = qualificacao.estado.value
    vencida = qualificacao.valida_ate is not None and em > qualificacao.valida_ate
    if estado == "stale" or vencida:
        motivos = getattr(qualificacao, "motivos_de_stale", ())
        detalhe = motivos[0].value if motivos else "vencida"
        return MotivoDeExclusao.QUALIFICACAO_DESATUALIZADA, detalhe
    if estado == "actionable":
        return None
    detalhe = next(
        (g.gate.value for g in qualificacao.gates if g.resultado.value != "passou"),
        None,
    )
    if estado == "blocked":
        return MotivoDeExclusao.BLOQUEADO, detalhe
    return MotivoDeExclusao.NAO_ACIONAVEL, detalhe


def _arquivo(previa: Previa) -> str:
    """CSV pt-BR em memória, com BOM, `;` e CRLF."""
    saida = io.StringIO(newline="")
    saida.write("\ufeff")
    escritor = csv.writer(
        saida, delimiter=";", lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL
    )
    escritor.writerow(COLUNAS_DA_ENTREGA)
    for membro in previa.incluidos:
        escritor.writerow(celulas_do_arquivo(membro).values())
    return saida.getvalue()


def _resumo(x: Mapping[str, Any]) -> ResumoDaExportacao:
    return ResumoDaExportacao(
        x["export_id"],
        Finalidade(x["finalidade"]),
        datetime.fromisoformat(x["criado_em"]),
        x["criado_por"],
        x["versao_das_colunas"],
        x["incluidos"],
        x["excluidos"],
        x["campos_omitidos"],
    )


def _campo(x: Mapping[str, Any]) -> Campo:
    return Campo(
        x["campo"],
        x["claim_id"],
        x["claim_versao"],
        x["evidence_id"],
        x["politica_fonte"],
        None if x["motivo"] is None else MotivoDoCampo(x["motivo"]),
    )


def _membro(x: Mapping[str, Any], campos: tuple[Campo, ...]) -> Membro:
    colocacao = (
        None
        if x["ranking_id"] is None
        else Colocacao(
            x["ranking_id"], x["posicao"], x["ranking_versao"], x["qualification_id"]
        )
    )
    return Membro(
        Unidade(Alvo(x["alvo_tipo"], x["alvo_id"]), x["oferta_id"]),
        None if x["motivo"] is None else MotivoDeExclusao(x["motivo"]),
        x["detalhe"],
        x["qualification_id"],
        colocacao,
        campos,
    )
