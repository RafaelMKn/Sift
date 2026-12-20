"""Negação na decisão por presença do valor (#222)."""

import pytest
from evidencias_sinteticas import (
    ALVO,
    PRAZO,
    WS_A,
    ValidadorFalso,
    claim_telefone,
    evidencia,
    montar,
)

from raio_x.evidencias import EstadoClaim, Metodo, Veredito, VereditoInvalido
from raio_x.evidencias.relevancia import Decisao, relevancia_deterministica


NEGACOES_COM_PONTO = (
    "Não há 1.200 vagas nem atendimento 24h.",
    "Atendimento 24h e 1.200 vagas não estão disponíveis.",
    "Não atendemos, p.ex., 24h.",
    "Atendimento 24h, p.ex., não está disponível.",
    "Não atendemos p.ex. 24h.",
    "Atendimento 24h P. EX. não está disponível.",
    "Não há aprox. 1.200 vagas nem atendimento 24h.",
    "O plantão 24h da Dra. Silva não está disponível.",
)
NEGACOES_COM_UNIDADE = (
    "Não oferecemos retorno em 10 min. nem plantão 24h.",
    "O plantão 24h com retorno em 10 min. não está disponível.",
    "NÃO HÁ RETORNO EM 30 SEG. NEM PLANTÃO 24H.",
    "O plantão 24h com retorno em 30 seg. deixou de existir.",
    "Sem entregas em 5 km. nem atendimento 24h.",
    "A entrega 24h para o raio de 5 km. não existe.",
    "Não há plantão a 12 km. com suporte 24h.",
    "Não oferecemos telas de 20 pol. nem suporte 24h.",
    "O serviço 24h para telas de 20 pol. não está disponível.",
    "Não há retorno em 10min. nem plantão 24h.",
    "O plantão 24h com tempo de espera de 10min. não existe.",
    "Não oferecemos pacotes de 50 unid. nem suporte 24h.",
    "O plano 24h para 50 unid. não está disponível.",
)
ASPAS = (("“", "”"), ('"', '"'))
PRAZOS_CITADOS = tuple(
    f"{abre}10 min{ponto}{fecha}" for abre, fecha in ASPAS for ponto in (".", "")
)
NEGACOES_COM_CITACAO = tuple(
    frase
    for prazo in PRAZOS_CITADOS
    for frase in (
        f"Não existe retorno de {prazo} no atendimento 24h.",
        f"O atendimento 24h com prazo anunciado como {prazo} não está disponível.",
        f"Nunca houve retorno em {prazo} no atendimento 24h.",
        f"O plantão 24h com retorno em {prazo} nunca existiu.",
    )
) + (
    "NUNCA HOUVE RETORNO EM “10 MIN.” NO ATENDIMENTO 24H.",
    "O atendimento 24h com prazo de 10 min.” NÃO está disponível.",
    "A loja não anunciou: “10 min.” NO ATENDIMENTO 24H.",
    "Não há prazo de “30 seg.” para atendimento 24h.",
    "O plantão 24h com prazo de ‘10min.’ não existe.",
    "Não há telas de “20 pol.” no serviço 24h.",
    "Não anunciamos “retorno em 10 min.” no atendimento 24h.",
    "A loja não anunciou: “10 min.” no atendimento 24h.",
    "A loja informou: “Não há retorno em 10 min.” no atendimento 24h.",
    "“Plantão 24h em 10 min.” nunca foi uma opção.",
    "Não usamos “p.ex.” no anúncio de atendimento 24h.",
    "A loja informou: “Não há retorno em 10 min” Atendimento 24h.",
    'A loja informou: "Não há retorno em 10 min" Atendimento 24h.',
)


def _falas(ponto: str) -> tuple[str, ...]:
    """Pares mínimos do laudo: só muda o ponto antes do fechamento da fala."""
    return tuple(
        f"A loja informou{intro} {abre}Não há retorno em {prazo}{ponto}{fecha} {vizinha}"
        for intro in (":", " —")
        for abre, fecha in ASPAS
        for prazo in ("10 min", "dez minutos")
        for vizinha in (
            "Atendimento 24h.",
            f"{abre}Atendimento 24h permanece disponível.{fecha}",
        )
    )


SEM_FRONTEIRA_REAL = _falas("") + (
    "A loja informou — “Não há retorno em 10 min.” “no atendimento 24h”.",
    "Não prometemos — “10 min.” “Atendimento 24h”.",
    "O atendimento 24h com prazo — “10 min.” NÃO existe.",
)
FALAS_COM_PONTO = _falas(".") + (
    "A loja informou – «Não há retorno em 30 seg.» “Atendimento 24h.”",
    "A loja informou — “Atendimento 24h em 10 min.” “Não há entregas.”",
)


def _expressoes_inseridas() -> tuple[str, ...]:
    casos = []
    for intro in (" —", ":"):
        for abre, fecha in ASPAS:
            for prazo in (
                "retorno em 10 min.",
                "retorno em 10 min",
                "RETORNO EM 10 MIN.",
            ):
                meio = f"{intro} {abre}{prazo}{fecha}"
                for negacao, complemento in (("NÃO", "PARA"), ("não", "para")):
                    casos.append(
                        f"O atendimento 24h com o prazo anunciado{meio} {negacao} está disponível."
                    )
                    casos.append(
                        f"O catálogo NÃO inclui{meio} {complemento} o atendimento 24h."
                    )
    return tuple(casos)


EXPRESSOES_INSERIDAS = _expressoes_inseridas() + (
    "A loja informou — “Não há retorno em 10 min.” NO atendimento 24h.",
    'A loja informou: "Não há retorno em 10 min." PARA o atendimento 24h.',
    "“Plantão 24h em 10 min.” NUNCA foi uma opção.",
    "“Plantão 24h em 10 min.” NÃO ESTÁ disponível.",
    "A loja informou: “Não há retorno em 10 min.” atendimento 24h.",
    "O catálogo nunca inclui — “Retorno em 30 seg.” NO atendimento 24h.",
    "O atendimento 24h com prazo: “Espera de 30 seg.” NUNCA existiu.",
    "A oferta 24h com garantia — “Retorno em 10min.” DEIXOU DE existir.",
    "Não há, p.ex., a opção — “Retorno em 10 min.” NO plano 24h.",
    "O catálogo NÃO inclui — “Retorno em dez minutos.” PARA o atendimento 24h.",
    "A proposta 24h com cláusula — “Não há retorno em 10 min.” NÃO foi aprovada.",
    "O catálogo NÃO inclui — “Atendimento 24h em 10 min.” PARA o plano 24h.",
)
FALAS_AUTONOMAS = (
    "A loja informou — “NÃO HÁ RETORNO EM 10 MIN.” ATENDIMENTO 24H.",
    "A loja informou — “Não há retorno em 10 min.” A unidade atende 24h.",
    "A loja informou — “Não há retorno em 10 min.” É possível ligar 24h.",
    'A loja informou: "Nunca respondemos em 30 seg." Atendimento 24h.',
    "Não enviamos produtos. A loja informou — “Não há retorno em 10 min.” Atendimento 24h.",
    "A loja informou — “Não há retorno em 10 min.” “Atendimento 24h.”",
    "A loja informou — “Atendimento 24h em 30 seg.” Não há entregas.",
)


def _falas_com_introducao(ponto: str) -> tuple[str, ...]:
    """O valor ou a negação aparece antes da fala, fora das aspas."""
    return tuple(
        trecho
        for abre, fecha in ASPAS
        for trecho in (
            f"A loja não confirmou: {abre}O horário das entregas mudou{ponto}{fecha} "
            "Atendimento 24h por telefone.",
            f"No atendimento 24h, a loja informou: {abre}Respondemos pelo telefone{ponto}{fecha} "
            "Não fazemos entregas.",
        )
    )


def _descricoes_no_sujeito() -> tuple[str, ...]:
    """Pares do laudo e variações em que a citação integra a oração."""
    return tuple(
        f"{inicio} {abre}{descricao}{ponto}{fecha} {fim}."
        for abre, fecha in ASPAS
        for ponto in (".", "")
        for descricao in ("retorno imediato", "retorno em 10 min")
        for inicio, predicado in (
            ("O plantão 24h anunciado como", "nunca existiu"),
            ("O plantão 24h anunciado como", "deixou de funcionar"),
            ("O plantão 24h anunciado —", "não atende mais"),
            ("O plantão 24h com o lema:", "deixou de operar"),
            ("O serviço nunca divulgado como", "funciona 24h"),
            ("A oferta deixou de incluir a opção —", "de plantão 24h"),
        )
        for fim in (predicado, predicado.upper())
    )


DESCRICOES = _descricoes_no_sujeito() + (
    "O plano descrito como “Plantão 24h.” DEIXOU DE OPERAR.",
    "A opção — “Atendimento 24h.” NUNCA FUNCIONOU.",
    "“Atendimento 24h.” NUNCA FUNCIONOU.",
    "“Atendimento 24h em 10 min.” DEIXOU DE EXISTIR.",
    "A oferta não inclui “retorno imediato.” NO PLANTÃO 24h.",
    "A loja informou: “Não fazemos entregas.” NO PLANTÃO 24h.",
    "O plantão 24h anunciado como “Retorno imediato.” Não atende.",
    "O pacote 24h de nome “Resposta rápida.” SÓ FUNCIONA SEM ENTREGAS.",
)
FALAS_INDEPENDENTES = tuple(
    frase
    for abre, fecha in ASPAS
    for intro in (":", " —")
    for frase in (
        f"No plantão 24h, a loja declarou{intro} {abre}O prazo mudou.{fecha} "
        "NUNCA EXISTIU entrega expressa.",
        f"A loja informou{intro} {abre}O plantão funciona 24h.{fecha} "
        "DEIXOU DE FUNCIONAR a entrega expressa.",
        f"A loja esclareceu{intro} {abre}Nunca atendemos em 10 min.{fecha} "
        "ATENDIMENTO 24H.",
    )
)


def _oracoes_relativas() -> tuple[str, ...]:
    """A mesma descrição pode vir após um verbo que qualifica o sujeito."""
    return tuple(
        f"{inicio}{sinal} {abre}retorno imediato{ponto}{fecha} {fim}."
        for abre, fecha in ASPAS
        for sinal in (" —", ":")
        for ponto in (".", "")
        for inicio, predicado in (
            ("O plantão 24h que a loja anunciou", "nunca existiu"),
            ("O plantão 24h que a loja anunciou", "deixou de funcionar"),
            ("O plantão 24h sobre o qual a loja informou", "não funciona"),
            ("O serviço que a loja nunca confirmou", "funciona 24h"),
        )
        for fim in (predicado, predicado.upper())
    )


RELATIVAS = _oracoes_relativas() + (
    "O plantão 24h que a loja anunciou — “Retorno imediato!” NUNCA EXISTIU.",
    'O plantão 24h que a loja anunciou: "Retorno imediato?" DEIXOU DE FUNCIONAR.',
    "O plantão 24h que a loja anunciou — “Retorno imediato?!” NÃO EXISTE.",
    "O plantão 24h QUE, após consulta, a loja esclareceu: “Entrega rápida.” NÃO EXISTE.",
    "O plantão 24h cujo prazo a equipe declarou — “Retorno imediato.” DEIXOU DE OPERAR.",
    "O setor onde a equipe nunca anunciou: “Entrega rápida.” FUNCIONA 24h.",
    "O plano que a loja anunciou — “Suporte 24h.” NUNCA EXISTIU.",
    "O plantão 24h, segundo a loja anunciou: “Retorno imediato.” NUNCA EXISTIU.",
    "O plantão 24h de que a loja falou e que a equipe confirmou: “Hoje.” NÃO EXISTE.",
    "O plano para o qual a loja declarou — “24h.” NUNCA FUNCIONOU.",
    "O plano que a loja anunciou — “Suporte 24h em 10 min.” DEIXOU DE EXISTIR.",
    "A opção que a loja explicou: “Sem espera.” FUNCIONA 24h.",
    "O plantão 24h, conforme a loja avisou — “Retorno imediato.” NÃO FUNCIONA.",
)


def _falas_principais(ponto: str) -> tuple[str, ...]:
    return tuple(
        f"{inicio}{sinal} {abre}{fala}{ponto}{fecha} {fim}."
        for abre, fecha in ASPAS
        for sinal in (" —", ":")
        for inicio, fala, fim in (
            (
                "No plantão 24h, a loja anunciou",
                "O prazo mudou",
                "NUNCA EXISTIU entrega",
            ),
            ("A loja nunca confirmou", "retorno imediato", "FUNCIONA 24h"),
            ("A loja esclareceu", "Temos suporte 24h", "DEIXOU DE FUNCIONAR a entrega"),
        )
    )


def _exclamacoes(sinal: str) -> tuple[str, ...]:
    """Mesmas falas, nas duas ordens, com ou sem o sinal antes das aspas."""
    return tuple(
        caixa(f"{intro}{abre}{fala}{sinal}{fecha} {vizinha}.")
        for intro in ("", "A loja informou: ", "A equipe esclareceu — ")
        for abre, fecha in ASPAS
        for fala, vizinha in (
            ("Atendemos 24h", "Não fazemos entregas"),
            ("Não fazemos entregas", "Atendemos 24h"),
        )
        for caixa in (str, str.upper, str.lower)
    )


EXCLAMACOES = _exclamacoes("!") + (
    "“Abrimos 24h!” Nunca entregamos aos domingos.",
    "“Prestamos suporte 24h!” NAO ACEITAMOS ENCOMENDAS.",
    "“Atendemos 24h!” A loja não entrega.",
    "“Atendemos 24h!” Nós não fazemos entregas.",
    "“Atendemos 24h!” Não há entregas.",
    "“Respondemos 24h!!” Não fazemos visitas.",
)
CITACOES_NA_ORACAO = tuple(
    trecho
    for abre, fecha in ASPAS
    for trecho in (
        f"{abre}Plantão 24h!{fecha} NUNCA EXISTIU.",
        f"{abre}Suporte 24h!{fecha} NÃO OFERECEMOS.",
        f"{abre}Atendemos 24h!{fecha} NÃO É VERDADE.",
        f"{abre}Atendemos 24h!{fecha} Não",
        f"{abre}Atendemos 24h!{fecha} NUNCA EXISTIU.",
        f"{abre}Atendemos 24h!{fecha} NÃO ESTÁ NO CONTRATO.",
        f"{abre}Atendemos 24h!{fecha} deixou de ser nosso lema.",
        f"O plano que a loja anunciou — {abre}Atendemos 24h!{fecha} NUNCA EXISTIU.",
        f"O lema que a equipe adotou: {abre}Atendemos 24h!{fecha} NÃO USAMOS mais.",
        f"O lema {abre}Atendemos 24h!{fecha} não usamos mais.",
        f"{abre}Atendemos 24h?{fecha} Não fazemos entregas.",
        f"{abre}Atendemos 24h?!{fecha} Não fazemos entregas.",
    )
)


def _predicados_com_duracao(sinal: str) -> tuple[str, ...]:
    return tuple(
        f"{abre}Atendemos 24h{sinal}{fecha} {ha} dois meses {predicado}."
        for abre, fecha in ASPAS
        for ha in ("há", "Há")
        for predicado in ("deixou de ser verdade", "não descreve mais o serviço")
    )


INCISOS = (
    "que aos domingos",
    "que, aos domingos,",
    "que,aos domingos,",
    "que , aos domingos ,",
    "QUE,\u00a0aos domingos,",
    "que (aos domingos)",
    "que(aos domingos)",
    "que—por enquanto—",
    "que – por enquanto –",
    "que[por enquanto]",
)
VIZINHAS_COM_INCISO = tuple(
    trecho
    for abre, fecha in ASPAS
    for ha in ("Há", "há")
    for inciso in INCISOS
    for trecho in (
        f"{abre}Atendemos 24h!{fecha} {ha} duas lojas {inciso} não fazem entregas.",
        f"{abre}{ha} duas lojas {inciso} não fazem entregas!{fecha} Atendemos 24h.",
    )
) + (
    "“Atendemos 24h!” Há duas lojas sem, por enquanto, serviço de entrega.",
    "“Atendemos 24h!” HÁ 3 FILIAIS SEM—POR ORA—ENTREGA.",
)
DURACOES_COM_INCISO = tuple(
    f"{abre}Atendemos 24h!{fecha} {ha} anos {inciso} não vale."
    for abre, fecha in ASPAS
    for ha in ("Há", "há")
    for inciso in INCISOS
)
FRONTEIRAS_AMBIGUAS = (
    "“Atendemos 24h!” há duas lojas querendo, hoje, não abrir.",
    "“Atendemos 24h!” há dois encontros semanais, mas não aos domingos.",
    "“Atendemos 24h!” há duas lojas que2, aos domingos, não entregam.",
    "“Atendemos 24h!” há duas lojas que_não entregam, nunca.",
    "“Atendemos 24h!” há duas lojas que-não entregam, nunca.",
    "“Atendemos 24h!” há duas lojas sem,",
    "“Atendemos 24h!” há 2 meses sem, por ora, confirmação.",
    "“Atendemos 24h!” há 30 min que, na prática, não vale.",
    "“Atendemos 24h!” há 2 h que não vale.",
    "“Atendemos 24h!” há 15 seg que, na prática, não vale.",
)


DURACOES = _predicados_com_duracao("!") + (
    "“Abrimos 24h!” há uma semana não vale mais.",
    "“Atendemos 24h!” HÁ 15 DIAS DEIXOU DE SER NOSSO LEMA.",
    "“Atendemos 24h!” há quase um ano, não corresponde à realidade.",
    "“Atendemos 24h!” há muito não se aplica.",
    "“Atendemos 24h!” há 30 min. não é verdade.",
    "“Atendemos 24h!” há 2h não é verdade.",
    "“Atendemos 24h!” há um bom tempo que não é verdade.",
    "“Atendemos 24h!” há dois meses que deixou de ser verdade.",
    "“Atendemos 24h!” há anos que não vale.",
    "“Atendemos 24h!” há pouco que não é verdade.",
    "“Atendemos 24h!” há 5min que não descreve o serviço.",
    "“Atendemos 24h!” há uma eternidade que não é verdade.",
    "“Atendemos 24h!” há um intervalo indefinido não reflete o que fazemos.",
    "“Atendemos 24h!” Há dois meses não vale. Há lojas que fazem entregas.",
    "“Atendemos 24h!” há dois meses não é o lema que usamos.",
    "“Atendemos 24h!” há 30 dias que não é o lema da loja.",
    "“Atendemos 24h!” há 6 semanas, não é mais o que prometemos.",
    "“Atendemos 24h!” há dias que não vale, mas há lojas que atendem.",
    "“Atendemos 24h!” há pouco mais de um mês que não é verdade.",
    "“Atendemos 24h!” há uma década que não se aplica.",
    "“Atendemos 24h!” há um período que não pode mais ser usado.",
    "“Atendemos 24h!” há 2 que não é verdade.",
    "“Atendemos 24h!” há um bom bocado não se aplica",
    "“Atendemos 24h!” há não",
    "“Atendemos 24h!” há um intervalo não se aplica.",
    "“Atendemos 24h!” há muito que não é verdade.",
    "“Atendemos 24h!” há alguns meses não faz sentido, mesmo que seja feriado.",
    "“Atendemos 24h!” há pouco deixou de valer para as lojas que abriram.",
    "“Atendemos 24h!” há um mes que nao vale.",
    "“Atendemos 24h!” há 2h e meia que não consta do catálogo.",
    "“Atendemos 24h!” não há muito tempo deixou de ser verdade.",
    "“Atendemos 24h!” há dois ciclos não reflete o que fazemos.",
    "“Atendemos 24h!” há um tempo não. Há filiais que fazem entregas.",
    "“Atendemos 24h!” há não sei quanto tempo não vale.",
    "“Atendemos 24h!” Há 2 semanas que não.",
    "A loja informou: “Atendemos 24h!” Há dois meses não descreve o serviço.",
)
SEM_EXCLAMACAO = tuple(
    trecho for sinal in ("", "?", "?!") for trecho in _predicados_com_duracao(sinal)
)
VIZINHAS_INDEPENDENTES = tuple(
    trecho
    for abre, fecha in ASPAS
    for negada in ("Há duas lojas que não fazem entregas", "Não fazemos entregas")
    for trecho in (
        f"{abre}Atendemos 24h!{fecha} {negada}.",
        f"{abre}{negada}!{fecha} Atendemos 24h.",
        f"{negada}. {abre}Atendemos 24h!{fecha}",
    )
) + (
    "“Atendemos 24h!” há unidades que não entregam.",
    "“Atendemos 24h!” HÁ 3 EQUIPES QUE NUNCA FECHAM.",
    "“Atendemos 24h!” Há uma filial que deixou de entregar.",
    "“Atendemos 24h!” Não há entregas aos domingos.",
    "“Atendemos 24h!” Há duas unidades sem entrega.",
    "“Atendemos 24h!” Há lojas que não entregam aos domingos.",
)


NEGACOES = (
    "Não atendemos 24h.",
    *NEGACOES_COM_PONTO,
    *NEGACOES_COM_UNIDADE,
    *NEGACOES_COM_CITACAO,
    *SEM_FRONTEIRA_REAL,
    *EXPRESSOES_INSERIDAS,
    *DESCRICOES,
    *RELATIVAS,
    *CITACOES_NA_ORACAO,
    *DURACOES,
    *DURACOES_COM_INCISO,
    *FRONTEIRAS_AMBIGUAS,
    *SEM_EXCLAMACAO,
    *_exclamacoes(""),
    *_falas_principais(""),
    *_falas_com_introducao(""),
)
FRASE_VIZINHA = "Não houve 1.200 inscrições. Atendimento 24h."
FRASES_SEPARADAS = (
    *FALAS_COM_PONTO,
    *FALAS_AUTONOMAS,
    *FALAS_INDEPENDENTES,
    *EXCLAMACOES,
    *VIZINHAS_INDEPENDENTES,
    *VIZINHAS_COM_INCISO,
    *_falas_principais("."),
    "A loja informou: “Não fazemos entregas!” Atendimento 24h.",
    'A loja perguntou: "Não há entrega?" Atendimento 24h.',
    "A equipe do parque informou: “Atendemos 24h.” Não fazemos entregas.",
    "Que dia é hoje? A loja anunciou: “Atendemos 24h.” Não entregamos.",
    "A loja informou ontem: “Não fazemos entregas.” Atendimento 24h.",
    "“Atendimento 24h.” “Não fazemos entregas.”",
    "Aviso — “Não há retorno em 10 min.” Atendimento 24h.",
    *_falas_com_introducao("."),
    FRASE_VIZINHA,
    "A loja informou: “Não fazemos entregas.” Atendimento 24h por telefone.",
    'A loja informou: "Não fazemos entregas." Atendimento 24h por telefone.',
    "A loja informou: Não fazemos entregas. Atendimento 24h por telefone.",
    "A loja informou: “Atendimento 24h.” Não fazemos entregas.",
    'A loja informou: "Atendimento 24h." Não fazemos entregas.',
    "A loja informou: “Não há retorno em 10 min.” Atendimento 24h.",
    'A loja informou: "Não há retorno em 10 min." Atendimento 24h.',
    "“Não há retorno em 10 min.” Atendimento 24h.",
    "A loja informou: “Atendimento 24h em 10 min.” Não entregamos.",
    "A loja informou: “Não há retorno em 10 min.” 24h de suporte.",
    "A loja Maß informou: “Não há retorno em 10 min.” Atendimento 24h.",
    "Não aceitamos devoluções após 10 dias. Atendimento 24h.",
)


def _decidir(
    trecho: str | None, valor: str = "24h", observacao: str | None = None
) -> Decisao:
    return relevancia_deterministica(
        alvo=ALVO,
        campo="horario",
        valor=valor,
        trecho=trecho,
        campo_da_observacao="horario",
        valor_da_observacao=observacao,
        alvo_da_observacao=ALVO,
    )


@pytest.mark.parametrize(
    "trecho",
    [
        "Não atendemos 24h.",
        "NAO ATENDEMOS 24H!",
        "O plantão 24h NÃO está disponível.",
        "24h? Nunca abrimos 24h.",
        "Atendimento 24h, nunca!",
        "Sem plantão 24h.",
        "Nenhum canal atende 24h.",
        "24h: nenhum horário disponível.",
        "A loja DEIXOU   DE funcionar 24h.",
        "O serviço 24h deixou de existir.",
        "Todos os planos, exceto 24h.",
        "Plantão 24h, exceto aos domingos.",
        "Antes atendíamos 24h. Hoje não atendemos 24h.",
        "Não atendemos 24h. Outra unidade atende 24h.",
    ],
)
def test_issue_222_negacao_na_frase_do_valor_e_inconclusiva(trecho: str) -> None:
    assert _decidir(trecho) == Decisao(Veredito.INCONCLUSIVO, Metodo.NENHUM, None)


@pytest.mark.parametrize("trecho", NEGACOES_COM_PONTO)
def test_issue_222_ponto_interno_preserva_negacao(trecho: str) -> None:
    assert _decidir(trecho) == Decisao(Veredito.INCONCLUSIVO, Metodo.NENHUM, None)


@pytest.mark.parametrize("trecho", NEGACOES_COM_UNIDADE)
def test_issue_222_unidade_antes_da_continuacao_preserva_negacao(trecho: str) -> None:
    assert _decidir(trecho) == Decisao(Veredito.INCONCLUSIVO, Metodo.NENHUM, None)


@pytest.mark.parametrize("trecho", NEGACOES_COM_CITACAO)
def test_issue_222_citacao_na_mesma_frase_preserva_negacao(trecho: str) -> None:
    assert _decidir(trecho) == Decisao(Veredito.INCONCLUSIVO, Metodo.NENHUM, None)


@pytest.mark.parametrize("trecho", EXPRESSOES_INSERIDAS)
def test_issue_222_expressao_inserida_nao_separa_negacao(trecho: str) -> None:
    assert _decidir(trecho) == Decisao(Veredito.INCONCLUSIVO, Metodo.NENHUM, None)


@pytest.mark.parametrize(
    ("com_ponto", "sem_ponto"),
    tuple(zip(_falas_com_introducao("."), _falas_com_introducao(""), strict=True)),
)
def test_issue_222_ponto_final_independe_da_introducao(
    com_ponto: str, sem_ponto: str
) -> None:
    assert _decidir(sem_ponto) == Decisao(Veredito.INCONCLUSIVO, Metodo.NENHUM, None)
    assert _decidir(com_ponto) == Decisao(
        Veredito.SUSTENTA, Metodo.VALOR_NO_TRECHO, "24h"
    )


@pytest.mark.parametrize("trecho", VIZINHAS_COM_INCISO)
def test_issue_222_inciso_preserva_oracao_existencial(trecho: str) -> None:
    assert _decidir(trecho) == Decisao(Veredito.SUSTENTA, Metodo.VALOR_NO_TRECHO, "24h")


@pytest.mark.parametrize("trecho", DURACOES_COM_INCISO + FRONTEIRAS_AMBIGUAS)
def test_issue_222_inciso_nao_basta_para_separar_oracoes(trecho: str) -> None:
    assert _decidir(trecho) == Decisao(Veredito.INCONCLUSIVO, Metodo.NENHUM, None)


@pytest.mark.parametrize("trecho", DURACOES + SEM_EXCLAMACAO)
def test_issue_222_duracao_nao_separa_predicado_negado(trecho: str) -> None:
    assert _decidir(trecho) == Decisao(Veredito.INCONCLUSIVO, Metodo.NENHUM, None)


@pytest.mark.parametrize("trecho", VIZINHAS_INDEPENDENTES)
def test_issue_222_existencial_ou_fala_independente_sustenta(trecho: str) -> None:
    assert _decidir(trecho) == Decisao(Veredito.SUSTENTA, Metodo.VALOR_NO_TRECHO, "24h")


@pytest.mark.parametrize("trecho", EXCLAMACOES)
def test_issue_222_exclamacao_autonoma_separa_a_vizinha(trecho: str) -> None:
    assert _decidir(trecho) == Decisao(Veredito.SUSTENTA, Metodo.VALOR_NO_TRECHO, "24h")


@pytest.mark.parametrize("trecho", CITACOES_NA_ORACAO + _exclamacoes(""))
def test_issue_222_citacao_sem_fronteira_confirmada(trecho: str) -> None:
    assert _decidir(trecho) == Decisao(Veredito.INCONCLUSIVO, Metodo.NENHUM, None)


@pytest.mark.parametrize("trecho", RELATIVAS)
def test_issue_222_verbo_em_oracao_relativa_preserva_negacao(trecho: str) -> None:
    assert _decidir(trecho) == Decisao(Veredito.INCONCLUSIVO, Metodo.NENHUM, None)


@pytest.mark.parametrize(
    ("com_ponto", "sem_ponto"),
    tuple(zip(_falas_principais("."), _falas_principais(""), strict=True)),
)
def test_issue_222_verbo_na_oracao_principal_separa_fala_com_ponto(
    com_ponto: str, sem_ponto: str
) -> None:
    assert _decidir(sem_ponto) == Decisao(Veredito.INCONCLUSIVO, Metodo.NENHUM, None)
    assert _decidir(com_ponto) == Decisao(
        Veredito.SUSTENTA, Metodo.VALOR_NO_TRECHO, "24h"
    )


@pytest.mark.parametrize("trecho", DESCRICOES)
def test_issue_222_descricao_nao_separa_sujeito_e_predicado(trecho: str) -> None:
    assert _decidir(trecho) == Decisao(Veredito.INCONCLUSIVO, Metodo.NENHUM, None)


@pytest.mark.parametrize("trecho", FALAS_AUTONOMAS + FALAS_INDEPENDENTES)
def test_issue_222_fala_autonoma_preserva_apoio(trecho: str) -> None:
    assert _decidir(trecho) == Decisao(Veredito.SUSTENTA, Metodo.VALOR_NO_TRECHO, "24h")


@pytest.mark.parametrize("trecho", FALAS_COM_PONTO)
def test_issue_222_fala_completa_separa_a_afirmacao(trecho: str) -> None:
    assert _decidir(trecho) == Decisao(Veredito.SUSTENTA, Metodo.VALOR_NO_TRECHO, "24h")


@pytest.mark.parametrize("trecho", SEM_FRONTEIRA_REAL)
def test_issue_222_sem_fronteira_real_preserva_negacao(trecho: str) -> None:
    assert _decidir(trecho) == Decisao(Veredito.INCONCLUSIVO, Metodo.NENHUM, None)


@pytest.mark.parametrize(("abre", "fecha"), ASPAS)
def test_issue_222_fala_terminada_em_unidade(abre: str, fecha: str) -> None:
    inicio = f"A loja informou: {abre}Não há retorno em 10 min"
    fim = f"{fecha} Atendimento 24h."
    assert _decidir(inicio + fim) == Decisao(Veredito.INCONCLUSIVO, Metodo.NENHUM, None)
    assert _decidir(inicio + "." + fim) == Decisao(
        Veredito.SUSTENTA, Metodo.VALOR_NO_TRECHO, "24h"
    )


@pytest.mark.parametrize(("abre", "fecha"), [("“", "”"), ('"', '"'), ("", "")])
def test_issue_222_so_o_ponto_separa_a_citacao(abre: str, fecha: str) -> None:
    inicio = f"A loja informou: {abre}Não fazemos entregas"
    fim = f"{fecha} Atendimento 24h por telefone."
    assert _decidir(inicio + fim) == Decisao(Veredito.INCONCLUSIVO, Metodo.NENHUM, None)
    assert _decidir(inicio + "." + fim) == Decisao(
        Veredito.SUSTENTA, Metodo.VALOR_NO_TRECHO, "24h"
    )


def test_issue_222_negacao_com_numero_por_extenso() -> None:
    assert _decidir("Não há mil vagas nem atendimento 24h.") == Decisao(
        Veredito.INCONCLUSIVO, Metodo.NENHUM, None
    )


@pytest.mark.parametrize(
    ("trecho", "valor"),
    [
        ("Atendemos 24H.", "24h"),
        ("A loja anuncia “retorno em 10 min.” no atendimento 24h.", "24h"),
        ("A loja anuncia: “Retorno em 10 min.” Atendimento 24h.", "24h"),
        ("Atendemos 24h com retorno em “10 min.” no plantão.", "24h"),
        ("Atendemos 24h com suporte 24h", "24h"),
        ("Plantão 24h semanal, de segunda a domingo.", "24h"),
        ("Atendimento 24h. Não entregamos.", "24h"),
        ("SEM entregas! Atendimento 24h.", "24h"),
        ("Não encontrou a loja? Nosso suporte funciona 24h.", "24h"),
        ("Nunca oferecemos 24horas. Plantão 24h.", "24h"),
        ("O prazo é 1.200 dias.", "1.200"),
        (FRASE_VIZINHA, "24h"),
        ("Atendimento 24h. Não houve 1.200 inscrições.", "24h"),
        ("Não houve 1.200. Plantão 24h.", "24h"),
        ("Há 1.200 vagas e atendimento 24h.", "24h"),
        ("Atendemos, p.ex., 24h.", "24h"),
        ("Plantão 24h com retorno em 10 min.", "24h"),
        ("A loja informou: “Atendimento 24h.”", "24h"),
    ],
)
def test_afirmacao_ou_negacao_em_outra_frase_sustenta(trecho: str, valor: str) -> None:
    assert _decidir(trecho, valor) == Decisao(
        Veredito.SUSTENTA, Metodo.VALOR_NO_TRECHO, valor
    )


@pytest.mark.parametrize("trecho", [None, "", "Plantão 24", "Plantão 24horas"])
def test_sem_valor_inteiro_nao_decide(trecho: str | None) -> None:
    assert _decidir(trecho) == Decisao(Veredito.INCONCLUSIVO, Metodo.NENHUM, None)


def test_abaixo_do_minimo_nao_decide() -> None:
    assert _decidir("Abre às 9h", "9h") == Decisao(
        Veredito.INCONCLUSIVO, Metodo.NENHUM, None
    )


@pytest.mark.parametrize("trecho", NEGACOES)
@pytest.mark.parametrize(
    ("observacao", "veredito"),
    [("24H", Veredito.SUSTENTA), ("12h", Veredito.NAO_SUSTENTA)],
)
def test_campo_tem_precedencia_sobre_negacao(
    trecho: str, observacao: str, veredito: Veredito
) -> None:
    assert _decidir(trecho, observacao=observacao) == Decisao(
        veredito, Metodo.CAMPO, observacao
    )


@pytest.mark.parametrize("trecho", NEGACOES)
@pytest.mark.parametrize(
    ("resposta", "esperado", "estado"),
    [
        (None, Veredito.INCONCLUSIVO, EstadoClaim.DESCONHECIDO),
        (Veredito.NAO_SUSTENTA, Veredito.NAO_SUSTENTA, EstadoClaim.DESCONHECIDO),
        (Veredito.SUSTENTA, Veredito.SUSTENTA, EstadoClaim.OBSERVADO),
    ],
)
def test_negacao_so_chega_ao_validador_injetado(
    trecho: str, resposta: Veredito | None, esperado: Veredito, estado: EstadoClaim
) -> None:
    falso = ValidadorFalso(resposta) if resposta is not None else None
    c = montar(validador=falso)
    c.observacoes.adicionar_snapshot(WS_A, "plantao", trecho.encode())
    claim = claim_telefone(c, campo="horario", valor="24h")
    ev = evidencia(c, snapshot_id="plantao", trecho=trecho)
    ref = c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id).entidade
    assert ref.relevancia is esperado
    assert ref.valor_evidenciado == ("24h" if esperado is Veredito.SUSTENTA else None)
    assert c.servico.situacao(WS_A, claim.claim_id, prazo=PRAZO).estado is estado
    assert c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id).entidade == ref
    assert len(c.armazenamento.listar_refs(WS_A, claim.claim_id)) == 1
    if falso is None:
        assert ref.metodo is Metodo.NENHUM
    else:
        assert ref.metodo is Metodo.VALIDADOR_SEMANTICO
        assert falso.chamadas == [
            {"alvo": ALVO, "campo": "horario", "valor": "24h", "trecho": trecho}
        ]


@pytest.mark.parametrize("trecho", FRASES_SEPARADAS)
@pytest.mark.parametrize("injetado", [True, False])
def test_frase_vizinha_sustenta_sem_consultar_validador(
    trecho: str, injetado: bool
) -> None:
    falso = ValidadorFalso(Veredito.NAO_SUSTENTA) if injetado else None
    c = montar(validador=falso)
    c.observacoes.adicionar_snapshot(WS_A, "plantao", trecho.encode())
    claim = claim_telefone(c, campo="horario", valor="24h")
    ev = evidencia(c, snapshot_id="plantao", trecho=trecho)
    ref = c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id).entidade
    assert c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id).entidade == ref
    assert len(c.armazenamento.listar_refs(WS_A, claim.claim_id)) == 1
    assert ref.relevancia is Veredito.SUSTENTA
    assert ref.metodo is Metodo.VALOR_NO_TRECHO
    if falso is not None:
        assert falso.chamadas == []
    assert (
        c.servico.situacao(WS_A, claim.claim_id, prazo=PRAZO).estado
        is EstadoClaim.OBSERVADO
    )


@pytest.mark.parametrize("trecho", NEGACOES)
def test_resposta_invalida_nao_grava_vinculo(trecho: str) -> None:
    falso = ValidadorFalso("sustenta")
    c = montar(validador=falso)
    c.observacoes.adicionar_snapshot(WS_A, "plantao", trecho.encode())
    claim = claim_telefone(c, campo="horario", valor="24h")
    ev = evidencia(c, snapshot_id="plantao", trecho=trecho)
    with pytest.raises(VereditoInvalido):
        c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id)
    assert len(falso.chamadas) == 1
    assert c.armazenamento.listar_refs(WS_A, claim.claim_id) == []
