"""Grafias da #313, sempre com dados gerados, sem rede e sem carga real."""

import pytest
from catalogo_sintetico import cnpj_sintetico
from test_catalogo_rfb_cpf import (
    _cnpj_pontuado,
    _cpf_valido,
    _dv,
    _pontuado,
    cpf_sintetico,
)
from test_catalogo_rfb_digitos import EI, NAO_EI, _arquivos, _recorte

from raio_x import mascara_cpf
from raio_x.catalogo import rfb
from raio_x.mascara_cpf import CPF_MASCARA, mascarar_cpf_no_nome

CPF = cpf_sintetico(313)
CNPJ = cnpj_sintetico(313)
# Corpo gerado por contador, com ambos os verificadores calculados para o teste de fronteira.
CORPO = CPF[:9]
VALIDO = CORPO + _dv(CORPO) + _dv(CORPO + _dv(CORPO))
GRAFIAS = {
    "quebra": "\n",
    "tabulacao": "\t",
    "espacos": "  ",
    "pontos": "...",
    "virgula": ",",
    "dois_pontos": ":",
    "sublinhado": "_",
    "invisivel": "\u200b",
    "palavras": " por extenso ",
    "hifen_tipografico": "\u2011",
}
CASOS = {
    chave: sep.join((CPF[:3], CPF[3:6], CPF[6:9], CPF[9:]))
    for chave, sep in GRAFIAS.items()
}
CASOS.update(
    {
        "entre_digitos": CPF[:5] + "\u200d" + CPF[5:],
        "antes_dos_verificadores": CPF[:9] + "–" + CPF[9:],
        "prefixo_colado": "7" + VALIDO,
        "sufixo_colado": VALIDO + "8",
        "centro": "77" + VALIDO + "88",
        "pontuado_colado": "7" + _pontuado(CPF) + "8",
        "misto": CPF[:5] + chr(0x660 + int(CPF[5])) + CPF[6:],
    }
)
for zero in ("٠", "०", "０"):
    CASOS[f"decimal_{ord(zero)}"] = "".join(chr(ord(zero) + int(d)) for d in CPF)


@pytest.mark.parametrize("caso", sorted(CASOS))
def test_issue_313_grafia_e_segunda_aplicacao(caso):
    nome = f"Oficina {CASOS[caso]} Exemplo"
    saida = mascarar_cpf_no_nome(nome)
    assert saida == f"Oficina {CPF_MASCARA} Exemplo"
    assert mascarar_cpf_no_nome(saida) == saida


CONTROLES = ["", "24 Horas", "2026", "12345678", CNPJ, _cnpj_pontuado(CNPJ)]


@pytest.mark.parametrize("numero", CONTROLES)
def test_issue_313_controles(numero):
    nome = f"Oficina {numero} Exemplo"
    assert mascarar_cpf_no_nome(nome) == nome


def test_issue_313_conta_cada_campo_e_preserva_cnpj(tmp_path, caplog):
    nome = f"Titular {CASOS['virgula']} e {CASOS['palavras']}"
    lote = _recorte(
        tmp_path, [(EI, nome, CASOS["pontos"]), (EI, "Loja 24 Horas", CNPJ)]
    )
    assert lote.nomes_mascarados == 2
    por_cnpj = {e["cnpj"]: e for e in lote.estabelecimentos}
    titular = por_cnpj[cnpj_sintetico(1)]
    assert titular["nome_empresarial"] == f"Titular {CPF_MASCARA} e {CPF_MASCARA}"
    assert titular["nome_fantasia"] == CPF_MASCARA
    assert por_cnpj[cnpj_sintetico(2)]["nome_fantasia"] == CNPJ
    assert all(bruto not in caplog.text for bruto in CASOS.values())


def _residuos(registros):
    """Conta resíduos do modo de teste (#116), um por campo, em uma passagem.

    Recebe os registros finais do recorte, depois da máscara, de toda natureza jurídica
    (#572). Diferentemente de nomes_mascarados, qualquer campo contado aqui impede a
    publicação.
    """
    return sum(
        mascara_cpf.tem_sequencia_sensivel(nome)
        for registro in registros
        for nome in (registro["nome_empresarial"], registro["nome_fantasia"])
        if nome is not None
    )


@pytest.mark.parametrize("caso", sorted(CASOS))
def test_issue_313_modo_de_teste_detecta_escapes(caso, caplog):
    bruto = CASOS[caso]
    registro = dict(
        empresario_individual=True, nome_empresarial=bruto, nome_fantasia=None
    )
    assert _residuos(iter([registro])) == 1
    assert _residuos([dict(registro, nome_fantasia=f"{bruto} e {bruto}")]) == 2
    assert _residuos([dict(registro, empresario_individual=False)]) == 1
    assert bruto not in caplog.text


def test_issue_313_temporarios_e_contagem_residual(tmp_path, monkeypatch):
    bruto = CASOS["virgula"]
    arquivos = _arquivos(
        tmp_path, {1: ("ei", EI, bruto, bruto), 2: ("outra", NAO_EI, CPF, CNPJ)}
    )
    gravar = rfb.disco.gravar
    tabelas = set()

    def conferir(con, comando, linhas):
        tabelas.add(comando.split("INTO ")[1].split()[0])
        assert bruto not in repr(linhas)
        assert CPF not in repr(linhas)  # o da empresa que não é individual (#572)
        return gravar(con, comando, linhas)

    monkeypatch.setattr(rfb.disco, "gravar", conferir)
    with rfb.recorte_rfb_em_disco(**arquivos) as recorte:
        assert recorte.nomes_mascarados == 3
        registros = list(recorte.registros())
        assert _residuos(registros) == 0
        registros[0]["nome_fantasia"] = bruto
        assert _residuos(registros) == 1
    assert {"parcial", "empresa", "registro"} <= tabelas


@pytest.mark.parametrize("vizinho", [CNPJ, _cnpj_pontuado(CNPJ), "2026", "24"])
@pytest.mark.parametrize(
    "caso",
    ["invisivel", "palavras", "virgula", "decimal_1632", "misto", "entre_digitos"],
)
def test_issue_313_cpf_incomum_ao_lado_de_outro_numero(caso, vizinho):
    bruto = CASOS[caso]
    assert mascarar_cpf_no_nome(f"{bruto} {vizinho}") == f"{CPF_MASCARA} {vizinho}"
    assert mascarar_cpf_no_nome(f"{vizinho} {bruto}") == f"{vizinho} {CPF_MASCARA}"


def test_issue_313_nao_junta_numeros_de_contextos_diferentes():
    nome = "Loja 24 Horas desde 2026, lote 12345"
    assert mascarar_cpf_no_nome(nome) == nome


def test_issue_313_janelas_validas_sobrepostas():
    # Duas janelas geradas a partir do contador da issue compartilham dez dígitos.
    corpo = "313000000"
    primeiro = corpo + _dv(corpo) + _dv(corpo + _dv(corpo))
    serie = primeiro + _dv(primeiro[1:])
    assert _cpf_valido(serie[:11]) and _cpf_valido(serie[1:])
    assert mascarar_cpf_no_nome(serie) == CPF_MASCARA


def test_issue_313_rotulo_distingue_serie_sem_verificador():
    serie = "7" + CPF
    assert not any(_cpf_valido(serie[i : i + 11]) for i in range(2))
    assert not mascara_cpf.tem_sequencia_sensivel(serie)
    assert mascarar_cpf_no_nome(f"CPF: {serie}") == f"CPF: {CPF_MASCARA}"


def test_issue_313_cnpj_com_janela_valida_so_e_preservado_inteiro():
    cnpj = cnpj_sintetico(3)
    assert any(_cpf_valido(cnpj[i : i + 11]) for i in range(4))
    for numero in (cnpj, _cnpj_pontuado(cnpj)):
        assert mascarar_cpf_no_nome(numero) == numero
        assert mascarar_cpf_no_nome("7" + numero + "8") == CPF_MASCARA


@pytest.mark.parametrize(
    "caso", ["sublinhado", "invisivel", "palavras", "espacos", "virgula"]
)
def test_issue_313_blocos_visiveis_em_serie_maior(caso):
    assert mascarar_cpf_no_nome("8" + CASOS[caso] + "9") == CPF_MASCARA


@pytest.mark.parametrize("separador", [" ", "  ", "\n", "\t"])
def test_issue_313_espacos_nao_deixam_escapar_numero(separador):
    blocos = separador.join((CPF[:3], CPF[3:6], CPF[6:9], CPF[9:]))
    assert mascarar_cpf_no_nome("7" + blocos + "8") == CPF_MASCARA
    quebrado = CPF[:5] + separador + CPF[5:]
    assert mascarar_cpf_no_nome(f"24 {quebrado} {CNPJ}") == f"24 {CPF_MASCARA} {CNPJ}"


def test_issue_313_decimais_fora_da_mascara_preservam_grafia():
    prefixo = "Oficina ２４ Horas ² "
    sufixo = " / Loja १२३४"
    nome = prefixo + CASOS["misto"] + sufixo
    assert mascarar_cpf_no_nome(nome) == prefixo + CPF_MASCARA + sufixo


@pytest.mark.parametrize("sinal", [".", "/", "-", "...", ",", ":", "_", "\u200b", "–"])
@pytest.mark.parametrize("pontuar", [False, True])
def test_issue_313_fronteira_simetrica_nas_duas_pontas(sinal, pontuar):
    documento = cnpj_sintetico(3)
    if pontuar:
        documento = _cnpj_pontuado(documento)
    assert mascarar_cpf_no_nome(documento) == documento
    for texto in (documento + sinal + "55", "55" + sinal + documento):
        assert mascara_cpf.tem_sequencia_sensivel(texto)
        assert mascarar_cpf_no_nome(texto) == CPF_MASCARA
        assert not mascara_cpf.tem_sequencia_sensivel(mascarar_cpf_no_nome(texto))
