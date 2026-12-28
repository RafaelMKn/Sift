"""Casos de uso de evidências (#200, parte 1 da #41). Camada Domínio, sem SQL, IA nem rede.

O armazenamento (`ArmazenamentoEvidencias`), a leitura de `observacoes`
(`LeituraDeObservacoes`), o relógio, o gerador de ids, a política de fonte restrita e o
`ValidadorSemantico` entram por injeção. Tudo é conferido **antes** da primeira gravação, e
toda referência inexistente ou de outro Workspace falha fechado com `ReferenciaInexistente`,
sem repetir o valor recebido.
"""

import hashlib
import hmac
import html
import json
import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from urllib.parse import unquote
from uuid import uuid4

from raio_x.empresas import (
    Alvo,
    Gravacao,
    alvo_valido,
    exigir,
    texto_obrigatorio,
    validar_workspace,
)
from raio_x.erros import ConflitoDeIdentidade, ReferenciaInexistente, RegistroImutavel
from raio_x.evidencias.armazenamento import (
    ArmazenamentoEvidencias,
    LeituraDeObservacoes,
)
from raio_x.evidencias.erros import (
    ConteudoDivergente,
    EvidenciaInvalida,
    TrechoNaoEncontrado,
    VereditoInvalido,
)
from raio_x.evidencias.estado import (
    aceita_varios_valores,
    derivar_estado,
    em_conflito,
    estado_antes_do_frescor,
    estado_com_frescor,
    evidencias_substituidas,
    sustentam,
)
from raio_x.evidencias.relevancia import (
    Decisao,
    ValidadorSemantico,
    normalizar,
    relevancia_deterministica,
)
from raio_x.evidencias.tipos import (
    Claim,
    Dimensao,
    Evidence,
    EvidenceRef,
    EvidenciaDoClaim,
    Metodo,
    Natureza,
    Revisao,
    SituacaoDoClaim,
    SituacaoPorPolitica,
    TipoEvidencia,
    Veredito,
    VersaoDoClaim,
)
from raio_x.frescor import FrescorRecusado, PoliticaFrescor, Situacao
from raio_x.mascara_cpf import mascarar_cpf_no_nome
from raio_x.observacoes import Linha
from raio_x.site.extracao import (
    LIMITE_TRECHO,
    ExtracaoInvalida,
    campos_da_empresa,
    extrair,
)
from raio_x.verificacao_evidencia import _textos_pagina, trecho_na_pagina

MIN_TRECHO = 8
MAX_TRECHO = 4000
MAX_VALOR = 2000
MAX_CAMPO = 200
MAX_URL = 2048
MAX_REVISOR = 200
MAX_MOTIVO = 2000

# Na dúvida, é contato (#477): e-mail, também por extenso, link de conversa ou oito dígitos ou
# mais ligados como num telefone. Chavear um id a mais não custa; a menos, custa.
_CONTATO = re.compile(
    r"@|arroba|wa\.me|whatsapp|mailto:|tel:"
    r"|[0-9](?:[\s.()+_/*\u00b7\u2022\u2013\u2014\u2212-]{0,3}[0-9]){7,}",
    re.IGNORECASE,
)
_CNPJ_ESCRITO = re.compile(
    r"(?<![0-9])[0-9]{2}\.?[0-9]{3}\.?[0-9]{3}/?[0-9]{4}-?[0-9]{2}(?![0-9])"
)


VERSAO_SITE = "site-2"
# Mesmo nome do manifesto (conferido no teste), sem importar o conector no domínio.
FONTES_SITE = frozenset({"site", "Sites das empresas (HTTPX + lxml, Extruct)"})


# Títulos do manifesto de políticas e origem da migração. Não derivar da URL.
FONTES_DE_FRESCOR = {
    "Dados abertos RFB/CNPJ": "rfb",
    "OpenStreetMap (Geofabrik + Pyosmium)": "osm",
    "Sites das empresas (HTTPX + lxml, Extruct)": "site",
    "Busca web": "busca_web",
    "Agregadores de links": "agregadores_de_links",
    "Google Maps": "google_maps",
    "Instagram": "instagram",
    "LinkedIn": "linkedin",
    "Reclame Aqui": "reclame_aqui",
    "BrasilAPI: CNPJ": "brasilapi_cnpj",
    "BrasilAPI: CEP e geocodificação": "brasilapi_cep",
    "legado-beta": "legado_beta",
}


def recortes_do_site(url: str, pagina: str) -> dict[tuple[str, str, str, str], str]:
    """Reproduz cada achado nos bytes guardados. O chamador não escolhe intervalos.

    A chave contém campo, valor canônico, versão e contexto do mesmo achado.
    O contexto não sai da memória. O serviço guarda somente o recorte reproduzido.
    """
    try:
        dados = extrair(url, pagina)
    except ExtracaoInvalida:
        return {}
    saida: dict[tuple[str, str, str, str], str] = {}
    for campo, achado in campos_da_empresa(dados):
        origem = achado.origem
        bruto = origem.recorte
        # O telefone já é a correspondência exata conferida pelo extrator.
        # Nunca há autorização para liberar os caracteres vizinhos.
        protegido = bruto if campo == "telefone" else mascarar_cpf_no_nome(bruto)
        if campo in ("email", "perfil_social") and protegido != bruto:
            continue
        if not protegido or len(protegido) > LIMITE_TRECHO:
            continue
        chave = (campo, achado.valor, f"{VERSAO_SITE}/{origem.via}", origem.trecho)
        saida.setdefault(chave, protegido)
    return saida


def _tem_contato(texto: str) -> bool:
    lido = unicodedata.normalize("NFKC", html.unescape(unquote(texto)))
    return _CONTATO.search(_CNPJ_ESCRITO.sub("|", lido)) is not None


def _agora() -> datetime:
    return datetime.now(UTC)


def _novo_id() -> str:
    return uuid4().hex


def _data(nome: str, valor: datetime) -> str:
    if not isinstance(valor, datetime) or valor.tzinfo is None:
        raise EvidenciaInvalida(f"{nome} precisa ser uma data e hora com fuso horário.")
    return valor.astimezone(UTC).isoformat()


def _texto(nome: str, valor: object, maximo: int) -> str:
    if not isinstance(valor, str) or not valor.strip():
        raise EvidenciaInvalida(f"{nome} é obrigatório e precisa ser texto.")
    texto = valor.strip()
    if len(texto) > maximo:
        raise EvidenciaInvalida(f"{nome} passa do limite de {maximo} caracteres.")
    return texto


def _enum[E: StrEnum](tipo: type[E], nome: str, valor: object) -> E:
    """Aceita o membro do enum ou o seu texto exato; qualquer outro tipo é recusado."""
    if isinstance(valor, tipo):
        return valor
    if type(valor) is str:
        with suppress(ValueError):
            return tipo(valor)
    opcoes = ", ".join(m.value for m in tipo)
    raise EvidenciaInvalida(f"{nome} desconhecido; use um de: {opcoes}.")


def _do_workspace(linha: Linha | None, ws: str, o_que: str) -> Linha:
    """A linha existe **e** é do Workspace; senão, `ReferenciaInexistente`."""
    if linha is None or linha.get("workspace_id", ws) != ws:
        raise ReferenciaInexistente(
            f"{o_que} não existe neste Workspace; nada foi gravado."
        )
    return linha


def _claim(linha: Linha) -> Claim:
    return Claim(
        workspace_id=linha["workspace_id"],
        claim_id=linha["claim_id"],
        alvo=Alvo(linha["alvo_tipo"], linha["alvo_id"]),
        campo=linha["campo"],
        valor=linha["valor"],
        dimensao=Dimensao(linha["dimensao"]),
        natureza=Natureza(linha["natureza"]),
        criado_em=linha["criado_em"],
    )


def _evidence(linha: Linha) -> Evidence:
    return Evidence(
        workspace_id=linha["workspace_id"],
        evidence_id=linha["evidence_id"],
        snapshot_id=linha["snapshot_id"],
        observation_id=linha["observation_id"],
        url_origem=linha["url_origem"],
        coletada_em=linha["coletada_em"],
        tipo=TipoEvidencia(linha["tipo"]),
        trecho=linha["trecho"],
        trecho_sha256=linha["trecho_sha256"],
        restrita=bool(linha["restrita"]),
        criado_em=linha["criado_em"],
    )


def _ref(linha: Linha) -> EvidenceRef:
    return EvidenceRef(
        workspace_id=linha["workspace_id"],
        claim_id=linha["claim_id"],
        evidence_id=linha["evidence_id"],
        relevancia=Veredito(linha["relevancia"]),
        metodo=Metodo(linha["metodo"]),
        valor_evidenciado=linha["valor_evidenciado"],
        valor_sha256=linha["valor_sha256"],
        criado_em=linha["criado_em"],
    )


def _revisao(linha: Linha) -> Revisao:
    return Revisao(
        workspace_id=linha["workspace_id"],
        claim_id=linha["claim_id"],
        versao=int(linha["versao"]),
        revisor=linha["revisor"],
        motivo=linha["motivo"],
        valor_corrigido=linha["valor_corrigido"],
        revisado_em=linha["revisado_em"],
    )


def _igual(existente: Linha, dados: Linha) -> bool:
    return all(existente.get(k) == v for k, v in dados.items())


def _coleta_da_evidencia(valor: str) -> datetime:
    try:
        return datetime.fromisoformat(valor)
    except (TypeError, ValueError):
        raise FrescorRecusado("instante_invalido") from None


def _hash_do_valor(valor: str) -> str:
    """SHA-256 do valor normalizado: compara valores sem precisar guardá-los."""
    return hashlib.sha256(normalizar(valor).encode()).hexdigest()


def _dados_do_vinculo(decisao: Decisao, *, restrita: bool) -> Linha:
    """Linha do EvidenceRef. Numa Evidence de fonte restrita, só a referência e o hash (L-103).

    O valor que a FieldObservation mostra é conteúdo extraído da fonte e pode repetir o
    trecho protegido; a mesma retenção da Evidence vale para tudo o que dela deriva.
    """
    valor = decisao.valor_evidenciado
    return {
        "relevancia": decisao.relevancia.value,
        "metodo": decisao.metodo.value,
        "valor_evidenciado": None if restrita else valor,
        "valor_sha256": None if valor is None else _hash_do_valor(valor),
    }


def _se_pronuncia(ref: EvidenceRef) -> bool:
    """O vínculo sustenta o Claim ou diverge dele pelo método `campo` (a observação mostra outro valor)."""
    return ref.relevancia is Veredito.SUSTENTA or (
        ref.relevancia is Veredito.NAO_SUSTENTA and ref.metodo is Metodo.CAMPO
    )


def _semantica(validador: ValidadorSemantico, claim: Claim, trecho: str) -> Decisao:
    """Consulta o validador injetado e confere o **tipo** da resposta; falha fechado."""
    veredito: object = validador.avaliar(
        alvo=claim.alvo, campo=claim.campo, valor=claim.valor, trecho=trecho
    )
    if not isinstance(veredito, Veredito):
        raise VereditoInvalido(
            "O validador semântico não devolveu um Veredito; nada foi gravado."
        )
    valor = claim.valor if veredito is Veredito.SUSTENTA else None
    return Decisao(veredito, Metodo.VALIDADOR_SEMANTICO, valor)


class ServicoEvidencias:
    """Claim, Evidence, EvidenceRef e revisão auditada, em cima de `observacoes`.

    - `fonte_restrita(politica_fonte) -> bool` diz se a política da SourceOccurrence proíbe
      guardar o conteúdo. Não há valor padrão: a política de fontes é decisão de quem liga o
      serviço. Resposta que não seja `bool` é recusada.
    - `validador` é opcional. Sem ele, um trecho que a regra determinística não decide deixa o
      Claim `desconhecido`.
    """

    def __init__(
        self,
        armazenamento: ArmazenamentoEvidencias,
        observacoes: LeituraDeObservacoes,
        *,
        fonte_restrita: Callable[[str], bool],
        validador: ValidadorSemantico | None = None,
        agora: Callable[[], datetime] = _agora,
        novo_id: Callable[[], str] = _novo_id,
    ) -> None:
        self._arm = armazenamento
        self._obs = observacoes
        self._restrita = fonte_restrita
        self._validador = validador
        self._agora = agora
        self._novo_id = novo_id

    def _instante(self) -> str:
        return _data("instante", self._agora())

    # ------------------------------------------------------------------ Exclusão (#477)
    def contato_apagado(self, workspace_id: str, alvo: Alvo) -> bool:
        """Há uma exclusão de contato em vigor no alvo: nada novo entra para ele."""
        ws = validar_workspace(workspace_id)
        return (alvo.tipo, alvo.id) in self._arm.listar_alvos_apagados(ws)

    def resumo_de_contato(
        self,
        workspace_id: str,
        alvo: Alvo,
        campo: str,
        textos: Iterable[str],
        partes: Sequence[str],
    ) -> str | None:
        """HMAC das `partes` com a chave do alvo, para o id de um registro com contato.

        `None` se o campo não é telefone nem e-mail e nenhum dos `textos` parece trazer um.
        Apagada a chave na exclusão, o id não serve para conferir um palpite. A chave não sai
        do serviço.
        """
        if campo not in ("telefone", "email") and not any(map(_tem_contato, textos)):
            return None
        ws = validar_workspace(workspace_id)
        chave = self._arm.chave_do_alvo(ws, alvo.tipo, alvo.id)
        dados = json.dumps(list(partes)).encode()
        return hmac.new(chave, dados, hashlib.sha256).hexdigest()

    # ------------------------------------------------------------------ Claim
    def registrar_claim(
        self,
        workspace_id: str,
        *,
        alvo: Alvo,
        campo: str,
        valor: str,
        dimensao: Dimensao | str,
        natureza: Natureza | str,
        claim_id: str | None = None,
    ) -> Gravacao[Claim]:
        """Cria o Claim. Reenviar o mesmo `claim_id` com o mesmo conteúdo é idempotente."""
        ws = validar_workspace(workspace_id)
        if not isinstance(alvo, Alvo):
            raise EvidenciaInvalida("O alvo do Claim é obrigatório.")
        alvo_valido(alvo)
        dados: Linha = {
            "alvo_tipo": alvo.tipo,
            "alvo_id": alvo.id,
            "campo": _texto("campo", campo, MAX_CAMPO),
            "valor": _texto("valor", valor, MAX_VALOR),
            "dimensao": _enum(Dimensao, "dimensão", dimensao).value,
            "natureza": _enum(Natureza, "natureza", natureza).value,
        }
        cid = texto_obrigatorio("claim_id", claim_id) if claim_id else self._novo_id()
        criada = self._arm.inserir_claim(ws, cid, dados, self._instante())
        existente = exigir(self._arm.obter_claim(ws, cid))
        if not criada and not _igual(existente, dados):
            raise RegistroImutavel(
                "O Claim só se acrescenta: o claim_id já existe com outro conteúdo."
            )
        return Gravacao(_claim(existente), criada)

    def obter_claim(self, workspace_id: str, claim_id: str) -> Claim | None:
        linha = self._arm.obter_claim(validar_workspace(workspace_id), claim_id)
        return _claim(linha) if linha else None

    def _claim_de(self, ws: str, claim_id: str) -> Claim:
        linha = self._arm.obter_claim(ws, claim_id)
        return _claim(_do_workspace(linha, ws, "O Claim"))

    # ------------------------------------------------------------------ Evidence
    def registrar_evidencia(
        self,
        workspace_id: str,
        *,
        snapshot_id: str,
        trecho: str,
        url_origem: str,
        tipo: TipoEvidencia | str,
        observation_id: str | None = None,
        evidence_id: str | None = None,
    ) -> Gravacao[Evidence]:
        """Cria a Evidence se o trecho estiver literalmente no Snapshot do mesmo Workspace.

        Falha fechado, sem gravar nada, se o Snapshot ou a FieldObservation não existirem neste
        Workspace (`ReferenciaInexistente`), se o conteúdo não conferir com o SHA-256
        (`ConteudoDivergente`) ou se o trecho for curto demais ou não estiver no conteúdo
        (`TrechoNaoEncontrado`). Numa fonte restrita, só a referência e o hash são guardados.
        """
        ws = validar_workspace(workspace_id)
        trecho = _texto("trecho", trecho, MAX_TRECHO)
        url = _texto("url_origem", url_origem, MAX_URL)
        tipo_valido = _enum(TipoEvidencia, "tipo", tipo)
        snapshot = _do_workspace(
            self._obs.obter_snapshot(ws, snapshot_id), ws, "O Snapshot"
        )
        obs = (
            self._observacao_do_snapshot(ws, observation_id, snapshot["snapshot_id"])
            if observation_id is not None
            else None
        )
        pagina = self._pagina(ws, snapshot)
        if obs and str(obs.get("versao_extracao", "")).startswith(VERSAO_SITE + "/"):
            trecho = self._conferir_site(ws, snapshot, obs, url, pagina, trecho)
        else:
            self._conferir_literal(pagina, trecho)
        restrita = self._fonte_restrita(ws, snapshot)
        dados: Linha = {
            "snapshot_id": snapshot["snapshot_id"],
            "observation_id": observation_id,
            "url_origem": url,
            "coletada_em": snapshot["capturado_em"],
            "tipo": tipo_valido.value,
            "trecho": None if restrita else trecho,
            "trecho_sha256": hashlib.sha256(trecho.encode("utf-8")).hexdigest(),
            "restrita": restrita,
        }
        eid = (
            texto_obrigatorio("evidence_id", evidence_id)
            if evidence_id
            else self._novo_id()
        )
        criada = self._arm.inserir_evidencia(ws, eid, dados, self._instante())
        existente = exigir(self._arm.obter_evidencia(ws, eid))
        if not criada and not _igual(existente, dados):
            raise RegistroImutavel(
                "A Evidence só se acrescenta: o evidence_id já existe com outro conteúdo."
            )
        return Gravacao(_evidence(existente), criada)

    def _observacao_do_snapshot(
        self, ws: str, observation_id: str, snapshot_id: str
    ) -> Linha:
        linha = _do_workspace(
            self._obs.obter_observacao(ws, observation_id), ws, "A FieldObservation"
        )
        if linha["snapshot_id"] != snapshot_id:
            raise ReferenciaInexistente(
                "A FieldObservation não é deste Snapshot; nada foi gravado."
            )
        return linha

    def _pagina(self, ws: str, snapshot: Linha) -> str:
        conteudo = self._obs.ler_conteudo(ws, snapshot["sha256"])
        if conteudo is None:
            raise ReferenciaInexistente(
                "O conteúdo do Snapshot não existe neste Workspace; nada foi gravado."
            )
        if hashlib.sha256(conteudo).hexdigest() != snapshot["sha256"]:
            raise ConteudoDivergente(
                "O conteúdo do Snapshot não confere com o SHA-256 registrado; nada foi gravado."
            )
        return conteudo.decode("utf-8", errors="replace")

    def _conferir_site(
        self, ws: str, snapshot: Linha, obs: Linha, url: str, pagina: str, trecho: str
    ) -> str:
        ocorrencia = _do_workspace(
            self._obs.obter_ocorrencia(ws, snapshot["occurrence_id"]),
            ws,
            "A ocorrência de origem",
        )
        if (
            ocorrencia.get("fonte") not in FONTES_SITE
            or url != ocorrencia.get("referencia_de_origem")
            or obs.get("occurrence_id") != snapshot["occurrence_id"]
        ):
            raise ReferenciaInexistente("A origem não corresponde ao Snapshot.")
        chave = (obs["campo"], obs["valor"], obs["versao_extracao"])
        for k, recorte in recortes_do_site(url, pagina).items():
            if (
                k[:3] == chave
                and trecho in (k[3].strip(), recorte)
                and len(normalizar(recorte)) >= MIN_TRECHO
            ):
                return recorte
        raise TrechoNaoEncontrado("O trecho não comprova o campo na página de origem.")

    @staticmethod
    def _conferir_literal(pagina: str, trecho: str) -> None:
        if len(normalizar(trecho)) < MIN_TRECHO or not trecho_na_pagina(
            trecho, _textos_pagina(pagina)
        ):
            raise TrechoNaoEncontrado(
                "O trecho não está literalmente no conteúdo do Snapshot "
                f"(mínimo de {MIN_TRECHO} caracteres); nada foi gravado."
            )

    def _fonte_restrita(self, ws: str, snapshot: Linha) -> bool:
        ocorrencia = _do_workspace(
            self._obs.obter_ocorrencia(ws, snapshot["occurrence_id"]),
            ws,
            "A ocorrência de origem",
        )
        restrita = self._restrita(ocorrencia["politica_fonte"])
        if not isinstance(restrita, bool):
            raise EvidenciaInvalida(
                "A política de fonte restrita precisa responder verdadeiro ou falso."
            )
        return restrita

    def obter_evidencia(self, workspace_id: str, evidence_id: str) -> Evidence | None:
        linha = self._arm.obter_evidencia(validar_workspace(workspace_id), evidence_id)
        return _evidence(linha) if linha else None

    # ------------------------------------------------------------------ EvidenceRef
    def vincular(
        self, workspace_id: str, claim_id: str, evidence_id: str
    ) -> Gravacao[EvidenceRef]:
        """Liga a Evidence ao Claim e grava a decisão de relevância (determinística, depois semântica).

        O Claim e a Evidence precisam existir no mesmo Workspace. A decisão é gravada uma vez:
        religar o mesmo par devolve o EvidenceRef existente, sem chamar o validador de novo.
        Um `Veredito` que não seja `SUSTENTA` fica registrado e **não** sustenta o Claim.
        """
        ws = validar_workspace(workspace_id)
        claim = self._claim_de(ws, claim_id)
        evidencia = _evidence(
            _do_workspace(self._arm.obter_evidencia(ws, evidence_id), ws, "A Evidence")
        )
        for existente in self._arm.listar_refs(ws, claim.claim_id):
            if existente["evidence_id"] == evidencia.evidence_id:
                return Gravacao(_ref(existente), False)
        decisao = self._decidir(ws, claim, evidencia)
        dados = _dados_do_vinculo(decisao, restrita=evidencia.restrita)
        criada = self._arm.inserir_ref(
            ws, claim.claim_id, evidencia.evidence_id, dados, self._instante()
        )
        gravada = next(
            r
            for r in self._arm.listar_refs(ws, claim.claim_id)
            if r["evidence_id"] == evidencia.evidence_id
        )
        return Gravacao(_ref(gravada), criada)

    def _decidir(self, ws: str, claim: Claim, evidencia: Evidence) -> Decisao:
        observacao = (
            self._observacao_do_snapshot(
                ws, evidencia.observation_id, evidencia.snapshot_id
            )
            if evidencia.observation_id is not None
            else None
        )
        alvo_obs = (
            Alvo(observacao["alvo_tipo"], observacao["alvo_id"])
            if observacao and observacao.get("alvo_tipo")
            else None
        )
        decisao = relevancia_deterministica(
            alvo=claim.alvo,
            campo=claim.campo,
            valor=claim.valor,
            trecho=evidencia.trecho,
            campo_da_observacao=observacao["campo"] if observacao else None,
            valor_da_observacao=observacao["valor"] if observacao else None,
            alvo_da_observacao=alvo_obs,
        )
        if (
            decisao.relevancia is Veredito.INCONCLUSIVO
            and self._validador is not None
            and evidencia.trecho is not None
        ):
            decisao = _semantica(self._validador, claim, evidencia.trecho)
        return decisao

    def evidencias_do_claim(
        self, workspace_id: str, claim_id: str
    ) -> tuple[EvidenciaDoClaim, ...]:
        """Todas as Evidences ligadas ao Claim, inclusive as que não o sustentam, na ordem do vínculo."""
        ws = validar_workspace(workspace_id)
        claim = self._claim_de(ws, claim_id)
        return self._vinculos(claim)

    def _vinculos(self, claim: Claim) -> tuple[EvidenciaDoClaim, ...]:
        ws = claim.workspace_id
        return tuple(
            EvidenciaDoClaim(
                _ref(r),
                _evidence(
                    _do_workspace(
                        self._arm.obter_evidencia(ws, r["evidence_id"]),
                        ws,
                        "A Evidence",
                    )
                ),
            )
            for r in self._arm.listar_refs(ws, claim.claim_id)
        )

    # ------------------------------------------------------------------ revisão
    def registrar_revisao(
        self,
        workspace_id: str,
        claim_id: str,
        *,
        revisor: str,
        motivo: str,
        valor_corrigido: str,
    ) -> Revisao:
        """Acrescenta uma correção humana. Não altera o Claim, o Snapshot, a FieldObservation nem a Evidence.

        O valor corrigido precisa diferir do vigente. Duas revisões simultâneas não se
        sobrepõem: a segunda falha com `ConflitoDeIdentidade`.
        """
        ws = validar_workspace(workspace_id)
        claim = self._claim_de(ws, claim_id)
        dados: Linha = {
            "revisor": _texto("revisor", revisor, MAX_REVISOR),
            "motivo": _texto("motivo", motivo, MAX_MOTIVO),
            "valor_corrigido": _texto("valor_corrigido", valor_corrigido, MAX_VALOR),
            "revisado_em": self._instante(),
        }
        anteriores = self._arm.listar_revisoes(ws, claim.claim_id)
        vigente = anteriores[-1]["valor_corrigido"] if anteriores else claim.valor
        if dados["valor_corrigido"] == vigente:
            raise EvidenciaInvalida("O valor corrigido é igual ao vigente.")
        versao = len(anteriores) + 2
        if not self._arm.inserir_revisao(ws, claim.claim_id, versao, dados):
            raise ConflitoDeIdentidade(
                "Outra revisão foi gravada ao mesmo tempo; nada foi alterado."
            )
        return Revisao(ws, claim.claim_id, versao, **dados)

    def historico(self, workspace_id: str, claim_id: str) -> tuple[VersaoDoClaim, ...]:
        """Versão 1 (o Claim original) e uma versão por revisão, em ordem."""
        ws = validar_workspace(workspace_id)
        claim = self._claim_de(ws, claim_id)
        revisoes = [_revisao(r) for r in self._arm.listar_revisoes(ws, claim.claim_id)]
        return (
            VersaoDoClaim(1, claim.valor, None, None, claim.criado_em),
            *(
                VersaoDoClaim(
                    r.versao, r.valor_corrigido, r.revisor, r.motivo, r.revisado_em
                )
                for r in revisoes
            ),
        )

    def valor_vigente(self, workspace_id: str, claim_id: str) -> str:
        """O valor da última revisão; sem revisão, o do Claim."""
        return self.historico(workspace_id, claim_id)[-1].valor

    # ------------------------------------------------------------------ estado
    def situacao(
        self, workspace_id: str, claim_id: str, *, prazo: timedelta
    ) -> SituacaoDoClaim:
        """Estado do Claim agora (relógio injetado) para o prazo de frescor recebido."""
        ws = validar_workspace(workspace_id)
        if not isinstance(prazo, timedelta) or prazo <= timedelta(0):
            raise EvidenciaInvalida(
                "O prazo precisa ser um intervalo de tempo positivo."
            )
        claim = self._claim_de(ws, claim_id)
        agora = datetime.fromisoformat(self._instante())
        todas, atuais, conflito = self._para_calculo(claim, agora)
        estado = derivar_estado(
            sustentam(atuais),
            conflito=conflito,
            houve_apoio=bool(sustentam(todas)),
            agora=agora,
            prazo=prazo,
        )
        return SituacaoDoClaim(claim, estado, self.valor_vigente(ws, claim_id), atuais)

    def situacao_por_politica(
        self, workspace_id: str, claim_id: str, *, politica: PoliticaFrescor
    ) -> SituacaoPorPolitica:
        """O Claim vence quando vence o último apoio, mesmo que coletado antes."""
        ws = validar_workspace(workspace_id)
        claim = self._claim_de(ws, claim_id)
        agora = self._agora()
        todas, atuais, conflito = self._para_calculo(claim, agora)
        apoios = sustentam(atuais)
        estado = estado_antes_do_frescor(
            apoios, conflito=conflito, houve_apoio=bool(sustentam(todas))
        )
        prazo = vence_em = None
        if estado is None:
            campo = normalizar(claim.campo)
            avaliacoes = (
                politica.avaliar(
                    campo,
                    self.fonte_de_frescor(ws, e.evidencia.snapshot_id),
                    coletado_em=_coleta_da_evidencia(e.evidencia.coletada_em),
                    agora=agora,
                )
                for e in apoios
            )
            ultima = max(avaliacoes, key=lambda a: a.vence_em)
            prazo, vence_em = ultima.prazo, ultima.vence_em
            estado = estado_com_frescor(
                apoios, vencido=ultima.situacao is Situacao.VENCIDO
            )
        return SituacaoPorPolitica(
            claim,
            estado,
            self.valor_vigente(ws, claim_id),
            atuais,
            prazo,
            vence_em,
            politica.hash,
        )

    def fonte_de_frescor(self, workspace_id: str, snapshot_id: str) -> str:
        """A fonte da política de frescor que coletou o Snapshot. Desconhecida é recusada."""
        ws = validar_workspace(workspace_id)
        snapshot = _do_workspace(
            self._obs.obter_snapshot(ws, snapshot_id), ws, "O Snapshot"
        )
        origem = _do_workspace(
            self._obs.obter_ocorrencia(ws, snapshot["occurrence_id"]),
            ws,
            "A ocorrência de origem",
        )
        politica = origem.get("politica_fonte")
        if not isinstance(politica, str) or politica not in FONTES_DE_FRESCOR:
            raise FrescorRecusado("fonte_desconhecida")
        return FONTES_DE_FRESCOR[politica]

    def _pagina_de_site(self, e: Evidence, obs: Linha) -> bool:
        """A URL publicada por um cadastro pode ser comum a várias edições."""
        ws = e.workspace_id
        snapshot = self._obs.obter_snapshot(ws, e.snapshot_id)
        if (
            not snapshot
            or snapshot.get("workspace_id") != ws
            or snapshot.get("snapshot_id") != e.snapshot_id
        ):
            return False
        oid = snapshot.get("occurrence_id")
        if not isinstance(oid, str) or not oid or obs.get("occurrence_id") != oid:
            return False
        origem = self._obs.obter_ocorrencia(ws, oid)
        # A política de acesso pode mudar entre duas leituras do mesmo site.
        return (
            origem is not None
            and origem.get("workspace_id") == ws
            and origem.get("occurrence_id") == oid
            and origem.get("fonte") in FONTES_SITE
            and origem.get("referencia_de_origem") == e.url_origem
        )

    def _observada_no_alvo(self, e: Evidence, alvo: Alvo) -> bool:
        if not e.observation_id:
            return False
        obs = self._obs.obter_observacao(e.workspace_id, e.observation_id)
        if (
            not obs
            or obs.get("workspace_id") != e.workspace_id
            or obs.get("observation_id") != e.observation_id
            or obs.get("snapshot_id") != e.snapshot_id
        ):
            return False
        # Sem alvo explícito, vale o vínculo com o Claim deste alvo (claims_site).
        return (obs.get("alvo_tipo"), obs.get("alvo_id")) in (
            (None, None),
            (alvo.tipo, alvo.id),
        ) and self._pagina_de_site(e, obs)

    def _para_calculo(
        self, claim: Claim, agora: datetime
    ) -> tuple[tuple[EvidenciaDoClaim, ...], tuple[EvidenciaDoClaim, ...], bool]:
        """Histórico do Claim, vínculos não substituídos e conflito atual."""
        ws, alvo = claim.workspace_id, claim.alvo
        linhas = self._arm.listar_claims_do_alvo(ws, alvo.tipo, alvo.id)
        por_claim = {irmao: self._vinculos(irmao) for irmao in map(_claim, linhas)}
        todas = por_claim[claim]
        # Uma observação de outro campo pode comprovar que a página mudou.
        unicas = {
            v.evidencia.evidence_id: v.evidencia
            for vinculos in por_claim.values()
            for v in vinculos
        }
        substituidas = evidencias_substituidas(
            (e for e in unicas.values() if self._observada_no_alvo(e, alvo)),
            agora=agora,
        )
        atuais = tuple(e for e in todas if e.ref.evidence_id not in substituidas)
        conflito = not aceita_varios_valores(claim.campo) and em_conflito(
            self._valores_por_evidencia(claim, por_claim, substituidas)
        )
        return todas, atuais, conflito

    @staticmethod
    def _valores_por_evidencia(
        claim: Claim,
        por_claim: dict[Claim, tuple[EvidenciaDoClaim, ...]],
        substituidas: set[str],
    ) -> list[tuple[str, str]]:
        """Pares de ID e hash do mesmo campo. Vários vínculos não criam evidências (L-104)."""
        pares: list[tuple[str, str]] = []
        chave = normalizar(claim.campo)
        for irmao, vinculos in por_claim.items():
            if normalizar(irmao.campo) != chave:
                continue
            for e in vinculos:
                valor = e.ref.valor_sha256
                if (
                    e.ref.evidence_id not in substituidas
                    and valor is not None
                    and _se_pronuncia(e.ref)
                ):
                    pares.append((e.ref.evidence_id, valor))
        return pares
