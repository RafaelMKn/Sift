"""#495: escritas usuais de endereço e o "R" isolado no nome da empresa. Dados sintéticos."""

import pytest
from raio_x.exportar.endereco import parece_endereco


@pytest.mark.parametrize(
    "texto",
    [
        # sinal de grau e sem número
        "Via Ficticia n\u00b0 45",
        "Via Ficticia s/n",
        "Vila Ficticia s/n\u00ba",
        "Acesso Ficticio S/N",
        "Marginal Ficticia s.n.",
        "Vila Ficticia sem n\u00famero",
        "Quadra B",
        "Conjunto C",
        "https://example.com/?q=Quadra+B",
        # letra ou unidade colada ao número
        "Quadra 7D",
        "Vila Ficticia 82D",
        "QD7",
        "Qd7 Lt2",
        "Marginal Ficticia km31",
        # "R" sem ponto com outro separador
        "R, Ficticia 82",
        "R: Ficticia 82",
        "R/ Ficticia 82",
        "R (Ficticia) 82",
        "https://example.com/r/ficticia/82",
        "https://example.com/?r=ficticia",
        # "al", "tv", "pc" sem ponto e sem número, com s/n
        "Al Ficticia s/n",
        # rodovia
        "BR/230",
        "BR.230",
        "BR:230",
        "BR n\u00ba 230",
        "SP-310",
        "MG 040",
        "PR-437",
        # abreviações
        "Avn Ficticia",
        "Aven. Ficticia",
        "Avd. Ficticia",
        "Est. Ficticia",
        "Tvs. Ficticia",
        "V. Ficticia 82",
        "Cjto 7",
        "Q. 7 L. 2",
        # tipos fora da lista
        "Parque Ficticio 82",
        "Jardim Ficticio, 82",
        "Loteamento Ficticio 82",
        "Lote 2",
        "Bloco 2",
        "Setor Ficticio 82",
        "Ch\u00e1cara Ficticia 82",
        "S\u00edtio Ficticio 82",
        "Fazenda Ficticia 82",
        "Cal\u00e7ada Ficticia 82",
        "Galeria Ficticia 82",
        "Condom\u00ednio Ficticio 82",
        "Edif\u00edcio Ficticio 82",
        "Trevo Ficticio 82",
        "Contorno Ficticio 82",
        "Anel Ficticio 82",
        "Ruas Ficticia e Modelo, 82",
        "Avenidas Ficticias 82",
        "SQN 210",
        "QNB 14",
        "https://example.com/sqs-210",
        # separadores, marcação e palavra partida ou colada
        "Rua<br>Ficticia",
        "<b>Rua</b> Ficticia",
        "Ru&shy;a Ficticia",
        "RuaFicticia",
        # CEP
        "01000 000",
        "C.E.P. 01000000",
        "CEP n. 01000000",
        "CEP n\u00ba 01000000",
    ],
)
def test_issue_495_escrita_usual_e_reconhecida(texto):
    assert parece_endereco(texto)


@pytest.mark.parametrize("separador", list("<>&!?%\\~^@$\u2192\u25cf\u2013\u00b0"))
def test_issue_495_qualquer_simbolo_separa_o_tipo_do_nome(separador):
    assert parece_endereco(f"Rua{separador}Ficticia")


@pytest.mark.parametrize(
    "texto",
    [
        "Atendimento via nota.",
        "Atendimento via WhatsApp! Aberto h\u00e1 8 anos.",
        "Gest\u00e3o via app? S\u00e3o 3 planos.",
        "Planos via app por R$ 100 ao m\u00eas.",
        "Internet via r\u00e1dio 5G.",
        "Quadra de areia.",
        "quadra a combinar",
        "Parque de m\u00e1quinas pr\u00f3prio.",
        "Jardim de inverno.",
        "Bloco de notas.",
        "Setor de servi\u00e7os.",
        "Ruas e avenidas da regi\u00e3o.",
        "TVs novas e usadas.",
        "Est. 1990",
        "Vers\u00e3o V. 2",
        "pt-BR 2024",
        "BR 2024",
        "Atendemos SP 200.000 habitantes",
        "Atendemos sp 310 mil",
        "https://example.com/es-419/ajuda",
        "R$ 45,00",
        "R&S Modelo",
        "QSA com 2 s\u00f3cios",
        "Ruanda Modelo",
        "Pedido 01000000",
    ],
)
def test_issue_495_texto_parecido_continua_visivel(texto):
    assert not parece_endereco(texto)


@pytest.mark.parametrize(
    "nome",
    [
        "J R Modelo",
        "M R Modelo",
        "S R Modelo",
        "A & R Modelo",
        "Modelo R S",
        "R Modelo",
        "Modelo R, Servi\u00e7os",
        "R+F Modelo",
        "https://example.com/r-modelo",
    ],
)
def test_issue_495_r_sem_numero_nao_conta_no_nome_da_empresa(nome):
    assert not parece_endereco(nome, nome_de_empresa=True)
    assert parece_endereco(nome)


@pytest.mark.parametrize(
    "nome",
    [
        "R Ficticia, 82",
        "r fict\u00edcia 82",
        "R E, 12",
        "R 82",
        "R, Ficticia s/n",
        "J R Modelo 10",
        "R. Ficticia",
        "Rua Ficticia",
        "Tv. Ficticia",
        "Lanches R Ficticia%2082",
    ],
)
def test_issue_495_logradouro_no_nome_continua_oculto(nome):
    assert parece_endereco(nome, nome_de_empresa=True)


def test_issue_495_no_nome_o_guardado_continua_valendo():
    guardado = "Sintetica Gama 55"
    assert parece_endereco(f"R Modelo {guardado}", [guardado], nome_de_empresa=True)


# Ressalva 3 do laudo do #491: cada caso cai quando a parte correspondente da regra é reduzida.
@pytest.mark.parametrize("sinal", list(":/+_;'\"\u00ab\u201c()\u00b7|#*="))
def test_issue_495_sinal_entre_o_nome_e_o_numero(sinal):
    assert parece_endereco(f"Via Ficticia{sinal}82")


@pytest.mark.parametrize(
    "texto",
    [
        "Via um dois tres quatro cinco seis sete oito 82",
        "Tv um dois tres quatro cinco seis sete oito 82",
        "Via Ficticia 123456",
        "Via Prof. Ficticio 82",
        "Rua%252520Ficticia",
        # Só a terceira volta desfaz o "u" codificado.
        "A%25252576enida Ficticia",
        # Invisível entre duas palavras em minúsculas: só a leitura com espaço separa.
        "rua\u200bficticia",
        "BR - 230",
    ],
)
def test_issue_495_limites_que_a_regra_alcanca(texto):
    assert parece_endereco(texto)


@pytest.mark.parametrize(
    "texto",
    [
        "Via um dois tres quatro cinco seis sete oito nove 82",
        "Via Ficticia 1234567",
        "Previa do plano 82",
    ],
)
def test_issue_495_fora_dos_limites_continua_visivel(texto):
    assert not parece_endereco(texto)


@pytest.mark.parametrize(
    ("texto", "guardado"),
    [
        # só a leitura direta casa: a decodificada troca "&lt" por "<"
        ("Sala XY&lt34", "xylt34"),
        # só a decodificada casa
        ("Sala XY&#57;934", "xy9934"),
    ],
)
def test_issue_495_guardado_vale_nas_duas_leituras(texto, guardado):
    assert parece_endereco(texto, [guardado])


@pytest.mark.parametrize(
    "unidade",
    [
        "r ",
        "r,",
        "quadra ",
        "br/",
        "est. ",
        "sqn ",
        "01000 ",
        "s/",
        "v. a ",
        "lote " + "~" * 40,
    ],
)
def test_issue_495_texto_longo_repetitivo_termina(unidade):
    parece_endereco(unidade * (400_000 // len(unidade)) + " ")
