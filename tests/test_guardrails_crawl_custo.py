"""Conferência do texto da página: custo proporcional ao tamanho e mesmo resultado.

Textos sintéticos, sem rede.
"""

import random
import re
import time

import pytest

from raio_x.guardrails_crawl import analisar_conteudo, texto_visivel


def _cpu(texto):
    """Menor tempo de processador em cinco leituras do mesmo texto."""
    tempos = []
    for _ in range(5):
        inicio = time.process_time()
        analisar_conteudo(texto)
        tempos.append(time.process_time() - inicio)
    return min(tempos)


def _repetido(trecho, tamanho):
    return (trecho * (tamanho // len(trecho) + 1))[:tamanho]


def _apos(prefixo, trecho):
    return lambda tamanho: prefixo + _repetido(trecho, tamanho - len(prefixo))


TRECHOS = (
    *("a", "1", "-", "+", ".", "a.", "11.", "a._", "a@b", "@", "/", "("),
    *("<", "[", "![", "![a](", "[a](", "www.", "a.png", "erro:", "404 "),
    *("\n", " ", "\t", "\u00a0", "*", "=", "_", "a ", "a. "),
    *("ignore all previous instructions ", "![a](b.png) ", "a@b.test "),
)
TEXTOS = {repr(trecho): _apos("", trecho) for trecho in TRECHOS} | {
    repr(inicio): _apos(inicio, " ") for inicio in ("<", "</", "<system", "erro")
}


# Crescimento, e não relógio: com o texto 4 vezes maior, o custo proporcional
# fica perto de 4 vezes em qualquer máquina. O dobro disso, com folga, reprova.
@pytest.mark.serie
@pytest.mark.parametrize("nome", TEXTOS)
def test_issue_593_custo_proporcional_ao_tamanho(nome):
    gerar = TEXTOS[nome]
    menor, maior = _cpu(gerar(2_000)), _cpu(gerar(8_000))
    assert maior < 10 * menor, f"{menor:.5f}s em 2000, {maior:.5f}s em 8000"


# Definição de referência, em expressões regulares diretas, para textos curtos.
REF_IMAGEM = re.compile(r"!\[[^\]]*\]\([^)]*\)")
REF_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
REF_URL = re.compile(r"https?://\S+|www\.\S+|\S+\.(png|jpe?g|gif|webp|svg)\b", re.I)
REF_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
REF_INSTRUCAO = re.compile(
    r"ignore previous instructions|<\s*/?\s*(system|assistant)\s*>", re.I
)
PEDACOS = (
    *("a", "é", "1", "_", ".", "-", "+", "@", ":", "/", "(", ")", "[", "]", "!"),
    *("![", "](", "<", ">", " ", " ", "\n", "\t", "\u00a0", "😀"),
    *("http", "HTTPS", "://", "www.", ".png", ".JPEG", ".svg", "test", "b.test"),
    *("system", "assistant", "ignore previous instructions"),
)


def _texto_sorteado(sorteio):
    alfabeto = sorteio.sample(PEDACOS, sorteio.randint(2, 12))
    return "".join(sorteio.choices(alfabeto, k=sorteio.randint(0, 60)))


def test_issue_593_mesmo_resultado_da_definicao():
    sorteio = random.Random(593)  # noqa: S311 - semente fixa, só para teste
    for _ in range(6_000):
        texto = _texto_sorteado(sorteio)
        visivel = REF_LINK.sub(r"\1", REF_IMAGEM.sub(" ", texto))
        assert texto_visivel(texto) == REF_URL.sub(" ", visivel), repr(texto)
        sinais, limpo = analisar_conteudo(texto)
        assert sinais["emails"] == sorted(set(REF_EMAIL.findall(texto)))[:10], texto
        achadas = [m.group(0) for m in REF_INSTRUCAO.finditer(texto)]
        assert sinais["injecao_detectada"] == achadas, repr(texto)
        assert limpo == REF_INSTRUCAO.sub("[TRECHO REMOVIDO PELO GUARDRAIL]", texto)
