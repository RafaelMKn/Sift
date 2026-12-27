"""Grava e relê listas, entregas e bloqueios de contato (#320, parte 2 da #48).

As mudanças passam pelas regras de `lista` e `bloqueio`. A projeção acionável é calculada na leitura,
na mesma transação em que a qualificação vigente é consultada; nada dela é gravado.
Contrato: `docs/engenharia/listas.md`.
"""

from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from uuid import uuid4

from raio_x.empresas import Alvo, validar_workspace
from raio_x.erros import ReferenciaInexistente, RegistroImutavel
from raio_x.listas.armazenamento import ArmazenamentoListas, Linha, Posicao
from raio_x.listas.base import exigir, recusar
from raio_x.listas.bloqueio import (
    Bloqueio,
    ContatosDoAlvo,
    MotivoDoBloqueio,
    TipoDeBloqueio,
    desfazer_bloqueio,
    tipos_bloqueados,
)
from raio_x.listas.erros import CodigoDeRecusa, ListaRecusada
from raio_x.listas.lista import (
    Chave,
    DeliveryHistory,
    EstadoDaQualificacao,
    EventoDaLista,
    LeadAcionavel,
    LeadList,
    ListaComHistorico,
    ListMembership,
    MotivoDoHistorico,
    SituacaoDoLead,
    incluir,
    projetar_acionaveis,
    remover,
)

LIMITE_PADRAO = 500
LIMITE_MAXIMO = 2000
_MAXIMO_DO_TEXTO = 200


class ComEstado(Protocol):
    @property
    def estado(self) -> str: ...


# `HistoricoDeQualificacoes.vigente` serve aqui, sem este pacote importar a qualificação.
type Vigente = Callable[[str, Alvo, str], ComEstado | None]
# Workspace e alvo -> a Company dele (obrigatória para uma unidade) e os contatos de agora.
type ContatosAtuais = Callable[[str, Alvo], tuple[str | None, ContatosDoAlvo]]


@dataclass(frozen=True, slots=True)
class BloqueioGravado:
    """O bloqueio com quem bloqueou e quem desfez."""

    bloqueio: Bloqueio
    criado_por: str
    desfeito_por: str | None = None


@dataclass(frozen=True, slots=True)
class Projecao:
    """Uma página da projeção acionável.

    `nao_conferidos` são Leads que passariam, mas cujo contato não dá para conferir contra os
    bloqueios; o valor não vai junto. `proxima` é a chave a informar em `depois_de`, ou nulo no fim.
    """

    acionaveis: tuple[LeadAcionavel, ...]
    nao_conferidos: tuple[ListMembership, ...]
    proxima: Chave | None


@dataclass(frozen=True, slots=True)
class LeadDaPesquisa:
    """Um Lead presente na lista, qualificado ou não."""

    vinculo: ListMembership
    ja_entregue: bool


@dataclass(frozen=True, slots=True)
class Pagina[T]:
    """Itens de uma leitura paginada. `proxima` é o `depois_de` da página seguinte, ou nulo."""

    itens: tuple[T, ...]
    proxima: tuple[str | int, ...] | None


def _pagina[T](
    linhas: list[Linha],
    limite: int,
    montar: Callable[[Linha], T],
    colunas: tuple[str, ...],
) -> Pagina[T]:
    """`linhas` vêm com uma a mais que o limite quando ainda há o que ler."""
    dentro = linhas[:limite]
    proxima = None
    if len(linhas) > limite:
        proxima = tuple(dentro[-1][coluna] for coluna in colunas)
    with _lendo():
        return Pagina(tuple(map(montar, dentro)), proxima)


def _limite(limite: int) -> int:
    exigir(type(limite) is int and 1 <= limite <= LIMITE_MAXIMO)
    return limite


def _agora() -> datetime:
    return datetime.now(UTC)


def _novo_id() -> str:
    return uuid4().hex


def _texto(valor: object) -> str:
    """Texto curto, não vazio, que cabe em UTF-8; a recusa não repete o valor."""
    if not isinstance(valor, str) or not valor.strip() or len(valor) > _MAXIMO_DO_TEXTO:
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
    _codificavel(valor)
    return valor


def _codificavel(valor: str) -> None:
    """O erro do SQLite para texto que não cabe em UTF-8 traria o próprio texto."""
    try:
        valor.encode("utf-8")
    except UnicodeEncodeError:
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA) from None


def _posicao(chave: Chave) -> Posicao:
    return chave.alvo.tipo, chave.alvo.id, chave.escopo


@contextmanager
def _lendo() -> Iterator[None]:
    """Linha que não forma um objeto do Domínio é recusada, sem repetir o valor lido."""
    try:
        yield
    except (KeyError, TypeError, ValueError):
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA) from None


def _chave(x: Linha) -> Chave:
    return Chave(Alvo(x["alvo_tipo"], x["alvo_id"]), x["oferta_id"], x["escopo"])


def _vinculo(x: Linha) -> ListMembership:
    return ListMembership(
        x["workspace_id"],
        x["membership_id"],
        x["list_id"],
        _chave(x),
        bool(x["presente"]),
    )


def _evento(x: Linha) -> EventoDaLista:
    return EventoDaLista(
        x["workspace_id"],
        x["list_id"],
        x["membership_id"],
        _chave(x),
        bool(x["presente"]),
        MotivoDoHistorico(x["motivo"]),
        datetime.fromisoformat(x["em"]),
    )


def _gravado(x: Linha) -> BloqueioGravado:
    with _lendo():
        desfeito = x["desfeito_em"]
        return BloqueioGravado(
            Bloqueio(
                x["workspace_id"],
                x["bloqueio_id"],
                TipoDeBloqueio(x["tipo"]),
                x["valor"],
                MotivoDoBloqueio(x["motivo"]),
                datetime.fromisoformat(x["criado_em"]),
                None if desfeito is None else datetime.fromisoformat(desfeito),
            ),
            x["criado_por"],
            x["desfeito_por"],
        )


class ListasGravadas:
    """Listas, entregas e bloqueios de um banco. A qualificação e os contatos vêm de quem chama."""

    def __init__(
        self,
        armazenamento: ArmazenamentoListas,
        *,
        vigente: Vigente,
        contatos: ContatosAtuais,
        agora: Callable[[], datetime] = _agora,
        novo_id: Callable[[], str] = _novo_id,
    ) -> None:
        self._arm = armazenamento
        self._vigente = vigente
        self._contatos = contatos
        self._agora = agora
        self._novo_id = novo_id

    def _instante(self) -> datetime:
        return self._agora().astimezone(UTC)

    # ------------------------------------------------------------------ listas
    def gravar_lista(self, lista: LeadList) -> bool:
        """`False` se a lista já existe igual. Com outro conteúdo, `RegistroImutavel`."""
        exigir(isinstance(lista, LeadList))
        ws = validar_workspace(lista.workspace_id)
        linha = {
            "list_id": _texto(lista.list_id),
            "oferta_id": _texto(lista.oferta_id),
            "nome": _texto(lista.nome),
            "criada_em": lista.criada_em.astimezone(UTC).isoformat(),
        }
        with self._arm.escrevendo():
            existente = self._arm.obter_lista(ws, lista.list_id)
            if existente is None:
                self._arm.inserir_lista(ws, linha)
                return True
        if self._montar_lista(existente) != lista:
            raise RegistroImutavel("Já existe outra lista com este id.")
        return False

    def obter(self, workspace_id: str, list_id: str) -> ListaComHistorico | None:
        """A lista com todos os vínculos e o histórico."""
        ws = validar_workspace(workspace_id)
        with self._arm.lendo():
            linha = self._arm.obter_lista(ws, _texto(list_id))
            if linha is None:
                return None
            return self._agregado(ws, self._montar_lista(linha))

    def incluir(
        self,
        workspace_id: str,
        list_id: str,
        chave: Chave,
        *,
        motivo: MotivoDoHistorico,
    ) -> ListMembership:
        """Quem já está na lista não ganha evento; quem saiu volta no mesmo vínculo."""
        ws = validar_workspace(workspace_id)
        self._conferir_chave(chave)
        with self._arm.escrevendo():
            lista = self._lista(ws, _texto(list_id))
            atual = self._agregado(ws, lista, _posicao(chave))
            anterior = atual.vinculo(chave)
            novo = incluir(
                atual,
                chave,
                membership_id=anterior.membership_id if anterior else self._novo_id(),
                motivo=motivo,
                em=self._instante(),
            )
            return self._gravar_mudanca(atual, novo, chave)

    def remover(
        self,
        workspace_id: str,
        list_id: str,
        chave: Chave,
        *,
        motivo: MotivoDoHistorico,
    ) -> ListMembership:
        """Marca a saída; o vínculo e o histórico ficam."""
        ws = validar_workspace(workspace_id)
        self._conferir_chave(chave)
        with self._arm.escrevendo():
            lista = self._lista(ws, _texto(list_id))
            atual = self._agregado(ws, lista, _posicao(chave))
            novo = remover(atual, chave, motivo=motivo, em=self._instante())
            return self._gravar_mudanca(atual, novo, chave)

    def _gravar_mudanca(
        self, atual: ListaComHistorico, novo: ListaComHistorico, chave: Chave
    ) -> ListMembership:
        vinculo = novo.vinculo(chave)
        if (
            vinculo is None
        ):  # pragma: no cover - `incluir` e `remover` sempre o devolvem
            raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
        if novo is atual:
            return vinculo
        ws = vinculo.workspace_id
        if atual.vinculo(chave) is None:
            self._arm.inserir_vinculo(
                ws,
                {
                    "membership_id": _texto(vinculo.membership_id),
                    "list_id": vinculo.list_id,
                    "alvo_tipo": chave.alvo.tipo,
                    "alvo_id": chave.alvo.id,
                    "oferta_id": chave.oferta_id,
                    "escopo": chave.escopo,
                },
            )
        evento = novo.historico[-1]
        self._arm.inserir_evento(
            ws,
            vinculo.membership_id,
            presente=evento.presente,
            motivo=evento.motivo.value,
            em=evento.em.isoformat(),
        )
        return vinculo

    def _conferir_chave(self, chave: Chave) -> None:
        exigir(isinstance(chave, Chave))
        for valor in (chave.alvo.id, chave.oferta_id, chave.escopo):
            _texto(valor)

    def _montar_lista(self, x: Linha) -> LeadList:
        with _lendo():
            return LeadList(
                x["workspace_id"],
                x["list_id"],
                x["oferta_id"],
                x["nome"],
                datetime.fromisoformat(x["criada_em"]),
            )

    def _lista(self, ws: str, list_id: str) -> LeadList:
        linha = self._arm.obter_lista(ws, list_id)
        if linha is None:
            raise ReferenciaInexistente("A lista não existe neste Workspace.")
        return self._montar_lista(linha)

    def _agregado(
        self, ws: str, lista: LeadList, posicao: Posicao | None = None
    ) -> ListaComHistorico:
        vinculos = self._arm.listar_vinculos(ws, lista.list_id, posicao)
        eventos = self._arm.listar_eventos(ws, lista.list_id, posicao)
        with _lendo():
            return ListaComHistorico(
                lista,
                tuple(map(_vinculo, vinculos)),
                tuple(map(_evento, eventos)),
            )

    def criar_lista(
        self, workspace_id: str, list_id: str | None, oferta_id: str, nome: str
    ) -> tuple[LeadList, bool]:
        """Cria com o instante de agora. Repetir o mesmo id, oferta e nome não cria outra."""
        ws = validar_workspace(workspace_id)
        id_ = self._novo_id() if list_id is None else _texto(list_id)
        with self._arm.escrevendo():
            linha = self._arm.obter_lista(ws, id_)
            if linha is not None:
                atual = self._montar_lista(linha)
                if (atual.oferta_id, atual.nome) != (oferta_id, nome):
                    raise RegistroImutavel("Já existe outra lista com este id.")
                return atual, False
            nova = LeadList(ws, id_, oferta_id, nome, self._instante())
            self.gravar_lista(nova)
            return nova, True

    def cabecalho(self, workspace_id: str, list_id: str) -> LeadList:
        """Só a lista, sem vínculos; lista que não existe é `ReferenciaInexistente`."""
        ws = validar_workspace(workspace_id)
        return self._lista(ws, _texto(list_id))

    def listas(
        self,
        workspace_id: str,
        *,
        limite: int,
        depois_de: tuple[str, str] | None = None,
    ) -> Pagina[LeadList]:
        """Por data de criação."""
        ws = validar_workspace(workspace_id)
        linhas = self._arm.paginar_listas(ws, depois_de, _limite(limite) + 1)
        return _pagina(linhas, limite, self._montar_lista, ("criada_em", "list_id"))

    def pesquisa(
        self,
        workspace_id: str,
        list_id: str,
        *,
        limite: int,
        depois_de: Posicao | None = None,
    ) -> Pagina[LeadDaPesquisa]:
        """Todos os Leads presentes na lista, qualificados ou não, em ordem de alvo e escopo."""
        ws = validar_workspace(workspace_id)

        def montar(x: Linha) -> LeadDaPesquisa:
            return LeadDaPesquisa(
                _vinculo(x | {"presente": True}), x["entregue_em"] is not None
            )

        with self._arm.lendo():
            lista = self._lista(ws, _texto(list_id))
            linhas = self._arm.listar_presentes(
                ws, lista.list_id, depois_de, _limite(limite) + 1
            )
            return _pagina(linhas, limite, montar, ("alvo_tipo", "alvo_id", "escopo"))

    def historico_da_lista(
        self,
        workspace_id: str,
        list_id: str,
        *,
        limite: int,
        depois_de: tuple[str, str, str, str, int] | None = None,
    ) -> Pagina[EventoDaLista]:
        """Entradas e saídas, da mais antiga à mais nova."""
        ws = validar_workspace(workspace_id)
        with self._arm.lendo():
            lista = self._lista(ws, _texto(list_id))
            linhas = self._arm.paginar_eventos(
                ws, lista.list_id, depois_de, _limite(limite) + 1
            )
            colunas = ("em", "alvo_tipo", "alvo_id", "escopo", "sequencia")
            return _pagina(linhas, limite, _evento, colunas)

    # ------------------------------------------------------------------ em lote
    def incluir_varios(
        self,
        workspace_id: str,
        list_id: str,
        leads: Sequence[tuple[Alvo, str]],
        *,
        motivo: MotivoDoHistorico,
    ) -> tuple[tuple[ListMembership, ...], int]:
        """Todos ou nenhum. `leads` são pares de alvo e escopo; devolve também quantos mudaram."""
        return self._em_lote(workspace_id, list_id, leads, self.incluir, motivo)

    def remover_varios(
        self,
        workspace_id: str,
        list_id: str,
        leads: Sequence[tuple[Alvo, str]],
        *,
        motivo: MotivoDoHistorico,
    ) -> tuple[tuple[ListMembership, ...], int]:
        """Como `incluir_varios`, para a saída."""
        return self._em_lote(workspace_id, list_id, leads, self.remover, motivo)

    def _em_lote(
        self,
        workspace_id: str,
        list_id: str,
        leads: Sequence[tuple[Alvo, str]],
        operar: Callable[..., ListMembership],
        motivo: MotivoDoHistorico,
    ) -> tuple[tuple[ListMembership, ...], int]:
        ws = validar_workspace(workspace_id)
        feitos: list[ListMembership] = []
        mudaram = 0
        with self._arm.escrevendo():
            oferta = self._lista(ws, _texto(list_id)).oferta_id
            for alvo, escopo in dict.fromkeys(leads):
                chave = Chave(alvo, oferta, escopo)
                posicao = _posicao(chave)
                antes = len(self._arm.listar_eventos(ws, list_id, posicao))
                feitos.append(operar(ws, list_id, chave, motivo=motivo))
                mudaram += len(self._arm.listar_eventos(ws, list_id, posicao)) - antes
        return tuple(feitos), mudaram

    def registrar_entregas(
        self, workspace_id: str, list_id: str, leads: Sequence[tuple[Alvo, str]]
    ) -> tuple[DeliveryHistory, ...]:
        """Todas ou nenhuma, de Leads que estão ou já estiveram na lista."""
        ws = validar_workspace(workspace_id)
        with self._arm.escrevendo():
            oferta = self._lista(ws, _texto(list_id)).oferta_id
            feitas = []
            for alvo, escopo in dict.fromkeys(leads):
                chave = Chave(alvo, oferta, escopo)
                self._conferir_chave(chave)
                if not self._arm.listar_vinculos(ws, list_id, _posicao(chave)):
                    raise recusar(CodigoDeRecusa.VINCULO_AUSENTE)
                feitas.append(self.registrar_entrega(ws, chave))
            return tuple(feitas)

    # ------------------------------------------------------------------ entrega
    def registrar_entrega(self, workspace_id: str, chave: Chave) -> DeliveryHistory:
        """A primeira entrega de cada chave fica; repetir devolve a que já existe."""
        ws = validar_workspace(workspace_id)
        self._conferir_chave(chave)
        with self._arm.escrevendo():
            linha = self._arm.obter_entrega(ws, chave.oferta_id, _posicao(chave))
            if linha is not None:
                with _lendo():
                    return DeliveryHistory(
                        ws, chave, datetime.fromisoformat(linha["entregue_em"])
                    )
            nova = DeliveryHistory(ws, chave, self._instante())
            self._arm.inserir_entrega(
                ws,
                {
                    "alvo_tipo": chave.alvo.tipo,
                    "alvo_id": chave.alvo.id,
                    "oferta_id": chave.oferta_id,
                    "escopo": chave.escopo,
                    "entregue_em": nova.entregue_em.isoformat(),
                },
            )
            return nova

    # ------------------------------------------------------------------ bloqueio
    def bloquear(
        self,
        workspace_id: str,
        tipo: TipoDeBloqueio,
        valor: str,
        motivo: MotivoDoBloqueio,
        *,
        autor: str,
    ) -> Bloqueio:
        """Guarda o valor normalizado. Se o contato já está bloqueado, devolve o bloqueio ativo."""
        ws = validar_workspace(workspace_id)
        _texto(autor)
        with self._arm.escrevendo():
            novo = Bloqueio(ws, self._novo_id(), tipo, valor, motivo, self._instante())
            _codificavel(novo.valor)
            ativo = self._arm.obter_bloqueio_ativo(ws, novo.tipo.value, novo.valor)
            if ativo is not None:
                return _gravado(ativo).bloqueio
            self._arm.inserir_bloqueio(
                ws,
                {
                    "bloqueio_id": novo.bloqueio_id,
                    "tipo": novo.tipo.value,
                    "valor": novo.valor,
                    "motivo": novo.motivo.value,
                    "criado_em": novo.criado_em.isoformat(),
                    "criado_por": autor,
                },
            )
            return novo

    def desfazer(self, workspace_id: str, bloqueio_id: str, *, autor: str) -> Bloqueio:
        """Grava quem desfez e quando. Desfazer de novo mantém o primeiro."""
        ws = validar_workspace(workspace_id)
        _texto(autor)
        with self._arm.escrevendo():
            linha = self._arm.obter_bloqueio(ws, _texto(bloqueio_id))
            if linha is None:
                raise ReferenciaInexistente("O bloqueio não existe neste Workspace.")
            atual = _gravado(linha).bloqueio
            desfeito = desfazer_bloqueio(atual, em=self._instante())
            if desfeito.desfeito_em is not None and atual.ativo:
                self._arm.desfazer_bloqueio(
                    ws, bloqueio_id, em=desfeito.desfeito_em.isoformat(), por=autor
                )
            return desfeito

    def historico_de_bloqueios(self, workspace_id: str) -> tuple[BloqueioGravado, ...]:
        """Todos, inclusive os desfeitos, por data de criação."""
        ws = validar_workspace(workspace_id)
        return tuple(map(_gravado, self._arm.listar_bloqueios(ws)))

    def bloqueio(self, workspace_id: str, bloqueio_id: str) -> BloqueioGravado:
        """Um bloqueio, com quem bloqueou e quem desfez."""
        ws = validar_workspace(workspace_id)
        linha = self._arm.obter_bloqueio(ws, _texto(bloqueio_id))
        if linha is None:
            raise ReferenciaInexistente("O bloqueio não existe neste Workspace.")
        return _gravado(linha)

    def pagina_de_bloqueios(
        self,
        workspace_id: str,
        *,
        limite: int,
        depois_de: tuple[str, str] | None = None,
    ) -> Pagina[BloqueioGravado]:
        """O histórico de bloqueios, uma página por vez."""
        ws = validar_workspace(workspace_id)
        linhas = self._arm.paginar_bloqueios(ws, depois_de, _limite(limite) + 1)
        return _pagina(linhas, limite, _gravado, ("criado_em", "bloqueio_id"))

    # ------------------------------------------------------------------ empresa do Lead
    def linhas_das_empresas(
        self,
        workspace_id: str,
        alvos: Sequence[tuple[str, str]],
        campos: Sequence[str],
        fonte_restrita: Callable[[str], bool],
    ) -> dict[str, list[Linha]]:
        """O que está gravado sobre as donas dos alvos `(tipo, id)`, numa leitura só por página."""
        ws = validar_workspace(workspace_id)
        return self._arm.ler_empresas_dos_alvos(ws, alvos, campos, fonte_restrita)

    # ------------------------------------------------------------------ projeção
    def projetar(
        self,
        workspace_id: str,
        list_id: str,
        *,
        limite: int = LIMITE_PADRAO,
        depois_de: Chave | None = None,
    ) -> Projecao:
        """Examina até `limite` Leads presentes na lista, a partir de `depois_de`.

        Uma página pode vir com menos acionáveis que o limite e ainda ter `proxima`.
        """
        ws = validar_workspace(workspace_id)
        exigir(type(limite) is int and 1 <= limite <= LIMITE_MAXIMO)
        if depois_de is not None:
            self._conferir_chave(depois_de)
        with self._arm.lendo():
            lista = self._lista(ws, _texto(list_id))
            linhas = self._arm.listar_presentes(
                ws,
                lista.list_id,
                None if depois_de is None else _posicao(depois_de),
                limite + 1,
            )
            return self._projetar(ws, lista, linhas[:limite], len(linhas) > limite)

    def _projetar(
        self, ws: str, lista: LeadList, linhas: list[Linha], ha_mais: bool
    ) -> Projecao:
        # Montados uma vez por leitura, e não por Lead.
        bloqueios = tuple(
            _gravado(x).bloqueio for x in self._arm.listar_bloqueios(ws, so_ativos=True)
        )
        membros: list[ListMembership] = []
        situacoes: dict[Alvo, SituacaoDoLead] = {}
        entregas: list[DeliveryHistory] = []
        nao_conferidos: list[ListMembership] = []
        for linha in linhas:
            with _lendo():
                vinculo = _vinculo(linha | {"presente": True})
                if linha["entregue_em"] is not None:
                    entregue = datetime.fromisoformat(linha["entregue_em"])
                    entregas.append(DeliveryHistory(ws, vinculo.chave, entregue))
            alvo = vinculo.chave.alvo
            qualificacao = self._vigente(ws, alvo, lista.oferta_id)
            if (
                qualificacao is None
                or qualificacao.estado != EstadoDaQualificacao.ACTIONABLE
            ):
                continue
            company_id, contatos = self._contatos(ws, alvo)
            try:
                # Pelo id primeiro: quem já está bloqueado não precisa ter o contato conferido.
                if tipos_bloqueados(bloqueios, ws, alvo, company_id=company_id):
                    continue
                tipos_bloqueados((), ws, alvo, company_id=company_id, contatos=contatos)
            except ListaRecusada:
                nao_conferidos.append(vinculo)
                continue
            membros.append(vinculo)
            situacoes[alvo] = SituacaoDoLead(
                ws,
                alvo,
                lista.oferta_id,
                EstadoDaQualificacao.ACTIONABLE,
                company_id,
                contatos,
            )
        acionaveis = projetar_acionaveis(
            ListaComHistorico(lista, tuple(membros)),
            situacoes=situacoes.values(),
            bloqueios=bloqueios,
            entregas=entregas,
        )
        proxima = _chave(linhas[-1]) if ha_mais else None
        return Projecao(acionaveis, tuple(nao_conferidos), proxima)
