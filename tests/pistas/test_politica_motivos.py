"""Policy Gate (#151): os motivos de negação são estáveis, distintos e documentados."""

import re
from collections.abc import Callable
from pathlib import Path

import pytest
from pistas_sinteticas import CNPJ
from politica_sintetica import (
    FONTE_AGREGADOR,
    FONTE_BRASILAPI_CNPJ,
    FONTE_RFB,
    FONTE_SITES,
    INTERNO,
    ResolvedorFalso,
    acao_de,
    descoberta,
    manifesto,
    montar_gate,
    semente,
    url,
)

from raio_x.pistas import Decisao, Node
from raio_x.pistas.politica import DIREITOS_PADRAO, MotivoNegacao

PISTAS_MD = Path(__file__).resolve().parents[2] / "docs" / "engenharia" / "pistas.md"
M = MotivoNegacao
GATE = montar_gate(
    ResolvedorFalso({"interno.example.com": [INTERNO]}, falhas=["fora.example.com"])
)
PAGINA = "https://example.com/"


def _avaliar(
    recurso: Node, destino: str = FONTE_SITES, origem: str | None = None
) -> Decisao:
    alvo = manifesto(destino)
    pista = semente(recurso) if origem is None else descoberta(recurso, origem)
    return GATE.avaliar(acao_de(pista, alvo), alvo, pista)


def _sem_a_fonte_de_destino() -> Decisao:
    gate = montar_gate(direitos={FONTE_RFB: DIREITOS_PADRAO[FONTE_RFB]})
    alvo, pista = manifesto(), semente(url(PAGINA))
    return gate.avaliar(acao_de(pista, alvo), alvo, pista)


def _condicional() -> Decisao:
    alvo = manifesto(FONTE_BRASILAPI_CNPJ, accepts=("cnpj",))
    pista = semente(CNPJ)
    return GATE.avaliar(acao_de(pista, alvo), alvo, pista)


def _resposta_de_dns_fora_do_tipo() -> Decisao:
    gate = montar_gate(lambda _: None)  # type: ignore[arg-type,return-value]
    alvo, pista = manifesto(), semente(url(PAGINA))
    return gate.avaliar(acao_de(pista, alvo), alvo, pista)


# Um caso por motivo: o que o produz. Um motivo sem caso aqui é um motivo morto.
CASOS: dict[M, Callable[[], Decisao]] = {
    M.ORIGEM_DESCONHECIDA: lambda: _avaliar(url(PAGINA), origem="Fonte sem entrada"),
    M.ORIGEM_SEM_DIREITO: lambda: _avaliar(url(PAGINA), origem=FONTE_AGREGADOR),
    M.DESTINO_DESCONHECIDO: _sem_a_fonte_de_destino,
    M.DESTINO_SEM_DIREITO: lambda: _avaliar(url(PAGINA), destino=FONTE_AGREGADOR),
    M.ESQUEMA_NAO_PERMITIDO: lambda: GATE.avaliar_redirect(
        PAGINA, "ftp://example.com/x"
    ),
    M.URL_INVALIDA: lambda: _avaliar(url("https://[::1]/")),
    M.HOST_PRIVADO: lambda: _avaliar(url("https://10.0.0.5/")),
    M.URL_BLOQUEADA: lambda: _avaliar(url("https://example.com:8443/")),
    M.URL_EXIGE_REVISAO: lambda: _avaliar(url("https://seguro.example.com.br/")),
    M.DNS_NAO_RESOLVEU: lambda: _avaliar(url("https://fora.example.com/")),
    M.DNS_INTERNO: lambda: _avaliar(url("https://interno.example.com/")),
    M.ESQUEMA_REBAIXADO: lambda: GATE.avaliar_redirect(PAGINA, "http://example.com/"),
    M.REDIRECT_PARA_FORA: lambda: GATE.avaliar_redirect(
        PAGINA, "https://example.com.br/"
    ),
    M.SUBRECURSO_FORA_DO_DOMINIO: lambda: GATE.avaliar_subrecurso(
        PAGINA, "https://cdn.example.net/a.js"
    ),
    M.FONTE_CONDICIONAL_SEM_CONTEXTO: _condicional,
    M.DNS_RESPOSTA_INVALIDA: _resposta_de_dns_fora_do_tipo,
}


def test_todo_motivo_tem_um_caso_que_o_produz() -> None:
    assert set(CASOS) == set(M)


@pytest.mark.parametrize("motivo", list(M))
def test_a_decisao_traz_so_o_codigo_do_motivo(motivo: M) -> None:
    decisao = CASOS[motivo]()
    assert decisao.aprovada is False
    assert decisao.motivo == motivo.value
    # Texto puro, que serializa em log e RunEvent sem adaptação, e sem eco da entrada.
    assert type(decisao.motivo) is str
    assert not {"example", "10.0.0.5", "8443"} & {
        parte for parte in re.split(r"[^a-z0-9.]+", decisao.motivo) if parte
    }


def test_os_codigos_sao_distintos_e_bem_formados() -> None:
    valores = [m.value for m in M]
    assert len(valores) == len(set(valores)) == 16
    assert all(re.fullmatch(r"[a-z][a-z0-9_]*", v) for v in valores)


def test_os_valores_publicados_nao_mudam() -> None:
    # Quem grava o motivo em log ou RunEvent depende destes textos; mudar um é mudar o contrato.
    assert [m.value for m in M] == [
        "origem_desconhecida",
        "origem_sem_direito",
        "destino_desconhecido",
        "destino_sem_direito",
        "esquema_nao_permitido",
        "url_invalida",
        "host_privado_ou_reservado",
        "url_bloqueada_pelo_guardrail",
        "url_exige_revisao",
        "dns_nao_resolveu",
        "dns_resolve_para_interno",
        "esquema_rebaixado",
        "redirect_para_fora",
        "subrecurso_fora_do_dominio",
        "fonte_condicional_sem_contexto",
        "dns_resposta_invalida",
    ]


def _secao(titulo: str) -> list[str]:
    linhas = PISTAS_MD.read_text(encoding="utf-8").splitlines()
    inicio = linhas.index(titulo)
    fim = next(
        (i for i in range(inicio + 1, len(linhas)) if linhas[i].startswith("#")),
        len(linhas),
    )
    return linhas[inicio + 1 : fim]


def test_a_tabela_de_motivos_do_documento_e_a_lista_do_codigo() -> None:
    linhas = _secao("### Motivos de negação")
    codigos = [
        c.group(1)
        for x in linhas
        if x.startswith("| `") and (c := re.match(r"\| `([^`]+)`", x))
    ]
    assert codigos == [m.value for m in M]


def test_a_tabela_de_direitos_do_documento_e_a_do_codigo() -> None:
    linhas = _secao("### Direitos por fonte")
    linhas = [x for x in linhas if x.startswith("| ") and "---" not in x][1:]
    documento = {}
    for x in linhas:
        fonte, status, executa, repassa, condicao = (
            c.strip() for c in x.strip("|").split("|")
        )
        documento[fonte] = (
            status.strip("`"),
            executa == "sim",
            repassa == "sim",
            "" if condicao == "nenhuma" else condicao.strip("`"),
        )
    esperado = {
        f: (d.status, d.executar, d.repassar, d.condicao)
        for f, d in DIREITOS_PADRAO.items()
    }
    assert documento == esperado
