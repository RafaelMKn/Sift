"""Grava e relê ICP, política e qualificação, com histórico (#319, parte 2 da #46).

A gravação avalia os gates pelas regras, em vez de aceitar um resultado pronto. A leitura refaz os
objetos pelas mesmas regras, e a linha que não confere é recusada. `stale` nunca é gravado: a leitura
vigente o calcula com o relógio, o ICP e a política ativos e as referências atuais.
Contrato: `docs/engenharia/qualificacao.md`.
"""

import hashlib
import json
import re
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from uuid import uuid4

from raio_x.empresas import Alvo, validar_workspace
from raio_x.erros import ReferenciaInexistente, RegistroImutavel
from raio_x.observacoes import Linha
from raio_x.qualificacao.armazenamento import (
    ArmazenamentoQualificacoes,
    LinhasDaQualificacao,
    TipoDeVersao,
)
from raio_x.qualificacao.erros import CodigoDeRecusa
from raio_x.qualificacao.regras import conferir_validade, qualificar
from raio_x.qualificacao.tipos import (
    CodigoDoGate,
    Dado,
    DadoDeFit,
    DadoDeIcp,
    EntradaDaQualificacao,
    Estado,
    Gate,
    GateResult,
    Icp,
    Qualification,
    QualificationPolicy,
    Referencia,
    Resultado,
    TipoDeReferencia,
    conferir_alvo,
    exigir,
    instante,
    recusar,
)

# Muda quando a mesma entrada puder dar outro resultado.
VERSAO_DAS_REGRAS = 1
MAXIMO_DO_AUTOR = 200
# O maior INTEGER do SQLite.
MAIOR_INTEIRO = 2**63 - 1
_SHA256 = re.compile(r"[0-9a-f]{64}")
# Tipo da referência -> tabela e coluna do id.
_TABELA_DA_REFERENCIA = {
    TipoDeReferencia.CLAIM: ("gate_result_claim", "claim_id"),
    TipoDeReferencia.EVIDENCE: ("gate_result_evidencia", "evidence_id"),
}

# Recebe o Workspace e as referências citadas; devolve as que ainda existem, com a marca de agora.
type ReferenciasAtuais = Callable[[str, tuple[Referencia, ...]], Iterable[Referencia]]


@dataclass(frozen=True, slots=True)
class Ativacao:
    """Quem pôs uma versão de ICP ou de política em uso, e quando."""

    id: str
    versao: int
    autor: str
    em: datetime


@dataclass(frozen=True, slots=True)
class Registro:
    """`criada` é falso quando a mesma entrada já estava gravada."""

    qualificacao: Qualification
    criada: bool


@dataclass(frozen=True, slots=True)
class Acionaveis:
    """`unidades_acionaveis` conta alvos; `leads_acionaveis`, pares de alvo e oferta."""

    unidades_acionaveis: int
    leads_acionaveis: int


def _novo_id() -> str:
    return uuid4().hex


def _texto(valor: object) -> str:
    """Texto não vazio que cabe em UTF-8; sem isso, o SQLite não o guarda nem o procura."""
    if not isinstance(valor, str) or not valor.strip():
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
    try:
        valor.encode("utf-8")
    except UnicodeEncodeError:
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA) from None
    return valor


def _conferir_linha(linha: Linha) -> None:
    """Os objetos do Domínio aceitam texto e inteiro que não cabem no banco; a gravação, não."""
    for valor in linha.values():
        if isinstance(valor, int):
            exigir(valor <= MAIOR_INTEIRO)
        else:
            _texto(valor)


@contextmanager
def _lendo() -> Iterator[None]:
    """Linha que não forma um objeto do Domínio é recusada, sem repetir o valor lido."""
    try:
        yield
    except (KeyError, TypeError, ValueError):
        raise recusar(CodigoDeRecusa.LINHA_ADULTERADA) from None


def _sha256(conteudo: object) -> str:
    canonico = json.dumps(conteudo, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonico.encode("ascii")).hexdigest()


def _ordenadas(referencias: Iterable[Referencia]) -> list[tuple[str, str, str]]:
    return sorted({(r.tipo.value, r.id, r.marca) for r in referencias})


def _canonico(dado: Dado | DadoDeFit | DadoDeIcp | None) -> object:
    """O dado de um gate sem o que não muda a decisão: ordem e repetição."""
    if dado is None:
        return None
    if isinstance(dado, DadoDeIcp):
        avaliados = {
            json.dumps([c.criterio_id, c.atendido, _ordenadas(c.referencias)])
            for c in dado.criterios
        }
        return [dado.bloqueado, sorted(avaliados)]
    valor = dado.nota if isinstance(dado, DadoDeFit) else dado.atendido
    return [dado.bloqueado, valor, _ordenadas(dado.referencias)]


def _chave_da_entrada(
    entrada: EntradaDaQualificacao, qualificacao: Qualification
) -> str:
    """Hash de tudo o que entrou na decisão, com a validade: evidência renovada é entrada nova."""
    icp, politica = qualificacao.icp, qualificacao.politica
    return _sha256(
        {
            "regras": VERSAO_DAS_REGRAS,
            "alvo": [entrada.alvo.tipo, entrada.alvo.id],
            "oferta": entrada.oferta_id,
            "icp": [icp.icp_id, icp.versao],
            "politica": [politica.policy_id, politica.versao],
            "gates": [_canonico(getattr(entrada, g.value)) for g in Gate],
            "valida_ate": _texto_da_validade(qualificacao),
        }
    )


def _texto_da_validade(qualificacao: Qualification) -> str:
    if qualificacao.valida_ate is None:
        raise recusar(CodigoDeRecusa.DATA_INVALIDA)
    return qualificacao.valida_ate.isoformat()


def _conteudo_do_icp(icp: Icp) -> Linha:
    return {
        "obrigatorios": json.dumps(icp.obrigatorios, ensure_ascii=False),
        "impeditivos": json.dumps(icp.impeditivos, ensure_ascii=False),
        "opcionais": json.dumps(icp.opcionais, ensure_ascii=False),
    }


def _conteudo_da_politica(politica: QualificationPolicy) -> Linha:
    return {"limiar_de_fit": politica.limiar_de_fit}


def _impressao(
    linhas: LinhasDaQualificacao, icp: Icp, politica: QualificationPolicy
) -> str:
    """SHA-256 de todas as linhas, fora a própria impressão, e do conteúdo do ICP e da política."""
    return _sha256(
        {
            "icp": _conteudo_do_icp(icp),
            "politica": _conteudo_da_politica(politica),
            "linhas": {
                tabela: sorted(
                    json.dumps(
                        {c: v for c, v in x.items() if c != "conteudo_sha256"},
                        sort_keys=True,
                    )
                    for x in lista
                )
                for tabela, lista in linhas.items()
            },
        }
    )


def _linhas(qualificacao: Qualification, chave: str) -> LinhasDaQualificacao:
    ws, qualification_id = qualificacao.workspace_id, qualificacao.qualification_id
    linhas: LinhasDaQualificacao = {
        "gate_result": [],
        "gate_result_claim": [],
        "gate_result_evidencia": [],
        "qualification": [
            {
                "workspace_id": ws,
                "qualification_id": qualification_id,
                "alvo_tipo": qualificacao.alvo.tipo,
                "alvo_id": qualificacao.alvo.id,
                "oferta_id": qualificacao.oferta_id,
                "icp_id": qualificacao.icp.icp_id,
                "icp_versao": qualificacao.icp.versao,
                "policy_id": qualificacao.politica.policy_id,
                "policy_versao": qualificacao.politica.versao,
                "chave_da_entrada": chave,
                "estado": qualificacao.estado.value,
                "criada_em": qualificacao.criada_em.isoformat(),
                "valida_ate": _texto_da_validade(qualificacao),
            }
        ],
    }
    for g in qualificacao.gates:
        do_gate = {"workspace_id": ws, "gate_result_id": f"{qualification_id}-{g.gate}"}
        linhas["gate_result"].append(
            {
                **do_gate,
                "qualification_id": qualification_id,
                "gate": g.gate.value,
                "resultado": g.resultado.value,
                "codigo": g.codigo.value,
            }
        )
        for ref in g.referencias:
            tabela, coluna = _TABELA_DA_REFERENCIA[ref.tipo]
            linhas[tabela].append({**do_gate, coluna: ref.id, "marca": ref.marca})
    linhas["qualification"][0]["conteudo_sha256"] = _impressao(
        linhas, qualificacao.icp, qualificacao.politica
    )
    return linhas


def _gates(linhas: LinhasDaQualificacao) -> tuple[GateResult, ...]:
    citadas: dict[str, list[Referencia]] = {}
    for tipo, (tabela, coluna) in _TABELA_DA_REFERENCIA.items():
        for x in linhas[tabela]:
            citadas.setdefault(x["gate_result_id"], []).append(
                Referencia(tipo, x[coluna], x["marca"])
            )
    por_gate = {
        Gate(x["gate"]): GateResult(
            Gate(x["gate"]),
            Resultado(x["resultado"]),
            CodigoDoGate(x["codigo"]),
            tuple(sorted(citadas.get(x["gate_result_id"], ()))),
        )
        for x in linhas["gate_result"]
    }
    return tuple(por_gate[g] for g in Gate)


class HistoricoDeQualificacoes:
    """ICP, política e qualificações de um banco.

    `referencias_atuais` diz como está agora cada Claim ou Evidence citada; quem monta a entrada e
    escolhe as marcas a fornece. O relógio também vem de quem chama.
    """

    def __init__(
        self,
        armazenamento: ArmazenamentoQualificacoes,
        referencias_atuais: ReferenciasAtuais,
        *,
        agora: Callable[[], datetime],
        novo_id: Callable[[], str] = _novo_id,
    ) -> None:
        self._arm = armazenamento
        self._referencias_atuais = referencias_atuais
        self._agora = agora
        self._novo_id = novo_id

    # ------------------------------------------------------------------ ICP e política
    def gravar_icp(self, icp: Icp) -> bool:
        """`False` se a versão já existe igual. Com outro conteúdo, `RegistroImutavel`."""
        exigir(isinstance(icp, Icp), CodigoDeRecusa.ICP_INVALIDO)
        return self._gravar_versao(
            "icp",
            icp,
            (icp.workspace_id, icp.icp_id, icp.versao),
            _conteudo_do_icp(icp),
        )

    def gravar_politica(self, politica: QualificationPolicy) -> bool:
        """`False` se a versão já existe igual. Com outro conteúdo, `RegistroImutavel`."""
        exigir(
            isinstance(politica, QualificationPolicy), CodigoDeRecusa.POLITICA_INVALIDA
        )
        return self._gravar_versao(
            "politica",
            politica,
            (politica.workspace_id, politica.policy_id, politica.versao),
            _conteudo_da_politica(politica),
        )

    def _gravar_versao(
        self,
        tipo: TipoDeVersao,
        novo: Icp | QualificationPolicy,
        chave: tuple[str, str, int],
        conteudo: Linha,
    ) -> bool:
        ws, id_, versao = chave
        validar_workspace(ws)
        dados = conteudo | {"criado_em": instante(self._agora()).isoformat()}
        _conferir_linha({"id": id_, "versao": versao} | dados)
        criada = self._arm.inserir_versao(ws, tipo, id_, versao, dados)
        gravado = (self._icp if tipo == "icp" else self._politica)(ws, id_, versao)
        if gravado != novo:
            raise RegistroImutavel(
                "Esta versão já existe com outro conteúdo; crie outra versão."
            )
        return criada

    def ativar_icp(
        self, workspace_id: str, icp_id: str, versao: int, *, autor: str
    ) -> Ativacao:
        """Põe a versão em uso no Workspace e devolve a ativação que vale."""
        return self._ativar("icp", workspace_id, icp_id, versao, autor)

    def ativar_politica(
        self, workspace_id: str, policy_id: str, versao: int, *, autor: str
    ) -> Ativacao:
        """Põe a versão em uso no Workspace e devolve a ativação que vale."""
        return self._ativar("politica", workspace_id, policy_id, versao, autor)

    def _ativar(
        self, tipo: TipoDeVersao, workspace_id: str, id_: str, versao: int, autor: str
    ) -> Ativacao:
        ws = validar_workspace(workspace_id)
        exigir(type(versao) is int and 1 <= versao <= MAIOR_INTEIRO)
        exigir(len(_texto(autor)) <= MAXIMO_DO_AUTOR)
        em = instante(self._agora()).isoformat()
        self._arm.ativar(ws, tipo, _texto(id_), versao, autor=autor, em=em)
        return self._ativacoes(tipo, ws)[-1]

    def ativacoes_do_icp(self, workspace_id: str) -> tuple[Ativacao, ...]:
        """Por ordem de gravação; a última é a ativa."""
        return self._ativacoes("icp", validar_workspace(workspace_id))

    def ativacoes_da_politica(self, workspace_id: str) -> tuple[Ativacao, ...]:
        """Por ordem de gravação; a última é a ativa."""
        return self._ativacoes("politica", validar_workspace(workspace_id))

    def _ativacoes(self, tipo: TipoDeVersao, ws: str) -> tuple[Ativacao, ...]:
        linhas = self._arm.listar_ativacoes(ws, tipo)
        with _lendo():
            return tuple(
                Ativacao(
                    x["id"], x["versao"], x["autor"], datetime.fromisoformat(x["em"])
                )
                for x in linhas
            )

    def icp_ativo(self, workspace_id: str) -> Icp | None:
        ativacoes = self.ativacoes_do_icp(workspace_id)
        if not ativacoes:
            return None
        return self._icp(workspace_id, ativacoes[-1].id, ativacoes[-1].versao)

    def politica_ativa(self, workspace_id: str) -> QualificationPolicy | None:
        ativacoes = self.ativacoes_da_politica(workspace_id)
        if not ativacoes:
            return None
        return self._politica(workspace_id, ativacoes[-1].id, ativacoes[-1].versao)

    def _versao(self, ws: str, tipo: TipoDeVersao, id_: str, versao: int) -> Linha:
        linha = self._arm.obter_versao(ws, tipo, id_, versao)
        if linha is None:
            raise recusar(CodigoDeRecusa.LINHA_ADULTERADA)
        return linha

    def _icp(self, ws: str, icp_id: str, versao: int) -> Icp:
        x = self._versao(ws, "icp", icp_id, versao)
        with _lendo():
            return Icp(
                ws,
                x["id"],
                x["versao"],
                tuple(json.loads(x["obrigatorios"])),
                tuple(json.loads(x["impeditivos"])),
                tuple(json.loads(x["opcionais"])),
            )

    def _politica(self, ws: str, policy_id: str, versao: int) -> QualificationPolicy:
        x = self._versao(ws, "politica", policy_id, versao)
        with _lendo():
            return QualificationPolicy(ws, x["id"], x["versao"], x["limiar_de_fit"])

    # ------------------------------------------------------------------ qualificação
    def qualificar(
        self,
        entrada: EntradaDaQualificacao,
        icp: Icp,
        politica: QualificationPolicy,
        *,
        valida_ate: datetime,
        investigation_run_id: str,
    ) -> Registro:
        """Avalia os gates e grava o resultado, ligado à execução.

        O ICP e a política são os ativos. `valida_ate` vem das evidências, não do relógio: ele entra
        na chave, e um prazo calculado na hora criaria uma linha a cada repetição. Com a mesma
        entrada, devolve a qualificação que já existe, que volta a ser a vigente se não era.
        """
        nova = qualificar(
            entrada,
            icp,
            politica,
            qualification_id=self._novo_id(),
            em=self._agora(),
            valida_ate=valida_ate,
        )
        ws = validar_workspace(nova.workspace_id)
        exigir(
            all(_SHA256.fullmatch(r.marca) for r in nova.referencias),
            CodigoDeRecusa.MARCA_INVALIDA,
        )
        exigir(
            (icp, politica) == (self.icp_ativo(ws), self.politica_ativa(ws)),
            CodigoDeRecusa.VERSAO_INATIVA,
        )
        linhas = _linhas(nova, _chave_da_entrada(entrada, nova))
        for lista in linhas.values():
            for linha in lista:
                _conferir_linha(linha)
        qualification_id, criada = self._arm.gravar_qualificacao(
            ws,
            linhas,
            investigation_run_id=_texto(investigation_run_id),
            em=nova.criada_em.isoformat(),
        )
        return Registro(self._existente(ws, qualification_id), criada)

    def obter(self, workspace_id: str, qualification_id: str) -> Qualification | None:
        """A qualificação como foi gravada. Se ela ainda vale, só `vigente` diz."""
        return self._ler(validar_workspace(workspace_id), _texto(qualification_id))

    def historico(
        self, workspace_id: str, alvo: Alvo, oferta_id: str
    ) -> tuple[Qualification, ...]:
        """Todas as do alvo para a oferta, como foram gravadas; a última é a vigente."""
        ws = validar_workspace(workspace_id)
        return tuple(self._existente(ws, i) for i in self._ids_de(ws, alvo, oferta_id))

    def vigente(
        self, workspace_id: str, alvo: Alvo, oferta_id: str
    ) -> Qualification | None:
        """A última do alvo para a oferta, com `stale` calculado agora."""
        ws = validar_workspace(workspace_id)
        conferidas = self._conferidas(ws, self._ids_de(ws, alvo, oferta_id)[-1:])
        return conferidas[0] if conferidas else None

    def vigentes_da_prospeccao(
        self, workspace_id: str, prospecting_run_id: str
    ) -> tuple[Qualification, ...]:
        """A vigente de cada alvo e oferta que a prospecção qualificou, com `stale` calculado agora.

        A vigente pode ter vindo de outra prospecção.
        """
        ws = validar_workspace(workspace_id)
        ids = self._arm.listar_vigentes(ws, _texto(prospecting_run_id))
        if ids is None:
            raise ReferenciaInexistente("A prospecção não existe neste Workspace.")
        return self._conferidas(ws, ids)

    def contar_acionaveis(
        self, workspace_id: str, prospecting_run_id: str
    ) -> Acionaveis:
        """Quantas unidades a prospecção tem acionáveis agora. Cada uma conta uma vez."""
        acionaveis = [
            q
            for q in self.vigentes_da_prospeccao(workspace_id, prospecting_run_id)
            if q.estado is Estado.ACTIONABLE
        ]
        return Acionaveis(len({q.alvo for q in acionaveis}), len(acionaveis))

    def _ids_de(self, ws: str, alvo: Alvo, oferta_id: str) -> list[str]:
        conferir_alvo(alvo)
        return self._arm.listar_qualificacoes(
            ws, alvo.tipo, _texto(alvo.id), _texto(oferta_id)
        )

    def _existente(self, ws: str, qualification_id: str) -> Qualification:
        lida = self._ler(ws, qualification_id)
        if lida is None:
            raise recusar(CodigoDeRecusa.LINHA_ADULTERADA)
        return lida

    def _conferidas(self, ws: str, ids: list[str]) -> tuple[Qualification, ...]:
        if not ids:
            return ()
        icp, politica = self.icp_ativo(ws), self.politica_ativa(ws)
        if icp is None or politica is None:
            # Só se grava com os dois ativos, e ativação não se apaga.
            raise recusar(CodigoDeRecusa.LINHA_ADULTERADA)
        agora = instante(self._agora())
        return tuple(
            conferir_validade(
                q,
                icp=icp,
                politica=politica,
                referencias=self._referencias_atuais(ws, q.referencias),
                # Relógio atrasado não torna a qualificação ilegível.
                em=max(agora, q.criada_em),
            )
            for q in (self._existente(ws, i) for i in ids)
        )

    def _ler(self, ws: str, qualification_id: str) -> Qualification | None:
        linhas = self._arm.obter_qualificacao(ws, qualification_id)
        if linhas is None:
            return None
        with _lendo():
            return self._refazer(ws, linhas)

    def _refazer(self, ws: str, linhas: LinhasDaQualificacao) -> Qualification:
        (x,) = linhas["qualification"]
        icp = self._icp(ws, x["icp_id"], x["icp_versao"])
        politica = self._politica(ws, x["policy_id"], x["policy_versao"])
        lida = Qualification(
            workspace_id=ws,
            qualification_id=x["qualification_id"],
            alvo=Alvo(x["alvo_tipo"], x["alvo_id"]),
            oferta_id=x["oferta_id"],
            icp=icp,
            politica=politica,
            gates=_gates(linhas),
            criada_em=datetime.fromisoformat(x["criada_em"]),
            valida_ate=datetime.fromisoformat(x["valida_ate"]),
        )
        exigir(
            lida.estado.value == x["estado"]
            and _impressao(linhas, icp, politica) == x["conteudo_sha256"],
            CodigoDeRecusa.LINHA_ADULTERADA,
        )
        return lida
