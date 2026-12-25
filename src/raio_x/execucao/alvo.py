"""O alvo da análise: o candidato aprovado vira uma unidade ou uma empresa sem raiz (#355).

Com CNPJ, o alvo é a Establishment. Sem CNPJ, só quando o site mostra um único CNPJ válido e o
cadastro dele é do município do candidato; fora disso, o CNPJ pode ser de quem fez o site, e o alvo
é uma Company sem raiz, de identidade desconhecida. Com mais de uma Company possível, ninguém
escolhe: o resultado é `ambiguo` e nada é gravado. Contrato: `docs/engenharia/alvo-e-cadastro.md`.

Nada aqui escreve CNPJ ou nome em log, erro ou `repr`.
"""

import hashlib
import json
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field, replace
from enum import StrEnum

from raio_x.discovery import Candidato, ResolvedorDeEmpresas
from raio_x.discovery.fontes import exigir_autorizadas
from raio_x.empresas import (
    Alvo,
    IdentidadeInvalida,
    ServicoEmpresas,
    normalizar_cnpj,
    normalizar_nome,
    validar_workspace,
)
from raio_x.erros import ConflitoDeIdentidade, ExecucaoInvalida
from raio_x.execucao.cadastro import LerCadastro, LinhaDoCadastro, consultar
from raio_x.mascara_cpf import mascarar_cpf_no_nome

__all__ = [
    "AlvoResolvido",
    "IdentidadeDoAlvo",
    "MotivoDaIdentidade",
    "OrigemDaIdentidade",
    "SituacaoDoAlvo",
    "resolver",
]


class SituacaoDoAlvo(StrEnum):
    RESOLVIDO = "resolvido"
    AMBIGUO = "ambiguo"


class IdentidadeDoAlvo(StrEnum):
    CONHECIDA = "conhecida"
    DESCONHECIDA = "desconhecida"


class OrigemDaIdentidade(StrEnum):
    """De onde veio o CNPJ que identifica o alvo."""

    CANDIDATO = "candidato"
    SITE = "site"


class MotivoDaIdentidade(StrEnum):
    """Por que a identidade ficou desconhecida."""

    VARIAS_EMPRESAS = "varias_empresas"
    SEM_CNPJ_NO_SITE = "sem_cnpj_no_site"
    VARIOS_CNPJS_NO_SITE = "varios_cnpjs_no_site"
    FORA_DO_CADASTRO = "fora_do_cadastro"
    MUNICIPIO_AUSENTE = "municipio_ausente"
    MUNICIPIO_DIFERENTE = "municipio_diferente"


@dataclass(frozen=True, slots=True)
class AlvoResolvido:
    """`alvo` e `company_id` só faltam em `ambiguo`.

    Com identidade conhecida, `origem` diz de onde ela veio; sem ela, `motivo` diz por quê.
    """

    situacao: SituacaoDoAlvo
    identidade: IdentidadeDoAlvo
    alvo: Alvo | None = None
    company_id: str | None = None
    origem: OrigemDaIdentidade | None = None
    motivo: MotivoDaIdentidade | None = None
    cnpj: str | None = field(default=None, repr=False)


def _company_id(*partes: str) -> str:
    return "emp-" + hashlib.sha256(json.dumps(partes).encode()).hexdigest()


def _nome(texto: str | None) -> str | None:
    """O nome sem CPF; `None` se não há nome ou se nada sobra dele depois de normalizar."""
    if texto is None:
        return None
    mascarado = mascarar_cpf_no_nome(texto)
    try:
        normalizar_nome(mascarado)
    except IdentidadeInvalida:
        return None
    return mascarado


def _cnpjs_validos(cnpjs_do_site: Iterable[str]) -> set[str]:
    if isinstance(cnpjs_do_site, str) or not isinstance(cnpjs_do_site, Iterable):
        raise ExecucaoInvalida("cnpjs_do_site deve ser uma lista de CNPJs.")
    validos = set()
    for valor in cnpjs_do_site:
        try:
            validos.add(normalizar_cnpj(valor))
        except IdentidadeInvalida:
            continue
    return validos


def _compara_municipio(
    candidato: Candidato, linha: LinhaDoCadastro
) -> MotivoDaIdentidade | None:
    """`None` quando o município é o mesmo.

    Nome só vale com a UF, porque há municípios homônimos. Com o código dos dois lados, só ele
    decide: código diferente não volta para o nome.
    """
    local = linha.estabelecimento
    if candidato.uf is not None and candidato.uf != local.uf:
        return MotivoDaIdentidade.MUNICIPIO_DIFERENTE
    if candidato.municipio_codigo is not None:
        igual = candidato.municipio_codigo == local.municipio_codigo
    elif candidato.municipio_nome is None or candidato.uf is None:
        return MotivoDaIdentidade.MUNICIPIO_AUSENTE
    else:
        igual = normalizar_nome(candidato.municipio_nome) == normalizar_nome(
            local.municipio_nome
        )
    return None if igual else MotivoDaIdentidade.MUNICIPIO_DIFERENTE


def _confirmar_pelo_site(
    candidato: Candidato, cnpjs_do_site: Iterable[str], ler_cadastro: LerCadastro
) -> LinhaDoCadastro | MotivoDaIdentidade:
    """A linha do único CNPJ que o site mostra, se é do município do candidato; senão, o motivo."""
    cnpjs = _cnpjs_validos(cnpjs_do_site)
    if len(cnpjs) != 1:
        return (
            MotivoDaIdentidade.VARIOS_CNPJS_NO_SITE
            if cnpjs
            else MotivoDaIdentidade.SEM_CNPJ_NO_SITE
        )
    linha = consultar(ler_cadastro, cnpjs.pop())
    if linha is None:
        return MotivoDaIdentidade.FORA_DO_CADASTRO
    return _compara_municipio(candidato, linha) or linha


def _garantir_company(
    empresas: ServicoEmpresas, ws: str, company_id: str, nome: str, raiz: str | None
) -> None:
    """Confere antes de registrar: reenviar o mesmo id com outro nome é conflito, e filiais têm
    nomes diferentes."""
    if empresas.obter_company(ws, company_id) is None:
        empresas.registrar_company(ws, nome, cnpj_raiz=raiz, company_id=company_id)
    # Uma raiz considerada nova pelo resolvedor não deve ter outra empresa na base.
    if raiz is not None and empresas.companies_da_mesma_raiz(ws, company_id):
        raise ConflitoDeIdentidade(
            "Já existe outra empresa com esta raiz neste Workspace; nada foi alterado."
        )


def _unidade(
    candidato: Candidato,
    cnpj: str,
    nome: str,
    *,
    ws: str,
    empresas: ServicoEmpresas,
    resolvedor: ResolvedorDeEmpresas,
) -> AlvoResolvido:
    resolucao = resolvedor.resolver(replace(candidato, cnpj=cnpj))
    if len(resolucao.company_ids) > 1:
        return AlvoResolvido(
            SituacaoDoAlvo.AMBIGUO,
            IdentidadeDoAlvo.DESCONHECIDA,
            motivo=MotivoDaIdentidade.VARIAS_EMPRESAS,
        )
    if resolucao.company_ids:
        company_id = resolucao.company_ids[0]
    else:
        company_id = _company_id(ws, cnpj[:8])
        _garantir_company(empresas, ws, company_id, nome, cnpj[:8])
    unidade = empresas.registrar_estabelecimento(
        ws, company_id, cnpj_completo=cnpj
    ).entidade
    return AlvoResolvido(
        SituacaoDoAlvo.RESOLVIDO,
        IdentidadeDoAlvo.CONHECIDA,
        Alvo("establishment", unidade.establishment_id),
        company_id,
        # Um CNPJ que só o site mostrou pode ser de quem o fez, na mesma cidade.
        OrigemDaIdentidade.CANDIDATO if candidato.cnpj else OrigemDaIdentidade.SITE,
        cnpj=cnpj,
    )


def _sem_raiz(
    candidato: Candidato,
    motivo: MotivoDaIdentidade | None,
    nome: str,
    *,
    ws: str,
    empresas: ServicoEmpresas,
) -> AlvoResolvido:
    company_id = _company_id(ws, candidato.fonte, candidato.chave)
    _garantir_company(empresas, ws, company_id, nome, None)
    return AlvoResolvido(
        SituacaoDoAlvo.RESOLVIDO,
        IdentidadeDoAlvo.DESCONHECIDA,
        Alvo("company", company_id),
        company_id,
        motivo=motivo,
    )


def resolver(
    candidato: Candidato,
    *,
    workspace_id: str,
    empresas: ServicoEmpresas,
    resolvedor: ResolvedorDeEmpresas,
    cnpjs_do_site: Iterable[str],
    ler_cadastro: LerCadastro,
    transacao: Callable[[], AbstractContextManager[None]],
) -> AlvoResolvido:
    """Resolve e registra o alvo. Repetir, em série ou em dois processos, dá o mesmo alvo.

    `resolvedor` é o do mesmo Workspace. `cnpjs_do_site` são os CNPJs que as páginas lidas mostram;
    só contam para candidato sem CNPJ. `transacao` abre a transação de escrita da conexão dos
    serviços: a conferência e o registro acontecem sob a mesma trava. O cadastro é lido antes dela.
    """
    ws = validar_workspace(workspace_id)
    # Os IDs de empresa são locais. Confira o vínculo antes de consultar o catálogo ou resolver.
    if resolvedor._workspace != ws:
        raise ExecucaoInvalida("O resolvedor não pertence a este Workspace.")
    if not isinstance(candidato, Candidato):
        raise ExecucaoInvalida("candidato deve ser um Candidato da descoberta.")
    exigir_autorizadas((candidato.fonte, *(o.fonte for o in candidato.origens)))
    cnpj, razao_social, motivo = candidato.cnpj, None, None
    if cnpj is None:
        confirmacao = _confirmar_pelo_site(candidato, cnpjs_do_site, ler_cadastro)
        if isinstance(confirmacao, LinhaDoCadastro):
            cnpj = confirmacao.estabelecimento.cnpj
            razao_social = confirmacao.estabelecimento.nome_empresarial
        else:
            motivo = confirmacao
    apelido = _nome(candidato.nome)
    nome = (
        apelido
        or _nome(razao_social)
        or candidato.dominio
        or f"{candidato.fonte}:{candidato.chave}"
    )
    with transacao():
        if cnpj is None:
            achado = _sem_raiz(candidato, motivo, nome, ws=ws, empresas=empresas)
        else:
            achado = _unidade(
                candidato, cnpj, nome, ws=ws, empresas=empresas, resolvedor=resolvedor
            )
        if achado.alvo is not None and apelido is not None:
            empresas.registrar_alias(ws, achado.alvo, apelido, candidato.fonte)
    return achado
