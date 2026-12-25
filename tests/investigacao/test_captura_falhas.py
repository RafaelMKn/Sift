"""Captura das páginas: falha no meio, medição dos bytes, entrada inválida e privacidade (#350)."""

import logging
from contextlib import nullcontext
from typing import Any

import httpx
import pytest
from captura_sintetica import DOMINIO, LIMITES, Cenario, acao, cenario, resposta
from site_conector import CNPJ, SITE, formatado, html
from transporte_falso import FluxoLento, pagina

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.empresas import IdentidadeInvalida
from raio_x.erros import ErroPersistencia, ExecucaoInvalida
from raio_x.execucao import captura
from raio_x.orquestracao import Dimensoes
from raio_x.pistas import Action, Node, PistaInvalida, Result, ResultadoInvalido
from raio_x.site.manifesto import MANIFESTO
from raio_x.site.transporte import Limites, Transporte


class SnapshotQueFalha:
    """O serviço real, com erro na gravação de número `em` do Snapshot."""

    def __init__(self, c: Cenario, em: int) -> None:
        self._real = c.observacoes
        self._faltam = em

    def __getattr__(self, nome: str) -> Any:
        return getattr(self._real, nome)

    def registrar_snapshot(self, *args: Any, **kwargs: Any) -> Any:
        self._faltam -= 1
        if self._faltam == 0:
            raise ErroPersistencia("disco cheio")
        return self._real.registrar_snapshot(*args, **kwargs)


# ---------------------------------------------------------------------- falha no meio
def test_falha_ao_gravar_uma_pagina_preserva_as_anteriores_e_desfaz_a_dela(
    arm: ArmazenamentoSqlite,
) -> None:
    c = cenario(arm)
    with pytest.raises(ErroPersistencia):
        c.leitor(observacoes=SnapshotQueFalha(c, em=2)).executar(acao())
    assert [o["referencia_de_origem"] for o in c.ocorrencias()] == [f"{SITE}/"]
    assert len(c.snapshots()) == 1
    # Ler de novo completa o que faltou, sem duplicar a que já estava.
    c.leitor().executar(acao())
    assert len(c.ocorrencias()) == len(c.snapshots()) == 5


def test_sem_a_transacao_a_ocorrencia_ficaria_sem_snapshot(
    arm: ArmazenamentoSqlite,
) -> None:
    """Par oposto: é a transação recebida que mantém a ocorrência e o Snapshot juntos."""
    c = cenario(arm)
    leitor = c.leitor(observacoes=SnapshotQueFalha(c, em=2), transacao=nullcontext)
    with pytest.raises(ErroPersistencia):
        leitor.executar(acao())
    assert (len(c.ocorrencias()), len(c.snapshots())) == (2, 1)


# ---------------------------------------------------------------------------- medição
def test_a_acao_custa_uma_acao_e_os_bytes_que_o_transporte_leu(
    arm: ArmazenamentoSqlite,
) -> None:
    c = cenario(arm)
    transportes: list[Transporte] = []

    def abrir(limites: Limites) -> Transporte:
        transportes.append(c.abrir(limites))
        return transportes[-1]

    leitor = c.leitor(abrir=abrir)
    resultado = leitor.executar(acao())
    (transporte,) = transportes
    lidos = transporte.resumo().bytes_lidos
    # As cinco páginas e o corpo do robots.txt que respondeu 404: tudo o que veio pela rede.
    assert lidos > sum(len(t.encode()) for _, t in c.conteudos())
    assert leitor.medir(acao(), resultado) == Dimensoes(acoes=1, bytes=lidos)
    assert leitor.estimar(acao(), MANIFESTO) == Dimensoes(acoes=1, bytes=10 * 1024**2)


def test_corpo_maior_que_o_teto_nao_gasta_mais_que_a_reserva(
    arm: ArmazenamentoSqlite,
) -> None:
    c = cenario(arm)
    corpo = FluxoLento(c.site.relogio, [b"a" * 700] * 5)
    c.site.servidor.rotas = {
        f"{SITE}/": lambda _: httpx.Response(
            200, headers={"content-type": "text/html"}, stream=corpo
        )
    }
    limites = Limites(max_bytes_por_execucao=1000)
    transportes: list[Transporte] = []

    def abrir(recebidos: Limites) -> Transporte:
        transportes.append(c.abrir(recebidos))
        return transportes[-1]

    leitor = c.leitor(limites=limites, abrir=abrir)
    resultado = leitor.executar(acao())
    # O transporte leu um pedaço além do teto antes de parar; a medição não passa da reserva.
    assert transportes[0].resumo().bytes_lidos > 1000
    assert leitor.medir(acao(), resultado) == Dimensoes(acoes=1, bytes=1000)
    assert leitor.medir(acao(), resultado) == leitor.estimar(acao(), MANIFESTO)
    assert c.snapshots() == []


@pytest.mark.parametrize(("sobra", "gravadas"), [(0, 1), (1, 0)])
def test_pagina_no_limite_exato_e_gravada_e_um_byte_a_mais_nao(
    arm: ArmazenamentoSqlite, sobra: int, gravadas: int
) -> None:
    robots = b"User-agent: *\nDisallow:\n"
    corpo = html("<h1>Clínica Teste</h1>").ljust(1000 - len(robots) + sobra)
    c = cenario(
        arm,
        {
            f"{SITE}/robots.txt": resposta(robots, "text/plain"),
            f"{SITE}/": resposta(corpo),
        },
    )
    leitor = c.leitor(limites=Limites(max_bytes_por_execucao=1000))
    resultado = leitor.executar(acao())
    assert leitor.medir(acao(), resultado).bytes <= 1000
    assert len(c.snapshots()) == gravadas
    if gravadas:
        assert leitor.medir(acao(), resultado).bytes == 1000


def test_cada_site_tem_o_proprio_limite_e_o_ritmo_e_compartilhado(
    arm: ArmazenamentoSqlite,
) -> None:
    outro = "https://example.org"
    c = cenario(
        arm, {f"{s}/": pagina(html("<h1>Clínica Teste</h1>")) for s in (SITE, outro)}
    )
    leitor = c.leitor()
    leitor.executar(acao())
    leitor.executar(acao("example.org"))
    leitor.executar(acao())
    assert c.abertos == [LIMITES] * 3
    assert (
        Limites(
            max_paginas_por_host=5,
            max_paginas_por_execucao=5,
            max_bytes_por_execucao=10 * 1024**2,
        )
        == LIMITES
    )
    primeira, segunda = c.site.servidor.instantes("example.com/")
    assert segunda > primeira  # voltar ao domínio respeita o intervalo


def test_medir_uma_acao_que_o_leitor_nao_leu_e_recusado(
    arm: ArmazenamentoSqlite,
) -> None:
    leitor = cenario(arm).leitor()
    leitor.executar(acao())
    nao_lida = acao("example.org")
    with pytest.raises(ExecucaoInvalida):
        leitor.medir(nao_lida, Result(nao_lida, ()))


# --------------------------------------------------------------------- entrada inválida
@pytest.mark.parametrize(
    ("campo", "valor", "erro"),
    [
        ("ws", "", IdentidadeInvalida),
        ("execucao", "", ExecucaoInvalida),
        ("execucao", None, ExecucaoInvalida),
        ("limites", None, ExecucaoInvalida),
    ],
)
def test_o_leitor_recusa_entrada_invalida_antes_da_rede(
    arm: ArmazenamentoSqlite, campo: str, valor: Any, erro: type[Exception]
) -> None:
    c = cenario(arm)
    with pytest.raises(erro):
        c.leitor(**{campo: valor})
    assert c.site.servidor.pedidos == []


@pytest.mark.parametrize(
    "outra",
    [
        Action("outra_acao", acao().recurso, acao().escopo, acao().adaptador),
        Action(acao().acao, acao().recurso, acao().escopo, "outro_leitor"),
        Action(acao().acao, Node("cnpj", CNPJ), acao().escopo, acao().adaptador),
    ],
    ids=["acao", "adaptador", "recurso"],
)
def test_acao_de_outro_adaptador_e_recusada_sem_pedido(
    arm: ArmazenamentoSqlite, outra: Action
) -> None:
    c = cenario(arm)
    with pytest.raises(PistaInvalida):
        c.leitor().executar(outra)
    assert (c.abertos, c.ocorrencias()) == ([], [])


# -------------------------------------------------------------------------- privacidade
def _do_sift(caplog: pytest.LogCaptureFixture) -> str:
    # O logger do `httpx` registra URL no nível INFO e não é configurado aqui (site.md).
    return " ".join(
        str(vars(r)) for r in caplog.records if r.name.split(".")[0] == "sift"
    )


def _sem_dado(texto: str) -> None:
    for marca in (DOMINIO, "https://", CNPJ, formatado(CNPJ), "Clínica"):
        assert marca not in texto


def test_falha_na_leitura_nao_mostra_o_site_no_erro_nem_no_log(
    arm: ArmazenamentoSqlite,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    c = cenario(arm)

    def explode(*_: object) -> None:
        raise LookupError(f"{SITE}/ Clínica {CNPJ} {formatado(CNPJ)}")

    monkeypatch.setattr(captura, "ler_site", explode)
    with (
        caplog.at_level(logging.DEBUG),
        pytest.raises(ResultadoInvalido) as erro,
    ):
        c.leitor().executar(acao())
    assert (erro.value.__cause__, erro.value.__context__) == (None, None)
    _sem_dado(f"{erro.value} {erro.value!r}")
    texto = _do_sift(caplog)
    assert "leitura_do_site_falhou" in texto
    assert "LookupError" in texto
    _sem_dado(texto)
    assert c.ocorrencias() == []


def test_leitura_que_deu_certo_nao_escreve_no_log_nem_no_repr(
    arm: ArmazenamentoSqlite, caplog: pytest.LogCaptureFixture
) -> None:
    c = cenario(arm)
    leitor = c.leitor()
    with caplog.at_level(logging.DEBUG):
        assert leitor.executar(acao()).arestas
    _sem_dado(_do_sift(caplog))
    _sem_dado(repr(leitor))
    # Par oposto: o conferidor acusa um texto que traz o dado.
    with pytest.raises(AssertionError):
        _sem_dado(str(c.conteudos()))


@pytest.mark.parametrize("charset", ["hex", "undefined", "punycode"])
def test_charset_que_nao_e_de_texto_e_lido_e_guardado_em_utf_8(
    arm: ArmazenamentoSqlite, charset: str
) -> None:
    """O par oposto, `iso-8859-1`, está em `test_captura_paginas.py`."""
    corpo = html(f"<p>Clínica São João - CNPJ {formatado(CNPJ)}</p>")
    c = cenario(arm, {f"{SITE}/": resposta(corpo, f"text/html; charset={charset}")})
    resultado = c.leitor().executar(acao())
    assert resultado.falha is None and len(resultado.arestas) == 1
    assert c.conteudos() == [(f"{SITE}/", corpo.decode("utf-8"))]


def test_soma_das_paginas_acima_do_limite_do_site(arm):
    inicial = html('<a href="/sobre">Sobre</a>').ljust(600)
    c = cenario(
        arm,
        {
            f"{SITE}/": pagina(inicial),
            f"{SITE}/sobre": pagina(html("Texto").ljust(600)),
        },
    )
    leitor = c.leitor(limites=Limites(max_bytes_por_execucao=1000))
    resultado = leitor.executar(acao())
    assert f"{SITE}/sobre" in c.site.servidor.urls()
    assert [s["url"] for s in c.snapshots()] == [f"{SITE}/"]
    # Content-Length permite recusar a segunda antes de ler o corpo.
    assert leitor.medir(acao(), resultado).bytes == 604
