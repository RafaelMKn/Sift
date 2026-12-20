"""Transporte do site (#169), critério 4: 403 e captcha encerram o domínio; 429 respeita o
Retry-After com teto. Relógio falso, servidor falso, sem rede."""

import httpx
import pytest
from transporte_falso import (
    OUTRO,
    SITE,
    FluxoLento,
    FluxoQuebrado,
    GateSintetico,
    Limites,
    montar,
    pagina,
)

from raio_x.site.transporte import Motivo

ROBOTS = f"{SITE}/robots.txt"


def resposta(status: int, corpo: bytes = b"", **cabecalhos: str) -> httpx.Response:
    return httpx.Response(
        status, headers={"content-type": "text/html", **cabecalhos}, content=corpo
    )


@pytest.mark.parametrize(
    ("status", "motivo"),
    [
        (403, Motivo.BLOQUEIO),
        (407, Motivo.BLOQUEIO),
        (451, Motivo.BLOQUEIO),
        (401, Motivo.EXIGE_LOGIN),
    ],
)
def test_status_de_bloqueio_encerra_o_dominio(status: int, motivo: Motivo) -> None:
    m = montar({f"{SITE}/a": resposta(status, b"proibido"), f"{SITE}/b": pagina()})
    primeiro = m.transporte.buscar(f"{SITE}/a")
    assert (primeiro.motivo, primeiro.status) == (motivo, status)
    assert primeiro.corpo == b""
    pedidos = len(m.servidor.pedidos)
    segundo = m.transporte.buscar(f"{SITE}/b")
    assert (segundo.motivo, segundo.detalhe) == (Motivo.DOMINIO_ENCERRADO, motivo.value)
    assert len(m.servidor.pedidos) == pedidos  # nenhum pedido novo a esse domínio.
    assert m.transporte.resumo().dominios_encerrados == {"example.com": motivo}


def test_o_bloqueio_de_um_dominio_nao_afeta_outro() -> None:
    m = montar({f"{SITE}/a": resposta(403), f"{OUTRO}/a": pagina()})
    assert m.transporte.buscar(f"{SITE}/a").motivo is Motivo.BLOQUEIO
    assert m.transporte.buscar(f"{OUTRO}/a").motivo is None


def test_o_bloqueio_vale_tambem_para_subrecursos_e_subdominios() -> None:
    m = montar({f"{SITE}/a": resposta(403)})
    m.transporte.buscar(f"{SITE}/a")
    for url in (f"{SITE}/logo.png", "https://www.example.com/x"):
        assert (
            m.transporte.buscar_subrecurso(f"{SITE}/a", url).motivo
            is Motivo.DOMINIO_ENCERRADO
        )
    assert (
        m.transporte.buscar("https://www.example.com/x").motivo
        is Motivo.DOMINIO_ENCERRADO
    )


@pytest.mark.parametrize("status", [401, 403, 407, 451])
def test_robots_bloqueado_encerra_o_dominio_sem_pedir_a_pagina(status: int) -> None:
    m = montar({ROBOTS: resposta(status), f"{SITE}/a": pagina()})
    assert m.transporte.buscar(f"{SITE}/a").motivo in (
        Motivo.BLOQUEIO,
        Motivo.EXIGE_LOGIN,
    )
    assert m.servidor.urls() == [ROBOTS]


CAPTCHA = b"<html><div class='g-recaptcha'>captcha</div></html>"
DESAFIO = b"<html><title>Just a moment...</title><div id='cf-challenge'></div></html>"


@pytest.mark.parametrize(
    ("status", "corpo"),
    [
        (200, CAPTCHA),
        (200, DESAFIO),
        (503, DESAFIO),
        (500, CAPTCHA),
    ],
)
def test_captcha_ou_desafio_encerra_o_dominio(status: int, corpo: bytes) -> None:
    m = montar({f"{SITE}/a": resposta(status, corpo), f"{SITE}/b": pagina()})
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert resultado.motivo is Motivo.DESAFIO
    assert resultado.corpo == b""
    assert m.transporte.buscar(f"{SITE}/b").motivo is Motivo.DOMINIO_ENCERRADO
    assert f"{SITE}/b" not in m.servidor.urls()


@pytest.mark.parametrize("status", [401, 403, 407, 451])
def test_o_status_de_recusa_prevalece_sobre_o_marcador_de_desafio(status: int) -> None:
    m = montar({f"{SITE}/a": resposta(status, CAPTCHA), f"{SITE}/b": pagina()})
    resultado = m.transporte.buscar(f"{SITE}/a")
    esperado = Motivo.EXIGE_LOGIN if status == 401 else Motivo.BLOQUEIO
    assert (resultado.motivo, resultado.status) == (esperado, status)
    assert m.transporte.buscar(f"{SITE}/b").motivo is Motivo.DOMINIO_ENCERRADO


def test_pagina_grande_que_cita_captcha_nao_e_desafio() -> None:
    corpo = b"<html>" + b"x" * 20000 + b" captcha </html>"
    m = montar({f"{SITE}/a": resposta(200, corpo)})
    assert m.transporte.buscar(f"{SITE}/a").motivo is None


def test_marcador_de_captcha_em_arquivo_que_nao_e_html_nao_conta() -> None:
    m = montar(
        {
            f"{SITE}/a": httpx.Response(
                200, headers={"content-type": "text/plain"}, content=b"captcha"
            )
        }
    )
    assert m.transporte.buscar(f"{SITE}/a").motivo is None


@pytest.mark.parametrize("status", [404, 410, 500, 503])
def test_erro_comum_nao_encerra_o_dominio_e_nao_entrega_corpo(status: int) -> None:
    m = montar({f"{SITE}/a": resposta(status, b"erro"), f"{SITE}/b": pagina()})
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert (resultado.status, resultado.motivo, resultado.corpo) == (status, None, b"")
    assert m.transporte.buscar(f"{SITE}/b").motivo is None


# --------------------------------------------------------------------------------------- 429
def limitado(vezes: int, **cabecalhos: str):  # type: ignore[no-untyped-def]
    """Rota que responde 429 nas primeiras `vezes` chamadas e 200 depois."""
    chamadas = {"n": 0}

    def rota(_: httpx.Request) -> httpx.Response:
        chamadas["n"] += 1
        if chamadas["n"] <= vezes:
            return httpx.Response(429, headers=cabecalhos, content=b"devagar")
        return pagina()

    return rota


def test_429_espera_o_retry_after_e_tenta_de_novo_uma_vez() -> None:
    m = montar({f"{SITE}/a": limitado(1, **{"retry-after": "7"})})
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert (resultado.motivo, resultado.status) == (None, 200)
    pedidos = m.servidor.instantes("/a")
    assert pedidos[1] - pedidos[0] == 7.0  # nem um segundo a menos.
    assert m.relogio.dormidas == [
        1.0,
        7.0,
    ]  # 1 s do robots.txt à página, depois o Retry-After.


def test_429_com_retry_after_no_teto_e_respeitado() -> None:
    m = montar(
        {f"{SITE}/a": limitado(1, **{"retry-after": "30"})},
        limites=Limites(retry_after_max_s=30),
    )
    assert m.transporte.buscar(f"{SITE}/a").status == 200
    assert m.relogio.dormidas[-1] == 30.0


def test_429_com_retry_after_acima_do_teto_encerra_o_dominio_sem_esperar() -> None:
    m = montar(
        {f"{SITE}/a": limitado(1, **{"retry-after": "31"})},
        limites=Limites(retry_after_max_s=30),
    )
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert (resultado.motivo, resultado.status) == (
        Motivo.RETRY_AFTER_ACIMA_DO_TETO,
        429,
    )
    assert m.relogio.dormidas == [1.0]  # só o ritmo normal: não dormiu os 31 s.
    assert len(m.servidor.instantes("/a")) == 1  # e não insistiu.
    assert m.transporte.buscar(f"{SITE}/b").motivo is Motivo.DOMINIO_ENCERRADO


def test_429_que_se_repete_depois_da_espera_encerra_o_dominio() -> None:
    m = montar({f"{SITE}/a": limitado(5, **{"retry-after": "2"})})
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert resultado.motivo is Motivo.LIMITE_429
    assert len(m.servidor.instantes("/a")) == 2  # um pedido e uma nova tentativa, só.
    assert m.transporte.buscar(f"{SITE}/a").motivo is Motivo.DOMINIO_ENCERRADO


@pytest.mark.parametrize(
    "valor", [None, "", "abc", "-5", "1.5", "12345678901", "Sun, 99 Foo 2026"]
)
def test_429_sem_retry_after_legivel_encerra_o_dominio(valor: str | None) -> None:
    cabecalhos = {} if valor is None else {"retry-after": valor}
    m = montar({f"{SITE}/a": limitado(1, **cabecalhos)})
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert resultado.motivo is Motivo.RETRY_AFTER_INVALIDO
    assert len(m.servidor.instantes("/a")) == 1


def test_429_com_retry_after_em_data_http_espera_a_diferenca() -> None:
    # O relógio de parede falso marca 2026-12-20 12:00:00 UTC no início.
    data = "Sun, 20 Dec 2026 12:00:09 GMT"
    m = montar({f"{SITE}/a": limitado(1, **{"retry-after": data})})
    assert m.transporte.buscar(f"{SITE}/a").status == 200
    pedidos = m.servidor.instantes("/a")
    assert pedidos[1] - pedidos[0] >= 8.0  # 9 s a partir do instante da resposta.


def test_429_com_data_no_passado_nao_espera_alem_do_ritmo() -> None:
    m = montar(
        {f"{SITE}/a": limitado(1, **{"retry-after": "Sun, 20 Dec 2026 11:00:00 GMT"})}
    )
    assert m.transporte.buscar(f"{SITE}/a").status == 200
    assert m.relogio.dormidas[-1] == 1.0


def test_429_no_robots_txt_tambem_espera_e_tenta_uma_vez() -> None:
    m = montar({ROBOTS: limitado(1, **{"retry-after": "3"}), f"{SITE}/a": pagina()})
    assert m.transporte.buscar(f"{SITE}/a").status == 200
    robots = m.servidor.instantes("/robots.txt")
    assert robots[1] - robots[0] == 3.0


# ------------------------------------------- recusa por status mesmo se a leitura do corpo falha
FALHAS_DE_LEITURA = ["acima_do_teto", "content_length", "leitura_cai", "tempo"]


def rota_com_falha(m, status: int, falha: str):  # type: ignore[no-untyped-def]
    """Resposta de recusa cujo corpo estoura o teto, mente no tamanho, cai ou demora."""
    cabecalhos = {"content-type": "text/html"}
    if falha == "acima_do_teto":
        fluxo = FluxoLento(m.relogio, [b"a" * 400] * 3)
    elif falha == "content_length":
        fluxo = FluxoLento(m.relogio, [b"a"])
        cabecalhos["content-length"] = "5000"
    elif falha == "leitura_cai":
        fluxo = FluxoQuebrado([b"a"], httpx.ReadError("conexão caiu"))
    else:
        fluxo = FluxoLento(m.relogio, [b"a"] * 10, por_pedaco=2.0)
    return httpx.Response(status, headers=cabecalhos, stream=fluxo)


def limites_de_leitura() -> Limites:
    return Limites(max_bytes_por_pagina=1000, tempo_por_pagina_s=5.0)


@pytest.mark.parametrize("falha", FALHAS_DE_LEITURA)
@pytest.mark.parametrize(
    ("status", "motivo"),
    [
        (401, Motivo.EXIGE_LOGIN),
        (403, Motivo.BLOQUEIO),
        (407, Motivo.BLOQUEIO),
        (451, Motivo.BLOQUEIO),
    ],
)
def test_recusa_encerra_o_dominio_mesmo_se_a_leitura_do_corpo_falha(
    status: int, motivo: Motivo, falha: str
) -> None:
    m = montar({f"{SITE}/b": pagina()}, limites=limites_de_leitura())
    m.servidor.rotas[f"{SITE}/a"] = rota_com_falha(m, status, falha)
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert (resultado.motivo, resultado.status) == (motivo, status)
    assert resultado.corpo == b""
    pedidos = len(m.servidor.pedidos)
    segundo = m.transporte.buscar(f"{SITE}/b")
    assert (segundo.motivo, segundo.detalhe) == (Motivo.DOMINIO_ENCERRADO, motivo.value)
    assert len(m.servidor.pedidos) == pedidos  # a próxima busca do domínio não sai.
    assert m.transporte.resumo().dominios_encerrados == {"example.com": motivo}


@pytest.mark.parametrize("falha", FALHAS_DE_LEITURA)
@pytest.mark.parametrize("status", [401, 403, 407, 451])
def test_robots_recusado_encerra_o_dominio_mesmo_se_a_leitura_do_corpo_falha(
    status: int, falha: str
) -> None:
    m = montar({f"{SITE}/a": pagina()}, limites=limites_de_leitura())
    m.servidor.rotas[ROBOTS] = rota_com_falha(m, status, falha)
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert resultado.motivo in (Motivo.BLOQUEIO, Motivo.EXIGE_LOGIN)
    assert m.servidor.urls() == [ROBOTS]  # a página nunca foi pedida.
    assert m.transporte.buscar(f"{SITE}/a").motivo is Motivo.DOMINIO_ENCERRADO
    assert m.servidor.urls() == [ROBOTS]


def test_erro_comum_com_corpo_que_cai_nao_encerra_o_dominio() -> None:
    # Só o status de recusa fecha o domínio; um 500 com leitura quebrada é falha técnica.
    m = montar({f"{SITE}/b": pagina()}, limites=limites_de_leitura())
    m.servidor.rotas[f"{SITE}/a"] = rota_com_falha(m, 500, "leitura_cai")
    assert m.transporte.buscar(f"{SITE}/a").motivo is Motivo.ERRO_DE_REDE
    assert m.transporte.buscar(f"{SITE}/b").motivo is None


# ----------------------------------------------------- nova consulta ao Gate antes de repetir
def test_429_repete_o_pedido_so_se_o_gate_aprovar_de_novo_a_pagina() -> None:
    a = f"{SITE}/a"
    gate = GateSintetico(negar_depois={a: (1, "autorizacao_vencida")})
    m = montar({a: limitado(1, **{"retry-after": "2"})}, gate=gate)
    resultado = m.transporte.buscar(a)
    assert (resultado.motivo, resultado.detalhe) == (
        Motivo.NEGADO_PELO_GATE,
        "autorizacao_vencida",
    )
    assert len(m.servidor.instantes("/a")) == 1  # a nova tentativa não saiu.
    assert gate.consultas[a] == 2  # uma consulta por envio, a segunda depois da espera.


def test_429_com_gate_que_continua_aprovando_consulta_duas_vezes() -> None:
    a = f"{SITE}/a"
    m = montar({a: limitado(1, **{"retry-after": "2"})})
    assert m.transporte.buscar(a).status == 200
    assert m.gate.consultas[a] == 2 and len(m.servidor.instantes("/a")) == 2


def test_429_depois_de_redirect_repete_a_consulta_do_redirect() -> None:
    b = f"{SITE}/b"
    gate = GateSintetico(negar_depois={b: (1, "redirect_vencido")})
    m = montar(
        {
            f"{SITE}/a": httpx.Response(302, headers={"location": "/b"}),
            b: limitado(1, **{"retry-after": "2"}),
        },
        gate=gate,
    )
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert (resultado.motivo, resultado.detalhe) == (
        Motivo.NEGADO_PELO_GATE,
        "redirect_vencido",
    )
    assert len(m.servidor.instantes("/b")) == 1
    assert ("redirect", f"{SITE}/a", b) in m.gate.chamadas
    assert gate.consultas[b] == 2


def test_429_em_subrecurso_repete_a_consulta_de_subrecurso() -> None:
    img = f"{SITE}/logo.png"
    gate = GateSintetico(negar_depois={img: (1, "subrecurso_vencido")})
    m = montar({img: limitado(1, **{"retry-after": "2"})}, gate=gate)
    resultado = m.transporte.buscar_subrecurso(f"{SITE}/a", img)
    assert (resultado.motivo, resultado.detalhe) == (
        Motivo.NEGADO_PELO_GATE,
        "subrecurso_vencido",
    )
    assert len(m.servidor.instantes("/logo.png")) == 1


def test_429_no_robots_repete_a_consulta_do_robots_e_a_negacao_encerra_o_dominio() -> (
    None
):
    gate = GateSintetico(negar_depois={ROBOTS: (1, "robots_vencido")})
    m = montar(
        {ROBOTS: limitado(1, **{"retry-after": "3"}), f"{SITE}/a": pagina()}, gate=gate
    )
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert (resultado.motivo, resultado.detalhe) == (
        Motivo.NEGADO_PELO_GATE,
        "robots_vencido",
    )
    assert m.servidor.urls() == [ROBOTS]  # nem o segundo robots.txt, nem a página.
    assert gate.consultas[ROBOTS] == 2
    assert m.transporte.buscar(f"{SITE}/a").motivo is Motivo.DOMINIO_ENCERRADO


# ------------------------------------------- a espera do 429 vem antes da nova consulta ao Gate
def _caminho_com_429(caminho: str, gate: GateSintetico, espera: str = "2"):  # type: ignore[no-untyped-def]
    """Monta um dos quatro caminhos com um 429 no primeiro envio; devolve `(m, url, buscar)`."""
    a, b, img = f"{SITE}/a", f"{SITE}/b", f"{SITE}/logo.png"
    retry = {"retry-after": espera}
    if caminho == "pagina":
        m = montar({a: limitado(1, **retry)}, gate=gate)
        return m, a, lambda: m.transporte.buscar(a)
    if caminho == "redirect":
        rotas = {
            a: httpx.Response(302, headers={"location": "/b"}),
            b: limitado(1, **retry),
        }
        m = montar(rotas, gate=gate)
        return m, b, lambda: m.transporte.buscar(a)
    if caminho == "subrecurso":
        m = montar({img: limitado(1, **retry)}, gate=gate)
        return m, img, lambda: m.transporte.buscar_subrecurso(a, img)
    m = montar({ROBOTS: limitado(1, **retry), a: pagina()}, gate=gate)
    return m, ROBOTS, lambda: m.transporte.buscar(a)


CAMINHOS = ["pagina", "redirect", "subrecurso", "robots"]


@pytest.mark.parametrize("caminho", CAMINHOS)
def test_429_espera_antes_de_consultar_o_gate_e_so_depois_envia(caminho: str) -> None:
    gate = GateSintetico()
    m, url, buscar = _caminho_com_429(caminho, gate)
    assert buscar().motivo is None
    envios = m.servidor.instantes(url.removeprefix(SITE))
    consultas = gate.instantes[url]
    assert len(envios) == 2 and gate.consultas[url] == 2
    # Espera, consulta e envio: a segunda consulta sai depois do Retry-After e no instante do envio.
    assert envios[1] - envios[0] >= 2.0
    assert consultas[1] - envios[0] >= 2.0
    assert consultas[1] == envios[1]


@pytest.mark.parametrize("caminho", CAMINHOS)
def test_429_gate_que_nega_depois_da_espera_nao_deixa_o_envio_sair(
    caminho: str,
) -> None:
    gate = GateSintetico()
    m, url, buscar = _caminho_com_429(caminho, gate)
    gate.negar_depois[url] = (1, "autorizacao_vencida")
    resultado = buscar()
    assert (resultado.motivo, resultado.detalhe) == (
        Motivo.NEGADO_PELO_GATE,
        "autorizacao_vencida",
    )
    envios = m.servidor.instantes(url.removeprefix(SITE))
    assert len(envios) == 1  # só o primeiro, que levou o 429.
    assert gate.instantes[url][1] - envios[0] >= 2.0  # a negação veio depois da espera.


# ------------------------------------- prazo da execução conferido quando o Gate responde (L-075)
def _gate_lento(url: str, n: int, **kwargs):  # type: ignore[no-untyped-def]
    return GateSintetico(demoras={(url, n): 400.0}, **kwargs)


def test_prazo_vencido_durante_o_gate_da_pagina_vale_mais_que_a_negacao() -> None:
    a = f"{SITE}/a"
    gate = _gate_lento(a, 1, negados={a: "politica"})
    m = montar({a: pagina()}, limites=Limites(tempo_por_execucao_s=300.0), gate=gate)
    resultado = m.transporte.buscar(a)
    assert resultado.motivo is Motivo.LIMITE_TEMPO_EXECUCAO
    assert m.transporte.resumo().parada is Motivo.LIMITE_TEMPO_EXECUCAO
    assert m.servidor.urls() == []


def test_prazo_vencido_durante_o_gate_aprovado_tambem_nao_envia_nada() -> None:
    a = f"{SITE}/a"
    m = montar(
        {a: pagina()},
        limites=Limites(tempo_por_execucao_s=300.0),
        gate=_gate_lento(a, 1),
    )
    assert m.transporte.buscar(a).motivo is Motivo.LIMITE_TEMPO_EXECUCAO
    assert m.servidor.urls() == []


def test_prazo_vencido_durante_o_gate_do_redirect_vale_mais_que_a_negacao() -> None:
    a, b = f"{SITE}/a", f"{SITE}/b"
    gate = _gate_lento(b, 1, negados={b: "politica"})
    m = montar(
        {a: httpx.Response(302, headers={"location": "/b"}), b: pagina()},
        limites=Limites(tempo_por_execucao_s=300.0),
        gate=gate,
    )
    assert m.transporte.buscar(a).motivo is Motivo.LIMITE_TEMPO_EXECUCAO
    assert b not in m.servidor.urls()


def test_prazo_vencido_durante_o_gate_do_subrecurso_vale_mais_que_a_negacao() -> None:
    img = f"{SITE}/logo.png"
    gate = _gate_lento(img, 1, negados={img: "politica"})
    m = montar({img: pagina()}, limites=Limites(tempo_por_execucao_s=300.0), gate=gate)
    resultado = m.transporte.buscar_subrecurso(f"{SITE}/a", img)
    assert resultado.motivo is Motivo.LIMITE_TEMPO_EXECUCAO
    assert m.servidor.urls() == []


def test_prazo_vencido_durante_o_gate_do_robots_vale_mais_que_a_negacao() -> None:
    gate = _gate_lento(ROBOTS, 1, negados={ROBOTS: "politica"})
    m = montar(
        {f"{SITE}/a": pagina()},
        limites=Limites(tempo_por_execucao_s=300.0),
        gate=gate,
    )
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert resultado.motivo is Motivo.LIMITE_TEMPO_EXECUCAO
    assert m.servidor.urls() == []


@pytest.mark.parametrize("nega", [True, False])
def test_prazo_vencido_durante_o_gate_depois_do_429_nao_reenvia(nega: bool) -> None:
    a = f"{SITE}/a"
    gate = _gate_lento(a, 2, negados={})
    if nega:
        gate.negar_depois[a] = (1, "politica")
    m = montar(
        {a: limitado(1, **{"retry-after": "2"})},
        limites=Limites(tempo_por_execucao_s=300.0),
        gate=gate,
    )
    resultado = m.transporte.buscar(a)
    assert resultado.motivo is Motivo.LIMITE_TEMPO_EXECUCAO
    assert len(m.servidor.instantes("/a")) == 1


def test_gate_dentro_do_prazo_continua_decidindo_normalmente() -> None:
    a = f"{SITE}/a"
    gate = GateSintetico(negados={a: "politica"}, demoras={(a, 1): 5.0})
    m = montar({a: pagina()}, limites=Limites(tempo_por_execucao_s=300.0), gate=gate)
    resultado = m.transporte.buscar(a)
    assert (resultado.motivo, resultado.detalhe) == (
        Motivo.NEGADO_PELO_GATE,
        "politica",
    )
    assert m.transporte.resumo().parada is None


# ----------------------------- o intervalo do próximo pedido conta do envio real do reenvio
@pytest.mark.parametrize("caminho", CAMINHOS)
def test_gate_lento_no_reenvio_do_429_nao_encurta_o_intervalo_do_pedido_seguinte(
    caminho: str,
) -> None:
    gate = GateSintetico()
    m, url, buscar = _caminho_com_429(caminho, gate)
    gate.demoras[(url, 2)] = 3.0  # o Gate aprova, mas leva 3 s na consulta do reenvio.
    assert buscar().motivo is None
    m.transporte.buscar(f"{SITE}/proxima")
    pedidos = m.servidor.pedidos
    reenvio = [i for i, (_, u) in enumerate(pedidos) if u == url][1]
    envio, seguinte = pedidos[reenvio][0], pedidos[reenvio + 1][0]
    assert envio - m.servidor.instantes(url.removeprefix(SITE))[0] >= 2.0 + 3.0
    assert seguinte - envio >= 1.0  # o intervalo mínimo vale a partir do envio real.
