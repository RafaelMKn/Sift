"""#530, regra 7: a conferência de contato bloqueado termina no prazo com qualquer conteúdo.

Só dado sintético.
"""

import json
import os
import random
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from functools import partial

import pytest

from raio_x.exportar import BloqueadosNoTexto
from raio_x.exportar.texto import emails
from raio_x.listas.bloqueio import Bloqueio, MotivoDoBloqueio, TipoDeBloqueio
from raio_x.web.empresas_contatos import TEXTO_BLOQUEADO
from raio_x.web.lojas_contatos import BloqueiosDasLojas

WS = "ws-tempo"
PAGINA, PRAZO = 300_000, 2.0


def _bloqueios(por_tipo: int = 33) -> list[Bloqueio]:
    agora = datetime(2026, 1, 1, tzinfo=UTC)
    valores = []
    for i in range(por_tipo):
        valores += [
            (TipoDeBloqueio.TELEFONE, f"+55119876{i:05d}"),
            (TipoDeBloqueio.EMAIL, f"x{i}@example.com"),
            (TipoDeBloqueio.DOMINIO, f"example-b{i}.com.br"),
        ]
    motivo = MotivoDoBloqueio.DECISAO_DO_OPERADOR
    return [
        Bloqueio(WS, f"b{n}", tipo, valor, motivo, agora)
        for n, (tipo, valor) in enumerate(valores)
    ]


def _bloqueio(tipo: TipoDeBloqueio, valor: str) -> Bloqueio:
    agora = datetime(2026, 1, 1, tzinfo=UTC)
    motivo = MotivoDoBloqueio.DECISAO_DO_OPERADOR
    return Bloqueio(WS, f"{tipo}:{valor}", tipo, valor, motivo, agora)


def _repetido(peca: str, abre: str = "") -> str:
    return (abre + peca * (PAGINA // len(peca) + 1))[:PAGINA]


def _sorteado(semente: int, pecas: str | tuple[str, ...]) -> str:
    sorteio = random.Random(semente)  # noqa: S311 — semente fixa para o teste repetir.
    return "".join(sorteio.choices(pecas, k=PAGINA))[:PAGINA]


def _enderecos(molde: str) -> str:
    """Só endereços inteiros: um cortado no fim seria ilegível, e isso é outra regra."""
    texto = " ".join(molde.format(i) for i in range(30_000))
    return texto[: texto.rfind(" ", 0, PAGINA)]


#: Uma linha de lista de contatos: a página inteira fica abaixo do limite de arrobas.
_LINHA = (
    "Filial {0}, pedidos e dúvidas com atendimento.{0}@example-filial-{0}.com.br hoje."
)


#: O texto e se ele sai oculto: só quando há candidato longo demais, arrobas demais ou leitura
#: grande demais para conferir.
FORMATOS = {
    "texto comum": (
        _repetido("Atendemos de segunda a sexta, para todo o país. "),
        False,
    ),
    "endereços livres": (
        _repetido(
            "Fale com fale@example.net ou ligue 5555-0202, de segunda a sexta-feira. "
        ),
        False,
    ),
    "letras": (_repetido("a"), False),
    "letras acentuadas": (_repetido("é"), False),
    "misto 1": (_repetido("é", "a@"), True),
    "misto 2": (_repetido("é", "@"), False),
    "misto 3": (
        _repetido("é", _repetido("é")[: PAGINA // 2] + "@"),
        True,
    ),
    "arrobas": (_repetido("a@"), None),
    "pontos": (_repetido("a."), False),
    "números com ponto": (_repetido("a.1."), False),
    "dígitos": (_repetido("1"), False),
    "dígitos com vírgula": (_repetido("1,"), False),
    "blocos de oito": (_repetido("12345678,"), False),
    "colchetes": (_repetido("[a]("), False),
    "codificado": (_repetido("%40"), True),
    "codificado sem arroba": (_repetido("%2e%20%2f"), False),
    "entidades": (_repetido("&amp;amp;"), False),
    "invisíveis": (_repetido("a\u200b"), False),
    "combinantes": (_repetido("\u0301\u0316", "a"), False),
    "teclas": (_repetido("1\ufe0f\u20e3"), False),
    "e-mails distintos": (_enderecos(_LINHA), False),
    "e-mails e entidade": ("&amp; " + _enderecos(_LINHA), False),
    "e-mails demais": (_enderecos("u{0}@example-{0}.com"), True),
    "e-mails acentuados": (_enderecos("é{0}@example-é{0}.com"), True),
    "arroba por extenso": (_repetido("a arroba b ponto "), None),
    "sorteado": (_sorteado(530, "aé1@ .,-_()[]%&#;:/?=\u200b\u0301"), None),
    "sorteado sem espaço": (_sorteado(531, "abé@._-1"), None),
    "leitura acima do limite": (_repetido("\ufdfa"), True),
    "leitura acima do limite, sorteada": (
        _sorteado(537, ("\ufdfa", "a", " ")),
        True,
    ),
    "leitura pouco acima do limite": (_repetido("a, b\u2026 "), True),
}


@pytest.mark.parametrize(
    "formato", [n for n, (_, oculto) in FORMATOS.items() if oculto is not None]
)
def test_issue_530_regra_decide_300_mil_caracteres(formato):
    texto, oculto = FORMATOS[formato]

    assert BloqueadosNoTexto(_bloqueios(), WS).em(texto) is oculto


@pytest.mark.parametrize(
    "texto,oculto",
    [
        ("u" * 308 + "@example.net", False),  # 320 caracteres: conferido
        ("u" * 309 + "@example.net", True),
        ("é" * 400 + "@example.net", True),
        ("u" * 400 + " arroba example.net", True),
        ("Fale com u@example-" + "a" * 400 + ".com", True),
        ("Código " + "u" * 4_000, False),  # sem arroba não é candidato
    ],
    ids=["no limite", "um a mais", "acentuado", "por extenso", "domínio", "sem arroba"],
)
def test_issue_530_candidato_longo_demais_conta_como_contato(texto, oculto):
    assert BloqueadosNoTexto(_bloqueios(1), WS).em(texto) is oculto


@pytest.mark.parametrize(
    "arroba", ["@", "\uff20", "%40"], ids=["arroba", "largura cheia", "codificada"]
)
def test_issue_530_arrobas_demais_contam_como_contato(arroba):
    regra = BloqueadosNoTexto(_bloqueios(1), WS)

    assert regra.em(f"{arroba} " * 5_000) is False
    assert regra.em(f"{arroba} " * 5_001) is True


def test_issue_530_sem_bloqueio_de_contato_nada_e_escondido():
    assert BloqueadosNoTexto([], WS).em("u" * 400 + "@example.net") is False
    assert BloqueadosNoTexto([], WS).em("@ " * 5_001) is False


@pytest.mark.parametrize(
    "texto",
    ["u@example-b0.com.br", "u@mail.example-b0.com.br", "U@A.B.EXAMPLE-B0.COM.BR."],
    ids=["o domínio", "subdomínio", "maiúsculas e ponto no fim"],
)
def test_issue_530_email_de_subdominio_do_bloqueado_e_achado(texto):
    outro = _bloqueio(TipoDeBloqueio.DOMINIO, "example-b1.com.br")
    do_dominio = _bloqueio(TipoDeBloqueio.DOMINIO, "example-b0.com.br")

    assert BloqueadosNoTexto([outro], WS).em(texto) is False
    assert BloqueadosNoTexto([do_dominio], WS).em(texto) is True


@pytest.mark.parametrize("posicao", [0, 995, 150_000, PAGINA - 40])
@pytest.mark.parametrize(
    "contato",
    ["x0@example.com", "(11) 98760-0000", "u@example-b0.com.br"],
    ids=["e-mail", "telefone", "domínio"],
)
def test_issue_530_contato_bloqueado_e_achado_em_qualquer_ponto(contato, posicao):
    texto = _repetido("a, ")
    texto = texto[:posicao] + f" {contato} " + texto[posicao:]

    assert BloqueadosNoTexto(_bloqueios(1), WS).em(texto) is True


_SIMPLES = (
    re.compile(r"[^\s@<>,;:\"'()\[\]/?=&]+@[A-Za-z0-9.-]+"),
    re.compile(r"[^\s@<>,;:\"'()\[\]/?=&]+@(?:[^\W_]|[.-])+"),
)


def test_issue_530_emails_acha_o_mesmo_que_a_busca_simples():
    """A busca não pode achar mais nem menos que `findall`."""
    sorteio = random.Random(530)  # noqa: S311 — semente fixa para o teste repetir.
    alfabeto = "aé1@@@..-_ ,()[]/?=&\"'<>;:\n"
    for _ in range(20_000):
        texto = "".join(sorteio.choices(alfabeto, k=sorteio.randint(0, 24)))
        esperado = set()
        if "@" in texto:
            esperado = set(_SIMPLES[0].findall(texto))
            if not texto.isascii():
                esperado |= set(_SIMPLES[1].findall(texto))

        assert emails(texto) == esperado, repr(texto)


#: Uma loja livre e uma cujo domínio está bloqueado.
LIVRE = {"url_limpa": "https://example-livre.com.br"}
PRESA = {"url_limpa": "https://example-b0.com.br"}


def _pagina_oculta(loja: dict, texto: str, bloqueios: list[Bloqueio]) -> bool:
    lojas = BloqueiosDasLojas(WS, tuple(bloqueios))
    return lojas.pagina(loja, texto, PAGINA) == TEXTO_BLOQUEADO


#: A página, o que está escrito nela e os bloqueios. O enchimento não dá lugar para o corte.
_NA_EMENDA = {
    "loja bloqueada, número livre": (PRESA, "a", "(11) 4444 5555", _bloqueios(1)),
    "número bloqueado com muitos separadores": (
        LIVRE,
        "a",
        "11 . . . . 98760 . . . . 0000",
        _bloqueios(1),
    ),
    "e-mail bloqueado com escapes": (
        LIVRE,
        "a",
        "(x0\\@example-mail\\.com\\.br",
        [_bloqueio(TipoDeBloqueio.EMAIL, "x0@example-mail.com.br")],
    ),
    "e-mail bloqueado maior que a repetição entre trechos": (
        LIVRE,
        "a",
        "(" + "u" * 150 + "@example-mail.com.br",
        [_bloqueio(TipoDeBloqueio.EMAIL, "u" * 150 + "@example-mail.com.br")],
    ),
}


@pytest.mark.parametrize("caso", _NA_EMENDA)
def test_issue_530_contato_na_emenda_de_dois_trechos_continua_retido(caso):
    loja, enchimento, contato, bloqueios = _NA_EMENDA[caso]
    outro = [_bloqueio(TipoDeBloqueio.EMAIL, "outro@example-outro.com.br")]
    textos = {
        antes: f"{enchimento * antes}{contato} {enchimento * 300}"
        for antes in range(300, 521)
    }

    # Sem o bloqueio que o pega, o mesmo texto aparece (L-164).
    assert not _pagina_oculta(LIVRE, textos[480], outro)

    soltos = [
        antes
        for antes, texto in textos.items()
        if not _pagina_oculta(loja, texto, bloqueios)
    ]

    assert not soltos, soltos


def test_issue_530_corte_entre_trechos_nao_inventa_contato():
    """Um endereço livre partido ao meio não se leria: o corte não pode parti-lo."""
    # O intervalo passa pelos dois primeiros cortes da página.
    soltos = [
        antes
        for antes in range(200, 701)
        if _pagina_oculta(
            LIVRE,
            "a" * antes + " fale@example.net " + "a" * 300,
            _bloqueios(1),
        )
    ]

    assert not soltos, soltos


def test_issue_530_limite_de_leitura_nao_esconde_a_pagina_comum():
    comum = _repetido("Atendemos de segunda a sexta-feira, para todo o país\u2026 ")
    grande = FORMATOS["leitura acima do limite, sorteada"][0]
    empresa = [_bloqueio(TipoDeBloqueio.COMPANY, "emp-a")]

    assert not _pagina_oculta(LIVRE, comum, _bloqueios(1))
    assert _pagina_oculta(LIVRE, grande, empresa)


#: Conteúdos da rota de texto coletado, de formas variadas.
_PAGINAS = {
    "texto comum": FORMATOS["texto comum"][0],
    "endereços livres": FORMATOS["endereços livres"][0],
    "e-mails demais": FORMATOS["e-mails demais"][0],
    "colchetes": FORMATOS["colchetes"][0],
    "colchetes sorteados": _sorteado(532, "[](a"),
    "colchetes acentuados sorteados": _sorteado(536, ("[á](", "[é](", "[z](", "[w](")),
    "acentos sorteados": _sorteado(533, "áéíóúç"),
    "combinantes sorteados": _sorteado(534, "\u0301\u0316\u0323\u0307"),
    "teclas sorteadas": _sorteado(535, "123456789\ufe0f\u20e3"),
    "telefones": "".join(f"11{30_000_000 + i}," for i in range(30_000))[:PAGINA],
    "leitura acima do limite": FORMATOS["leitura acima do limite"][0],
    "leitura acima do limite, sorteada": FORMATOS["leitura acima do limite, sorteada"][
        0
    ],
}


def _da_regra(texto: str) -> Callable[[], object]:
    return partial(BloqueadosNoTexto(_bloqueios(), WS).em, texto)


def _da_pagina(
    texto: str, bloqueios: list[Bloqueio] | None = None
) -> Callable[[], object]:
    lojas = BloqueiosDasLojas(WS, tuple(bloqueios or _bloqueios()))
    return partial(lojas.pagina, LIVRE, texto, PAGINA)


def _conferencias() -> Iterator[tuple[str, Callable[[], Callable[[], object]]]]:
    """Cada conferência de 300 mil caracteres, na regra e na rota do conteúdo coletado."""
    for nome, (texto, _) in FORMATOS.items():
        yield f"regra: {nome}", partial(_da_regra, texto)
    for nome, texto in _PAGINAS.items():
        yield f"página: {nome}", partial(_da_pagina, texto)
    # Sem bloqueio de contato, a leitura grande demais também não é conferida.
    grande = FORMATOS["leitura acima do limite, sorteada"][0]
    empresa = [_bloqueio(TipoDeBloqueio.COMPANY, "emp-a")]
    yield "página: só com empresa bloqueada", partial(_da_pagina, grande, empresa)


def _segundos(preparar: Callable[[], Callable[[], object]]) -> float:
    """O tempo de CPU; a máquina cheia o infla, então o que passa do prazo é refeito.

    Vale o menor de até três. Cada medida parte de uma regra nova, sem trecho já visto.
    """
    medidas: list[float] = []
    while len(medidas) < 3 and (not medidas or min(medidas) > PRAZO):
        conferir = preparar()
        inicio = time.process_time()
        conferir()
        medidas.append(time.process_time() - inicio)
    return min(medidas)


def _escrever_tempos() -> None:
    """Os segundos de CPU de cada conferência, no processo à parte do teste de prazo."""
    tempos = {nome: _segundos(preparar) for nome, preparar in _conferencias()}
    sys.stdout.write(json.dumps(tempos))


@pytest.mark.serie
def test_issue_530_conferencia_de_300_mil_caracteres_termina_no_prazo():
    # O rastreador de cobertura multiplica o tempo e não roda no produto: mede-se sem ele.
    ambiente = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("COV_CORE_", "COVERAGE_"))
    }
    saida = subprocess.run(  # noqa: S603 — este arquivo, no interpretador do teste.
        [sys.executable, __file__],
        env=ambiente,
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    tempos = json.loads(saida.stdout)

    assert len(tempos) == len(FORMATOS) + len(_PAGINAS) + 1
    assert not {n: round(s, 2) for n, s in tempos.items() if s > PRAZO}


if __name__ == "__main__":
    _escrever_tempos()
