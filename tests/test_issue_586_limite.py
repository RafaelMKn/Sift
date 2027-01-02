"""Limite de texto por página extra na coleta (#586). Só dados sintéticos; coletor e IA simulados."""

import logging
import tracemalloc
from collections import Counter

import pytest

from raio_x import coleta, mascara_cpf
from raio_x.pipeline import salvar_coleta
from test_issue_586_paginas_extras import (
    BASE,
    CATEGORIAS,
    GRAVADORES,
    LIMITE,
    analisar,
    coletar_um,
    entradas_da_analise,
    fontes,
    gravar,
    lidos,
    pagina,
    quatro,
    resposta,
    textos,
)

LINHA = "Móveis sob medida para a casa inteira.\n"


def no_limite():
    """Várias linhas que somam exatamente o limite, sem quebra no fim."""
    linhas = LINHA * ((LIMITE - 10) // len(LINHA.encode("utf-8")))
    texto = linhas + "x" * (LIMITE - len(linhas.encode("utf-8")))
    assert len(texto.encode("utf-8")) == LIMITE
    return texto


def test_issue_586_corte_no_fim_da_ultima_linha_que_cabe():
    cortar = mascara_cpf.cortar_pagina
    assert mascara_cpf.LIMITE_BYTES_PAGINA_EXTRA == LIMITE
    assert cortar("ab\ncd\nef", 8) == "ab\ncd\nef"
    assert cortar("ab\ncd\nef", 7) == "ab\ncd"
    assert cortar("ab\ncd\nef", 5) == "ab\ncd"
    assert cortar("ab\ncd\nef", 4) == "ab"
    assert cortar("abcdef\ngh", 5) == ""
    assert cortar("é\néé", 5) == "é"  # o limite é em bytes, não em caracteres
    assert cortar("é\néé", 7) == "é\néé"
    assert cortar("", 10) == ""


@pytest.mark.parametrize("gravador", GRAVADORES)
def test_issue_586_pagina_no_limite_entra_inteira_e_maior_e_cortada(tmp_path, gravador):
    inteira = no_limite()
    registro = coletar_um(
        resposta(pagina("/sobre", inteira), pagina("/servicos", inteira + "y"))
    )
    gravar(gravador, [registro], tmp_path)
    sem_a_ultima_linha = inteira.rpartition("\n")[0]
    assert lidos(tmp_path, registro) == [inteira, sem_a_ultima_linha]


CORTES = {
    "linha_termina_no_limite": (no_limite() + "\nmais uma linha", no_limite()),
    "quebra_de_linha_no_fim": (no_limite() + "\n", no_limite()),
    "conta_em_bytes": (("é" * 100 + "\n") * 200, "\n".join(["é" * 100] * 149)),
    "paragrafo_depois_do_titulo": ("# Sobre\n\n" + "palavra " * 5_250, "# Sobre\n"),
}


@pytest.mark.parametrize(("texto", "guardado"), CORTES.values(), ids=CORTES)
def test_issue_586_corte_guarda_so_linhas_inteiras(tmp_path, texto, guardado):
    registro = coletar_um(resposta(pagina("/sobre", texto)))
    salvar_coleta([registro], tmp_path)
    assert lidos(tmp_path, registro) == [guardado]


SEM_PRIMEIRA_LINHA = {
    "com_outra_linha": "a " * LIMITE + "\nsegunda linha",
    "linha_unica": "b" * (LIMITE + 1),
    "depois_de_linha_vazia": "\n" + "palavra " * 5_000,
}


@pytest.mark.parametrize("texto", SEM_PRIMEIRA_LINHA.values(), ids=SEM_PRIMEIRA_LINHA)
def test_issue_586_primeira_linha_maior_que_o_limite_deixa_a_pagina_fora(texto):
    registro = coletar_um(
        resposta(pagina("/sobre", texto), pagina("/servicos", "Serviços."))
    )
    assert fontes(registro) == [BASE + "/servicos"]


def test_issue_586_o_que_vem_depois_do_corte_nao_chega_a_arquivo_nem_a_analise(
    tmp_path,
):
    antes = "Frase antes do corte.\nEscreva para antes@example.com hoje.\n"
    depois = "Frase depois do corte.\nEscreva para depois@example.com hoje.\n"
    pasta = tmp_path / "saida"
    [entrada] = entradas_da_analise(
        pasta, resposta(pagina("/sobre", antes + LINHA * 800 + depois))
    )
    tudo = textos(pasta) + str(entrada)
    assert "Frase antes do corte." in tudo
    assert "Frase depois do corte." not in tudo
    assert "antes@" not in tudo and "depois@" not in tudo


def test_issue_586_limite_vale_para_o_texto_do_coletor_antes_da_limpeza(tmp_path):
    # Depois da limpeza a última linha caberia; o limite é contado antes dela.
    link = "[site](https://example-a.com.br/" + "a" * 2000 + ")\n"
    corpo = "linha comum do catálogo\n" * 1150
    texto = link + corpo + "última linha, fora do limite"
    assert len(texto.encode("utf-8")) > LIMITE
    assert len(texto.replace(link, "[contato]\n").encode("utf-8")) < LIMITE
    registro = coletar_um(resposta(pagina("/sobre", texto)))
    salvar_coleta([registro], tmp_path)
    [guardado] = lidos(tmp_path, registro)
    assert guardado.startswith("[contato]\nlinha comum do catálogo\n")
    assert guardado.endswith("linha comum do catálogo")


def test_issue_586_o_corte_e_um_so_mesmo_que_a_limpeza_aumente_o_texto(tmp_path):
    texto = "Veja.\n" + "[a](b)\n" * 4_284
    assert len(texto.encode("utf-8")) <= LIMITE
    registro = coletar_um(resposta(pagina("/sobre", texto)))
    salvar_coleta([registro], tmp_path)
    [guardado] = lidos(tmp_path, registro)
    assert guardado.count("[contato]") == 4_284
    assert len(guardado.encode("utf-8")) > LIMITE


def test_issue_586_conferencia_ve_o_texto_ja_cortado():
    aviso = "# Nossa história\n\nO aviso 403 forbidden aparecia no site antigo.\n"
    inteira = coletar_um(resposta(pagina("/sobre", aviso + "palavra " * 400)))
    assert fontes(inteira) == [BASE + "/sobre"]
    # O parágrafo não cabe: sobra um texto curto, que a conferência trata como de erro.
    cortada = coletar_um(resposta(pagina("/sobre", aviso + "palavra " * 5_250)))
    assert "paginas" not in cortada["evidencia"]


def test_issue_586_a_inicial_nao_tem_corte(tmp_path):
    grande = LINHA * 1_000
    assert len(grande.encode("utf-8")) > LIMITE
    valor = resposta(pagina("/sobre", "Sobre."))
    valor["markdown"] = valor["paginas"][0]["markdown"] = grande
    registro = coletar_um(valor)
    salvar_coleta([registro], tmp_path)
    inicial = tmp_path / registro["evidencia"]["arquivo"]
    assert inicial.read_text(encoding="utf-8") == grande


def test_issue_586_conferencia_e_limpeza_recebem_so_o_texto_cortado(
    tmp_path, monkeypatch, caplog
):
    recebidos = {"analisar_conteudo": [], "limpar_contatos": []}

    def espiao(original, tamanhos):
        def espiar(texto):
            tamanhos.append(len(texto.encode("utf-8")))
            return original(texto)

        return espiar

    for nome, tamanhos in recebidos.items():
        monkeypatch.setattr(coleta, nome, espiao(getattr(coleta, nome), tamanhos))
    grande = "Trecho reservado do catálogo.\n" * 3_000
    with caplog.at_level(logging.DEBUG):
        registro = coletar_um(resposta(pagina("/sobre", grande)))
        salvar_coleta([registro], tmp_path)
    assert all(tamanhos and max(tamanhos) <= LIMITE for tamanhos in recebidos.values())
    assert "Trecho reservado" not in caplog.text


def test_issue_586_a_analise_recebe_todas_as_paginas_guardadas(tmp_path):
    pasta = tmp_path / "saida"
    grandes = [pagina(f"/{nome}", no_limite()) for nome in CATEGORIAS]
    [entrada] = entradas_da_analise(pasta, resposta(*grandes))
    assert [p["markdown"] for p in entrada["paginas"][1:]] == [no_limite()] * 4
    assert analisar(pasta) == [entrada]  # a análise repetida recebe o mesmo


def test_issue_586_pico_de_memoria_com_um_site_no_tamanho_maximo(tmp_path):
    # Perto do maior texto que o leitor entrega por página.
    grande = LINHA * (1_900_000 // len(LINHA.encode("utf-8")))
    valor = resposta(*[pagina(f"/{nome}", grande) for nome in CATEGORIAS])
    coletar_um(resposta(*quatro()))  # caches do processo fora da medida
    tracemalloc.start()
    try:
        antes = tracemalloc.get_traced_memory()[0]
        registro = coletar_um(valor)
        salvar_coleta([registro], tmp_path)
        pico = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert len(registro["evidencia"]["paginas"]) == 4
    assert pico - antes < 12 * 1024 * 1024


def test_issue_586_registro_coletado_segura_menos_que_o_texto_das_extras():
    # O lote mantém todos os registros na memória até gravar. Um caractere como o do começo
    # faz o Python gastar 4 bytes por caractere no texto inteiro. Cada extra tem perto de
    # 28 KB, e o registro segura menos que isso somado nas quatro.
    texto = "😀\n" + LINHA * 700
    valor = resposta(*[pagina(f"/{nome}", texto) for nome in CATEGORIAS])
    coletar_um(resposta(*quatro()))  # caches do processo fora da medida
    tracemalloc.start()
    try:
        antes = tracemalloc.get_traced_memory()[0]
        registro = coletar_um(valor)
        guardado = tracemalloc.get_traced_memory()[0] - antes
    finally:
        tracemalloc.stop()
    assert len(registro["evidencia"]["paginas"]) == 4
    assert guardado < 64 * 1024


def test_issue_586_limpeza_de_pagina_no_limite_usa_pouca_memoria():
    texto = no_limite()
    mascara_cpf.limpar_contatos(LINHA)  # caches do processo fora da medida
    tracemalloc.start()
    try:
        antes = tracemalloc.get_traced_memory()[0]
        limpo = mascara_cpf.limpar_contatos(texto)
        pico = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert limpo == texto
    assert pico - antes < 3 * 1024 * 1024


def test_issue_586_uma_leitura_por_caractere_e_nada_guardado_ao_fim(monkeypatch):
    candidatos = map(chr, range(0x4E00, 0xA000))
    caracteres = [c for c in candidatos if not c.isnumeric()][: LIMITE // 3 - 100]
    serie = "".join(caracteres)
    texto = f"CPF 111.111.111-11 do responsável. {serie}"
    assert len(texto.encode("utf-8")) <= LIMITE
    assert len(set(caracteres)) > 4096
    lidas = Counter()
    ler = mascara_cpf._ler_caractere

    def contar(c):
        lidas[c] += 1
        return ler(c)

    monkeypatch.setattr(mascara_cpf, "_ler_caractere", contar)
    mascara_cpf._ler_trecho.cache_clear()
    limpo = mascara_cpf.limpar_contatos(texto)
    assert limpo == f"CPF ***.***.***-** do responsável. {serie}"
    assert {lidas[c] for c in caracteres} == {1}
    assert mascara_cpf._ler_trecho.cache_info().currsize == 0
