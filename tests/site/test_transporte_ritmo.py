"""Transporte do site (#169), critério 2: 1 pedido por segundo por domínio, com relógio falso."""

from transporte_falso import OUTRO, SITE, montar, pagina

from raio_x.site.ritmo import Ritmo
from raio_x.site.transporte import Limites, Motivo


def intervalos(instantes: list[float]) -> list[float]:
    return [b - a for a, b in zip(instantes, instantes[1:], strict=False)]


def test_cinco_paginas_do_mesmo_dominio_saem_a_um_pedido_por_segundo() -> None:
    urls = [f"{SITE}/p{i}" for i in range(5)]
    m = montar({u: pagina() for u in urls})
    for url in urls:
        assert m.transporte.buscar(url).motivo is None
    instantes = m.servidor.instantes()
    assert len(instantes) == 6  # o robots.txt também respeita o ritmo.
    assert intervalos(instantes) == [1.0] * 5
    assert m.relogio.dormidas == [1.0] * 5


def test_tempo_que_ja_passou_conta_para_o_intervalo() -> None:
    m = montar({f"{SITE}/a": pagina(), f"{SITE}/b": pagina()})
    m.transporte.buscar(f"{SITE}/a")
    m.relogio.t += 0.4  # o chamador demorou 0,4 s entre as buscas.
    m.transporte.buscar(f"{SITE}/b")
    assert intervalos(m.servidor.instantes())[-1] == 1.0
    assert abs(m.relogio.dormidas[-1] - 0.6) < 1e-6


def test_depois_de_mais_de_um_segundo_nao_espera() -> None:
    m = montar({f"{SITE}/a": pagina(), f"{SITE}/b": pagina()})
    m.transporte.buscar(f"{SITE}/a")
    m.relogio.t += 3
    m.transporte.buscar(f"{SITE}/b")
    assert m.relogio.dormidas == [
        1.0
    ]  # só a espera entre o robots.txt e a primeira página.


def test_dominios_diferentes_nao_esperam_um_pelo_outro() -> None:
    m = montar({f"{SITE}/a": pagina(), f"{OUTRO}/a": pagina()})
    m.transporte.buscar(f"{SITE}/a")
    m.transporte.buscar(f"{OUTRO}/a")
    por_dominio = {
        d: [t for t, u in m.servidor.pedidos if u.startswith(d)] for d in (SITE, OUTRO)
    }
    assert all(intervalos(t) == [1.0] for t in por_dominio.values())
    assert m.relogio.dormidas == [
        1.0,
        1.0,
    ]  # cada domínio esperou só pelo seu robots.txt.


def test_subdominio_divide_o_ritmo_do_dominio_registravel() -> None:
    www = "https://www.example.com"
    m = montar({f"{SITE}/a": pagina(), f"{www}/a": pagina()})
    m.transporte.buscar(f"{SITE}/a")
    m.transporte.buscar(f"{www}/a")
    instantes = m.servidor.instantes()
    assert min(intervalos(instantes)) == 1.0  # nenhum par de pedidos a menos de 1 s.


def test_o_ritmo_vale_tambem_para_redirects_e_subrecursos() -> None:
    from transporte_falso import redirect

    m = montar(
        {
            f"{SITE}/a": redirect(f"{SITE}/b"),
            f"{SITE}/b": pagina(),
            f"{SITE}/logo.png": pagina(b"png"),
        }
    )
    m.transporte.buscar(f"{SITE}/a")
    m.transporte.buscar_subrecurso(f"{SITE}/b", f"{SITE}/logo.png")
    assert intervalos(m.servidor.instantes()) == [1.0] * 3


def test_o_limite_de_tempo_da_execucao_conta_a_espera_do_ritmo() -> None:
    m = montar(
        {f"{SITE}/a": pagina(), f"{SITE}/b": pagina()},
        limites=Limites(tempo_por_execucao_s=2.5),
    )
    assert m.transporte.buscar(f"{SITE}/a").motivo is None
    # Já se passaram 2 s; o próximo pedido só sairia 1 s depois, acima dos 2,5 s.
    assert m.transporte.buscar(f"{SITE}/b").motivo is None
    assert m.transporte.buscar(f"{SITE}/c").motivo is Motivo.LIMITE_TEMPO_EXECUCAO


def test_ritmo_isolado_espera_o_maior_entre_um_segundo_e_o_crawl_delay() -> None:
    t = [0.0]
    dormidas: list[float] = []

    def dormir(s: float) -> None:
        dormidas.append(s)
        t[0] += s

    ritmo = Ritmo(lambda: t[0], dormir)
    assert ritmo.aguardar("a") == 0.0
    assert ritmo.aguardar("a") == 1.0
    ritmo.registrar_atraso("a", 3.0)
    assert ritmo.aguardar("a") == 3.0
    ritmo.registrar_atraso("a", 2.0)  # o maior atraso vale.
    assert ritmo.intervalo("a") == 3.0
    ritmo.adiar("a", 10.0)
    assert ritmo.aguardar("a") == 10.0
    assert dormidas == [1.0, 3.0, 10.0]
