"""Policy Gate (#151): DNS, redirect e sub-recurso, sem rede (resolvedor falso e conector falso)."""

from typing import Any

import pytest
from politica_sintetica import (
    INTERNO,
    PAGINA,
    PUBLICO,
    ResolvedorFalso,
    ResolvedorInterrompido,
    decidir,
    gate_dns,
    montar_gate,
    url,
)

from raio_x.pistas import Node, PistaInvalida
from raio_x.pistas.politica import MotivoNegacao, PolicyGate

M = MotivoNegacao


# --------------------------------------------------------------------------- DNS
@pytest.mark.parametrize(
    "respostas",
    [
        [INTERNO],
        ["127.0.0.1"],
        ["169.254.169.254"],
        ["::1"],
        ["::ffff:10.0.0.7"],
        [PUBLICO, INTERNO],  # um endereço interno recusa o nome todo
        ["não é um endereço"],
        [""],
    ],
)
def test_dns_que_resolve_para_endereco_interno_nao_vira_action(
    respostas: list[str],
) -> None:
    dns = ResolvedorFalso({"example.com": respostas, "www.example.com": respostas})
    for recurso in (Node("dominio", "example.com"), url("https://www.example.com/")):
        decisao = decidir(montar_gate(dns), recurso)
        assert (decisao.aprovada, decisao.motivo) == (False, M.DNS_INTERNO)


def test_nome_que_nao_resolve_ou_sem_endereco_e_negado() -> None:
    sem_nome = ResolvedorFalso(falhas=["www.example.com"])
    vazio = ResolvedorFalso({"www.example.com": []})
    for dns in (sem_nome, vazio):
        decisao = decidir(montar_gate(dns), url("https://www.example.com/"))
        assert (decisao.aprovada, decisao.motivo) == (False, M.DNS_NAO_RESOLVEU)


@pytest.mark.parametrize(
    "resposta",
    ["93.184.216.34", b"93.184.216.34", None, 42, [42], [PUBLICO, None], [b"x"]],
)
def test_resposta_do_resolvedor_fora_do_tipo_e_negada_com_motivo_proprio(
    resposta: object,
) -> None:
    gate = PolicyGate(
        resolvedor=lambda _: resposta,  # type: ignore[arg-type,return-value]
        guardrail_url=lambda _: {"decisao": "APROVADA"},
    )
    decisao = decidir(gate, url("https://www.example.com/"))
    assert (decisao.aprovada, decisao.motivo) == (False, M.DNS_RESPOSTA_INVALIDA)
    # O mesmo vale para o salto do redirect e para o sub-recurso: nada sobe como exceção.
    assert gate.avaliar_redirect(PAGINA, "https://www.example.com/").motivo == (
        M.DNS_RESPOSTA_INVALIDA
    )
    assert gate.avaliar_subrecurso(PAGINA, "https://www.example.com/a.js").motivo == (
        M.DNS_RESPOSTA_INVALIDA
    )


@pytest.mark.parametrize("antes", [(), (PUBLICO,), (PUBLICO, "93.184.216.35")])
@pytest.mark.parametrize(
    "erro", [OSError("x"), TimeoutError("x"), ConnectionResetError("x")]
)
def test_falha_de_dns_durante_a_leitura_da_resposta_e_dns_nao_resolveu(
    antes: tuple[str, ...], erro: OSError
) -> None:
    # A chamada do resolvedor volta com um iterável; a falha vem enquanto o Gate o lê.
    gate = montar_gate(ResolvedorInterrompido(antes, erro))
    for recurso in (Node("dominio", "example.com"), url("https://www.example.com/")):
        decisao = decidir(gate, recurso)
        assert (decisao.aprovada, decisao.motivo) == (False, M.DNS_NAO_RESOLVEU)
    assert gate.avaliar_redirect(PAGINA, "https://www.example.com/").motivo == (
        M.DNS_NAO_RESOLVEU
    )
    assert gate.avaliar_subrecurso(PAGINA, "https://www.example.com/a.js").motivo == (
        M.DNS_NAO_RESOLVEU
    )


def test_falha_na_leitura_depois_de_enderecos_publicos_nao_aprova_a_metade() -> None:
    dns = ResolvedorInterrompido((PUBLICO,))
    decisao = decidir(montar_gate(dns), url("https://www.example.com/"))
    assert (decisao.aprovada, decisao.motivo) == (False, M.DNS_NAO_RESOLVEU)
    assert dns.consultas == ["www.example.com"]


# ------------------------------------------------------------- redirect e sub-recurso
@pytest.mark.parametrize(
    ("de", "destino"),
    [
        (PAGINA, "https://www.example.com/pt"),
        ("http://example.com/", PAGINA),  # sobe de http para https
        ("http://www.example.com/", "http://example.com/"),
        ("https://loja.example.com.br/", "https://www.example.com.br/"),
    ],
)
def test_redirect_dentro_do_dominio_para_destino_publico_passa(
    de: str, destino: str
) -> None:
    decisao = gate_dns().avaliar_redirect(de, destino)
    assert (decisao.aprovada, decisao.motivo) == (True, "")


@pytest.mark.parametrize(
    ("destino", "motivo"),
    [
        ("https://example.com.br/", M.REDIRECT_PARA_FORA),
        ("https://outro.example.net/", M.REDIRECT_PARA_FORA),
        ("https://10.0.0.5/", M.HOST_PRIVADO),
        ("https://[::1]/", M.HOST_PRIVADO),
        ("https://[::ffff:10.0.0.5]/", M.HOST_PRIVADO),
        ("https://localhost/", M.HOST_PRIVADO),
        ("https://interno.example.com/", M.DNS_INTERNO),
        ("https://example.com:8443/", M.URL_BLOQUEADA),
        ("http://example.com/", M.ESQUEMA_REBAIXADO),
        ("ftp://example.com/arquivo", M.ESQUEMA_NAO_PERMITIDO),
        ("file:///tmp/exemplo.txt", M.ESQUEMA_NAO_PERMITIDO),
        ("gopher://example.com/", M.ESQUEMA_NAO_PERMITIDO),
        ("javascript:void(0)", M.ESQUEMA_NAO_PERMITIDO),
        ("data:text/html,x", M.ESQUEMA_NAO_PERMITIDO),
        ("//example.com/x", M.ESQUEMA_NAO_PERMITIDO),
        ("", M.ESQUEMA_NAO_PERMITIDO),
        ("https:///x", M.URL_INVALIDA),
        ("https://[::1/", M.URL_INVALIDA),
        ("https://example.com:99999/", M.URL_INVALIDA),
    ],
)
def test_redirect_para_fora_ou_inseguro_e_negado_com_o_motivo(
    destino: str, motivo: M
) -> None:
    gate = gate_dns({"interno.example.com": [INTERNO]})
    decisao = gate.avaliar_redirect(PAGINA, destino)
    assert (decisao.aprovada, decisao.motivo) == (False, motivo)


def test_redirect_a_partir_de_uma_url_ilegivel_e_negado() -> None:
    decisao = gate_dns().avaliar_redirect("não é uma url", "https://example.com/")
    assert (decisao.aprovada, decisao.motivo) == (False, M.ESQUEMA_NAO_PERMITIDO)
    decisao = gate_dns().avaliar_redirect("https://semsufixo.invalid/", PAGINA)
    assert (decisao.aprovada, decisao.motivo) == (False, M.URL_INVALIDA)


def test_destino_sem_sufixo_publico_conhecido_e_negado(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Um destino só chega à conferência do domínio depois do guardrail, e este barra os
    # domínios reservados; por isso o sufixo desconhecido é simulado na leitura do domínio.
    monkeypatch.setattr("raio_x.pistas.politica._registravel", lambda host: None)
    decisao = gate_dns().avaliar_redirect(PAGINA, "https://www.example.com/")
    assert (decisao.aprovada, decisao.motivo) == (False, M.URL_INVALIDA)
    decisao = gate_dns().avaliar_subrecurso(PAGINA, "https://cdn.example.com/a.js")
    assert (decisao.aprovada, decisao.motivo) == (False, M.URL_INVALIDA)


def test_a_cadeia_de_redirects_para_no_primeiro_salto_inseguro() -> None:
    """Um conector falso segue os redirects pedindo o aval do gate a cada salto."""
    gate = gate_dns({"interno.example.com": [INTERNO]})
    saltos = {
        "https://example.com/": "https://www.example.com/",
        "https://www.example.com/": "https://www.example.com/pt",
        "https://www.example.com/pt": "https://interno.example.com/admin",
        "https://interno.example.com/admin": "https://www.example.com/fim",
    }
    visitadas = ["https://example.com/"]
    atual = visitadas[0]
    decisoes = []
    while atual in saltos:
        decisao = gate.avaliar_redirect(atual, saltos[atual])
        decisoes.append(decisao)
        if not decisao.aprovada:
            break
        atual = saltos[atual]
        visitadas.append(atual)
    assert visitadas[-1] == "https://www.example.com/pt"
    assert [d.aprovada for d in decisoes] == [True, True, False]
    assert decisoes[-1].motivo == M.DNS_INTERNO


@pytest.mark.parametrize(
    ("sub", "motivo"),
    [
        ("https://www.example.com/logo.png", ""),
        ("https://cdn.example.com/app.js", ""),
        ("https://cdn.example.net/app.js", M.SUBRECURSO_FORA_DO_DOMINIO),
        ("https://10.0.0.5/pixel.gif", M.HOST_PRIVADO),
        ("https://metadados.example.com/latest", M.DNS_INTERNO),
        ("http://cdn.example.com/app.js", M.ESQUEMA_REBAIXADO),
        ("data:image/png;base64,AAAA", M.ESQUEMA_NAO_PERMITIDO),
        ("blob:https://example.com/x", M.ESQUEMA_NAO_PERMITIDO),
    ],
)
def test_subrecurso_passa_pela_mesma_rede_e_fica_no_dominio_da_pagina(
    sub: str, motivo: str
) -> None:
    gate = gate_dns({"metadados.example.com": ["169.254.169.254"]})
    decisao = gate.avaliar_subrecurso(PAGINA, sub)
    assert decisao.aprovada is (motivo == "")
    assert decisao.motivo == motivo


@pytest.mark.parametrize("metodo", ["avaliar_redirect", "avaliar_subrecurso"])
@pytest.mark.parametrize(
    "par", [(None, PAGINA), (PAGINA, None), (PAGINA, 42), (b"x", PAGINA)]
)
def test_redirect_e_subrecurso_exigem_texto(metodo: str, par: tuple[Any, Any]) -> None:
    with pytest.raises(PistaInvalida):
        getattr(gate_dns(), metodo)(*par)
