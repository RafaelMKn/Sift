"""ProspectingRun (#154, parte 2 da #35): criar o plano, ver a prévia paginada, selecionar e duplicar.

Camada de Aplicação. Usa o `Descobridor` da parte 1 (só leitura) e a porta de persistência; o
adaptador SQLite fica em `raio_x.db` e não é importado aqui. O contrato está em
`docs/engenharia/prospeccao.md`. Os tipos, os erros e a porta que a `web` usa estão em
`prospeccao_modelo` (sem `discovery` nem `catalogo`).

Regras que o serviço garante:

- **Plano congelado.** O plano vira o JSON canônico da parte 1 e o hash dele; os dois e o resultado
  da descoberta são gravados uma vez e nunca mudam (o banco recusa a alteração). Ler a prévia
  nunca refaz a descoberta: a mesma página devolve o mesmo conteúdo, e o cursor é de uma só
  prospecção.
- **Orçamento confirmado antes da primeira leitura (ADR 0009, seção 1).** Criar e duplicar exigem a
  `meta` e o `orcamento` do plano, iguais aos dele. Sem a confirmação, a recusa vem antes de a
  fonte ser aberta: nada é lido, gravado nem emitido como evento.
- **Seleção única, com decisão e efeito na mesma transação.** Dentro de `BEGIN IMMEDIATE`, o
  serviço relê a prospecção, confere as identidades, cria uma
  InvestigationRun por candidato escolhido (com o RunEvent dela), marca a seleção e registra o
  RunEvent da prospecção. Tudo confirma junto ou nada confirma. Uma recusa não grava nada, nem
  evento. Repetir a mesma seleção devolve a que já existe; outra seleção é `SelecaoJaFeita`.
- **Posse ligada ao Workspace.** O serviço é de um Workspace; toda leitura e toda gravação o levam,
  e a prospecção de outro Workspace é `ProspeccaoInexistente`.
- **Diagnóstico seguro.** Nenhuma mensagem de erro, carga de evento ou linha de log traz o plano,
  uma identidade ou um valor recebido: os eventos levam só ids, o hash do plano, contadores e o modo.
- **Descobrir não segura a trava de escrita.** A leitura do catálogo e do Workspace acontece antes da
  transação; a prévia grava o resultado daquele instante, congelado.
"""

import hashlib
import re
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import asdict
from datetime import datetime
from typing import Any, Protocol

from raio_x.catalogo.erros import ErroCatalogo, ParametroInvalido
from raio_x.discovery import Descoberta, PlanoInvalido, QueryPlan
from raio_x.empresas import validar_workspace
from raio_x.erros import ReferenciaInexistente
from raio_x.execucao.ciclo import ArmazenamentoCiclo
from raio_x.execucao.eventos import Eventos, agora_utc, instante_iso, novo_id
from raio_x.execucao.prospeccao_modelo import (
    MAX_AMBIGUOS_NA_PREVIA,
    MAX_SELECIONADOS,
    MODOS_DE_SELECAO,
    TAMANHO_DA_PAGINA,
    TAMANHO_MAXIMO_DA_PAGINA,
    CursorInvalidoNaPrevia,
    FonteIndisponivel,
    ItemDaPrevia,
    OrcamentoNaoConfirmado,
    PaginaDaPrevia,
    PlanoRecusado,
    Prospeccao,
    ProspeccaoInexistente,
    ResultadoDaSelecao,
    SelecaoInvalida,
    SelecaoJaFeita,
)

__all__ = [
    "EVENTO_CRIADA",
    "EVENTO_SELECIONADA",
    "TIPO_EXECUCAO",
    "ArmazenamentoProspeccao",
    "DescobridorPorta",
    "FabricaDeDescobridor",
    "ServicoProspeccao",
]

TIPO_EXECUCAO = "prospecting_run"
EVENTO_CRIADA = "prospeccao_criada"
EVENTO_SELECIONADA = "prospeccao_selecionada"
_CURSOR = re.compile(r"([0-9a-f]{16})\.([0-9]{1,9})")
_MENSAGEM_DO_CATALOGO = "O catálogo recusou um filtro do plano."


class DescobridorPorta(Protocol):
    def descobrir(self, plano: QueryPlan) -> Descoberta: ...


# Cada chamada abre as fontes (o catálogo e o Workspace) e as fecha ao sair do bloco: a descoberta
# não guarda recurso aberto entre uma requisição e a outra.
FabricaDeDescobridor = Callable[[], AbstractContextManager[DescobridorPorta]]


class ArmazenamentoProspeccao(Protocol):
    """A porta de persistência da ProspectingRun (o adaptador SQLite, `ProspeccaoSqlite`)."""

    def inserir_prospeccao(
        self,
        workspace_id: str,
        prospecting_run_id: str,
        *,
        plano_sha256: str,
        plano: Mapping[str, Any],
        duplicada_de: str | None,
        impressao: str,
        versoes: Sequence[Any],
        contagens: Mapping[str, Any],
        recusas: Sequence[Any],
        avisos: Sequence[str],
        orcamento_esgotado: bool,
        candidatos: Sequence[tuple[str, Mapping[str, Any]]],
        ambiguos: Sequence[tuple[str, Mapping[str, Any]]],
        criada_em: str,
    ) -> None: ...

    def obter_prospeccao(
        self, workspace_id: str, prospecting_run_id: str
    ) -> dict[str, Any] | None: ...

    def listar_candidatos(
        self,
        workspace_id: str,
        prospecting_run_id: str,
        grupo: str,
        *,
        inicio: int = 0,
        limite: int = 50,
    ) -> list[dict[str, Any]]: ...

    def identidades(
        self, workspace_id: str, prospecting_run_id: str, grupo: str
    ) -> list[str]: ...

    def obter_por_identidade(
        self,
        workspace_id: str,
        prospecting_run_id: str,
        identidades: Sequence[str],
    ) -> dict[str, dict[str, Any]]: ...

    def listar_selecionados(
        self, workspace_id: str, prospecting_run_id: str
    ) -> list[dict[str, Any]]: ...

    def registrar_selecao(
        self,
        workspace_id: str,
        prospecting_run_id: str,
        *,
        modo: str,
        escolhidos: Sequence[tuple[str, str]],
        em: str,
    ) -> None: ...


def _recusa_do_plano(erro: Exception) -> PlanoRecusado:
    # A mensagem do QueryPlan cita o campo e nunca o valor recebido.
    return PlanoRecusado(str(erro))


def _dados_do_candidato(resolvido: Any) -> dict[str, Any]:
    return asdict(resolvido)


def _prospeccao(linha: Mapping[str, Any]) -> Prospeccao:
    return Prospeccao(
        workspace_id=linha["workspace_id"],
        prospecting_run_id=linha["prospecting_run_id"],
        estado=linha["estado"],
        plano_sha256=linha["plano_sha256"],
        plano=linha["plano"],
        duplicada_de=linha["duplicada_de"],
        versoes=linha["versoes"],
        contagens=linha["contagens"],
        recusas=linha["recusas"],
        avisos=linha["avisos"],
        orcamento_esgotado=linha["orcamento_esgotado"],
        total_candidatos=linha["total_candidatos"],
        total_ambiguos=linha["total_ambiguos"],
        modo_selecao=linha["modo_selecao"],
        total_selecionados=linha["total_selecionados"],
        criada_em=linha["criada_em"],
        selecionada_em=linha["selecionada_em"],
    )


def _item(linha: Mapping[str, Any]) -> ItemDaPrevia:
    return ItemDaPrevia(
        identidade=linha["identidade"],
        candidato=linha["dados"]["candidato"],
        resolucao=linha["dados"]["resolucao"],
        selecionado=linha["selecionado"],
        investigation_run_id=linha["investigation_run_id"],
    )


class ServicoProspeccao:
    """A ProspectingRun de um Workspace. Cumpre `PortaProspeccao`."""

    def __init__(
        self,
        *,
        workspace_id: str,
        execucao: ArmazenamentoCiclo,
        prospeccao: ArmazenamentoProspeccao,
        fabrica: FabricaDeDescobridor,
        agora: Callable[[], datetime] = agora_utc,
        gerar_id: Callable[[], str] = novo_id,
    ) -> None:
        self._ws = validar_workspace(workspace_id)
        self._exe = execucao
        self._pro = prospeccao
        self._fabrica = fabrica
        self._agora = agora
        self._gerar_id = gerar_id
        self._eventos = Eventos(execucao, agora=agora, gerar_id=gerar_id)

    # ------------------------------------------------------------------ criar e duplicar
    def criar(
        self, plano: object, confirmacao: Mapping[str, Any] | None = None
    ) -> Prospeccao:
        """Congela o plano, descobre os candidatos e grava a prospecção com a prévia pronta.

        `plano` é o objeto do QueryPlan; a `versao_plano` pode faltar (vale 1). `confirmacao` é a
        `meta` e o `orcamento` do plano, repetidos por quem o aprovou: sem ela, ou com outros
        valores, é `OrcamentoNaoConfirmado` e a fonte nem é aberta. Plano inválido é `PlanoRecusado`,
        com o campo e sem o valor; fonte que não abre é `FonteIndisponivel`. Nada é gravado nas
        recusas.
        """
        quadro = self._plano(plano)
        self._conferir_confirmacao(quadro, confirmacao)
        return self._criar(quadro, duplicada_de=None)

    def duplicar(
        self, prospecting_run_id: str, confirmacao: Mapping[str, Any] | None = None
    ) -> Prospeccao:
        """Uma execução nova com o plano congelado da outra, em qualquer estado dela.

        A confirmação do orçamento vale de novo (é uma execução nova, com leitura nova), e é a do
        plano congelado da origem. A descoberta roda de novo (o catálogo e o Workspace podem ter
        mudado), com id novo; a original, a prévia e a seleção dela não mudam, e nada da seleção
        é copiado.
        """
        origem = self._ler(prospecting_run_id)
        plano = self._plano_gravado(origem)
        self._conferir_confirmacao(plano, confirmacao)
        return self._criar(plano, duplicada_de=origem.prospecting_run_id)

    def _plano(self, plano: object) -> QueryPlan:
        if not isinstance(plano, Mapping) or not all(isinstance(k, str) for k in plano):
            raise PlanoRecusado("Plano recusado: `plano` deve ser um objeto.")
        try:
            return QueryPlan.de_dict({"versao_plano": 1, **plano})
        except PlanoInvalido as erro:
            raise _recusa_do_plano(erro) from erro

    def _plano_gravado(self, origem: Prospeccao) -> QueryPlan:
        """O plano gravado, conferido contra o hash gravado: o dado alterado por fora não se reaproveita."""
        try:
            plano = QueryPlan.de_dict(origem.plano)
        except PlanoInvalido as erro:
            raise _recusa_do_plano(erro) from erro
        if plano.sha256 != origem.plano_sha256:
            raise PlanoRecusado(
                "Plano recusado: o plano gravado não confere com o hash dele."
            )
        return plano

    def _criar(self, plano: QueryPlan, *, duplicada_de: str | None) -> Prospeccao:
        descoberta = self._descobrir(plano)
        run_id = self._gerar_id()
        carga: dict[str, Any] = {
            "estado_novo": "previa_pronta",
            "plano_sha256": plano.sha256,
            "confirmacao": {"meta": plano.meta, "orcamento": plano.orcamento},
            "total": len(descoberta.candidatos),
            "total_ambiguos": len(descoberta.ambiguos),
            "orcamento_esgotado": descoberta.orcamento_esgotado,
        }
        if duplicada_de is not None:
            carga["duplicada_de"] = duplicada_de
        try:
            with self._eventos.transacao():
                self._pro.inserir_prospeccao(
                    self._ws,
                    run_id,
                    plano_sha256=plano.sha256,
                    plano=plano.como_dict(),
                    duplicada_de=duplicada_de,
                    impressao=descoberta.impressao,
                    versoes=[
                        {"adaptador": nome, "versao": versao}
                        for nome, versao in descoberta.versoes
                    ],
                    contagens=asdict(descoberta.contagens),
                    recusas=[asdict(r) for r in descoberta.recusas],
                    avisos=list(descoberta.avisos),
                    orcamento_esgotado=descoberta.orcamento_esgotado,
                    candidatos=[
                        (c.candidato.identidade, _dados_do_candidato(c))
                        for c in descoberta.candidatos
                    ],
                    ambiguos=[
                        (c.candidato.identidade, _dados_do_candidato(c))
                        for c in descoberta.ambiguos
                    ],
                    criada_em=instante_iso(self._agora()),
                )
                self._eventos.registrar(
                    self._ws, run_id, EVENTO_CRIADA, carga, tipo_execucao=TIPO_EXECUCAO
                )
        except ReferenciaInexistente as erro:
            raise ProspeccaoInexistente(
                "Não há prospecção com esse id neste Workspace."
            ) from erro
        return self._ler(run_id)

    def _descobrir(self, plano: QueryPlan) -> Descoberta:
        try:
            with self._fabrica() as descobridor:
                return descobridor.descobrir(plano)
        except ParametroInvalido as erro:
            raise PlanoRecusado(_MENSAGEM_DO_CATALOGO) from erro
        except ErroCatalogo as erro:
            raise FonteIndisponivel(
                "A fonte de descoberta não está disponível; nada foi gravado."
            ) from erro

    # ------------------------------------------------------------------ ler
    def obter(self, prospecting_run_id: str) -> Prospeccao:
        return self._ler(prospecting_run_id)

    def _ler(self, prospecting_run_id: str) -> Prospeccao:
        linha = (
            self._pro.obter_prospeccao(self._ws, prospecting_run_id)
            if isinstance(prospecting_run_id, str) and prospecting_run_id
            else None
        )
        if linha is None:
            raise ProspeccaoInexistente(
                "Não há prospecção com esse id neste Workspace."
            )
        return _prospeccao(linha)

    def previa(
        self,
        prospecting_run_id: str,
        *,
        tamanho: int = TAMANHO_DA_PAGINA,
        apos: str | None = None,
    ) -> PaginaDaPrevia:
        """Uma página dos candidatos, na ordem da descoberta, sem refazê-la.

        O cursor (`proximo`) é desta prospecção: o de outra, o malformado e o além do fim são
        `CursorInvalidoNaPrevia`, assim como `tamanho` fora de 1 a 1.000. Os ambíguos não são
        promovidos nem paginados: a prévia traz os primeiros e o total.
        """
        if (
            isinstance(tamanho, bool)
            or not isinstance(tamanho, int)
            or not 1 <= tamanho <= TAMANHO_MAXIMO_DA_PAGINA
        ):
            raise CursorInvalidoNaPrevia(
                f"`tamanho` deve ser um inteiro entre 1 e {TAMANHO_MAXIMO_DA_PAGINA}."
            )
        run = self._ler(prospecting_run_id)
        inicio = self._posicao(run, apos)
        itens = self._pro.listar_candidatos(
            self._ws, run.prospecting_run_id, "candidato", inicio=inicio, limite=tamanho
        )
        fim = inicio + tamanho
        return PaginaDaPrevia(
            prospeccao=run,
            itens=tuple(_item(i) for i in itens),
            proximo=(
                f"{self._prefixo(run)}.{fim}" if fim < run.total_candidatos else None
            ),
            ambiguos=tuple(
                _item(i)
                for i in self._pro.listar_candidatos(
                    self._ws,
                    run.prospecting_run_id,
                    "ambiguo",
                    limite=MAX_AMBIGUOS_NA_PREVIA,
                )
            )
            if run.total_ambiguos
            else (),
        )

    @staticmethod
    def _prefixo(run: Prospeccao) -> str:
        """Identifica esta prospecção no cursor: o cursor de outra (ou de outro Workspace) não vale."""
        base = f"{run.workspace_id}\0{run.prospecting_run_id}\0{run.plano_sha256}"
        return hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]

    def _posicao(self, run: Prospeccao, apos: str | None) -> int:
        if apos is None:
            return 0
        achado = _CURSOR.fullmatch(apos) if isinstance(apos, str) else None
        if achado is None:
            raise CursorInvalidoNaPrevia("O cursor está malformado.")
        if achado[1] != self._prefixo(run):
            raise CursorInvalidoNaPrevia("O cursor é de outra prospecção.")
        posicao = int(achado[2])
        if posicao > run.total_candidatos:
            raise CursorInvalidoNaPrevia("O cursor está além do fim da prévia.")
        return posicao

    # ------------------------------------------------------------------ selecionar
    def selecionar(
        self,
        prospecting_run_id: str,
        *,
        modo: str,
        identidades: Sequence[str] | None,
    ) -> ResultadoDaSelecao:
        """Escolhe os candidatos e cria uma InvestigationRun (`na_fila`) para cada um.

        `modo` `automatica` escolhe todos os candidatos da prévia (no máximo a `meta`); `manual`
        exige `identidades`, um subconjunto não vazio, sem repetição, dos candidatos (ambíguo não
        se escolhe). O orçamento já foi confirmado ao criar a prospecção (ela não existe sem isso).
        A seleção é única: repeti-la igual devolve a que existe (`criada` falso); outra é
        `SelecaoJaFeita`. As execuções criadas só entram na fila; quem as inicia é o executor.
        """
        manual = self._conferir_pedido(modo, identidades)
        with self._eventos.transacao():
            run = self._ler(prospecting_run_id)
            escolhidas = self._escolhidas(run, manual)
            if run.estado == "selecionada":
                return self._repetida(run, modo, escolhidas)
            return self._criar_selecao(run, modo, escolhidas)

    @staticmethod
    def _conferir_pedido(modo: object, identidades: object) -> tuple[str, ...] | None:
        if not isinstance(modo, str) or modo not in MODOS_DE_SELECAO:
            raise SelecaoInvalida(
                "O modo da seleção deve ser `automatica` ou `manual`."
            )
        if modo == "automatica":
            if identidades:
                raise SelecaoInvalida("A seleção automática não leva identidades.")
            return None
        if (
            not isinstance(identidades, list | tuple)
            or not identidades
            or len(identidades) > MAX_SELECIONADOS
            or not all(isinstance(i, str) and i for i in identidades)
        ):
            raise SelecaoInvalida(
                "A seleção manual precisa de 1 a 10.000 identidades, em texto."
            )
        if len(set(identidades)) != len(identidades):
            raise SelecaoInvalida("A seleção tem uma identidade repetida.")
        return tuple(identidades)

    @staticmethod
    def _conferir_confirmacao(plano: QueryPlan, confirmacao: object) -> None:
        """O orçamento confirmado é o do plano, não outro número que a tela mostrou.

        Roda antes de a fonte ser aberta: a recusa não lê o catálogo, não grava e não emite evento.
        """
        esperado = {"meta": plano.meta, "orcamento": plano.orcamento}
        recebido = (
            {k: confirmacao.get(k) for k in esperado}
            if isinstance(confirmacao, Mapping) and set(confirmacao) == set(esperado)
            else None
        )
        if recebido is None or any(
            isinstance(v, bool) or v != esperado[k] for k, v in recebido.items()
        ):
            raise OrcamentoNaoConfirmado(
                "Confirme a meta e o orçamento do plano antes de a prospecção ler as fontes."
            )

    def _escolhidas(
        self, run: Prospeccao, manual: tuple[str, ...] | None
    ) -> tuple[str, ...]:
        """As identidades a escolher, na ordem da prévia. Recusa o que não é candidato desta prospecção."""
        if manual is None:
            todas = tuple(
                self._pro.identidades(self._ws, run.prospecting_run_id, "candidato")
            )
            if not todas:
                raise SelecaoInvalida("A prévia não tem candidato para selecionar.")
            return todas
        achadas = self._pro.obter_por_identidade(
            self._ws, run.prospecting_run_id, manual
        )
        if any(i not in achadas or achadas[i]["grupo"] != "candidato" for i in manual):
            raise SelecaoInvalida(
                "A seleção tem uma identidade que não é candidato desta prospecção."
            )
        return tuple(sorted(manual, key=lambda i: achadas[i]["posicao"]))

    def _repetida(
        self, run: Prospeccao, modo: str, escolhidas: tuple[str, ...]
    ) -> ResultadoDaSelecao:
        feitas = self._pro.listar_selecionados(self._ws, run.prospecting_run_id)
        if (
            run.modo_selecao != modo
            or tuple(f["identidade"] for f in feitas) != escolhidas
        ):
            raise SelecaoJaFeita(
                "Esta prospecção já foi selecionada de outro modo ou com outros candidatos."
            )
        return ResultadoDaSelecao(
            run.prospecting_run_id,
            run.plano_sha256,
            modo,
            tuple((f["identidade"], f["investigation_run_id"]) for f in feitas),
            criada=False,
        )

    def _criar_selecao(
        self, run: Prospeccao, modo: str, escolhidas: tuple[str, ...]
    ) -> ResultadoDaSelecao:
        em = instante_iso(self._agora())
        pares: list[tuple[str, str]] = []
        for identidade in escolhidas:
            execucao = self._gerar_id()
            self._exe.inserir_execucao(
                self._ws, execucao, "prospeccao", run.prospecting_run_id, em
            )
            self._eventos.registrar_criacao(
                self._ws, execucao, {"prospecting_run_id": run.prospecting_run_id}
            )
            pares.append((identidade, execucao))
        self._pro.registrar_selecao(
            self._ws, run.prospecting_run_id, modo=modo, escolhidos=pares, em=em
        )
        self._eventos.registrar(
            self._ws,
            run.prospecting_run_id,
            EVENTO_SELECIONADA,
            {
                "estado_anterior": "previa_pronta",
                "estado_novo": "selecionada",
                "modo": modo,
                "total_selecionados": len(pares),
                "plano_sha256": run.plano_sha256,
            },
            tipo_execucao=TIPO_EXECUCAO,
        )
        return ResultadoDaSelecao(
            run.prospecting_run_id, run.plano_sha256, modo, tuple(pares), criada=True
        )
