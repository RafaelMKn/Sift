"""Policy Gate (#151): direitos de origem e de destino por fonte, conforme politicas-fontes.md."""

import re
from pathlib import Path
from types import MappingProxyType

import pytest
from catalogo_sintetico import cnpj_sintetico
from pistas_sinteticas import CNPJ
from politica_sintetica import (
    FONTE_AGREGADOR,
    FONTE_LINKEDIN,
    FONTE_RFB,
    FONTE_SITES,
    ResolvedorFalso,
    acao_de,
    descoberta,
    manifesto,
    montar_gate,
    semente,
)

from raio_x.pistas import FONTES_DE_POLITICA, Action, Node, PistaInvalida
from raio_x.pistas.politica import (
    DIREITOS_PADRAO,
    STATUS_DE_FONTE,
    Direitos,
    MotivoNegacao,
)

POLITICAS = (
    Path(__file__).resolve().parents[2] / "docs" / "coleta" / "politicas-fontes.md"
)


def status_no_documento() -> dict[str, str]:
    """Status de cada fonte: o primeiro termo em código da linha `| Status |` da seção dela."""
    texto = POLITICAS.read_text(encoding="utf-8")
    secoes = re.split(r"^### ", texto, flags=re.MULTILINE)[1:]
    status: dict[str, str] = {}
    for secao in secoes:
        titulo, _, corpo = secao.partition("\n")
        if titulo not in FONTES_DE_POLITICA:
            continue
        linha = next(
            (x for x in corpo.splitlines() if x.startswith("| Status |")), None
        )
        assert linha is not None, titulo
        codigo = re.search(r"`([^`]+)`", linha)
        status[titulo] = codigo.group(1) if codigo else "desligada"
    return status


def test_a_tabela_de_direitos_cobre_exatamente_as_fontes_do_manifesto() -> None:
    assert set(DIREITOS_PADRAO) == set(FONTES_DE_POLITICA)
    assert isinstance(DIREITOS_PADRAO, MappingProxyType)


def test_o_status_da_tabela_e_o_do_documento_de_politicas() -> None:
    documento = status_no_documento()
    assert set(documento) == set(FONTES_DE_POLITICA)
    assert {f: d.status for f, d in DIREITOS_PADRAO.items()} == documento
    assert set(documento.values()) <= set(STATUS_DE_FONTE)


def test_so_a_fonte_permitida_executa_e_repassa() -> None:
    for fonte, direitos in DIREITOS_PADRAO.items():
        esperado = direitos.status == "permitido"
        assert (direitos.executar, direitos.repassar) == (esperado, esperado), fonte


def test_as_fontes_do_beta_estao_liberadas_e_as_vedadas_nao() -> None:
    liberadas = {f for f, d in DIREITOS_PADRAO.items() if d.executar}
    assert liberadas == {
        "Dados abertos RFB/CNPJ",
        "OpenStreetMap (Geofabrik + Pyosmium)",
        FONTE_SITES,
        "BrasilAPI: CNPJ",
    }


@pytest.mark.parametrize(
    "fonte", sorted(f for f, d in DIREITOS_PADRAO.items() if d.executar)
)
def test_destino_permitido_aprova_a_acao_de_uma_semente(fonte: str) -> None:
    alvo = manifesto(fonte, accepts=("cnpj",), capabilities=("consultar",))
    pista = semente(CNPJ)
    decisao = montar_gate().avaliar(acao_de(pista, alvo), alvo, pista)
    assert decisao.aprovada is True
    assert decisao.motivo == ""


@pytest.mark.parametrize(
    "fonte", sorted(f for f, d in DIREITOS_PADRAO.items() if not d.executar)
)
def test_destino_sem_direito_e_negado_com_o_motivo_estavel(fonte: str) -> None:
    alvo = manifesto(fonte, accepts=("cnpj",), capabilities=("consultar",))
    pista = semente(CNPJ)
    decisao = montar_gate().avaliar(acao_de(pista, alvo), alvo, pista)
    assert decisao.aprovada is False
    assert decisao.motivo == MotivoNegacao.DESTINO_SEM_DIREITO


@pytest.mark.parametrize(
    "fonte", sorted(f for f, d in DIREITOS_PADRAO.items() if not d.repassar)
)
def test_origem_que_nao_repassa_nega_a_pista_mesmo_com_destino_liberado(
    fonte: str,
) -> None:
    alvo = manifesto(FONTE_RFB, accepts=("cnpj",), capabilities=("consultar",))
    pista = descoberta(CNPJ, fonte)
    decisao = montar_gate().avaliar(acao_de(pista, alvo), alvo, pista)
    assert (decisao.aprovada, decisao.motivo) == (
        False,
        MotivoNegacao.ORIGEM_SEM_DIREITO,
    )


def test_origem_liberada_repassa_para_destino_liberado() -> None:
    alvo = manifesto(FONTE_RFB, accepts=("cnpj",), capabilities=("consultar",))
    pista = descoberta(CNPJ, FONTE_SITES)
    assert montar_gate().avaliar(acao_de(pista, alvo), alvo, pista).aprovada


def test_a_semente_nao_tem_origem_para_avaliar() -> None:
    # A semente vem com o alvo: só o destino conta (pistas.md, regra 5).
    alvo = manifesto(FONTE_RFB, accepts=("cnpj",), capabilities=("consultar",))
    pista = semente(CNPJ)
    assert pista.origem is None
    assert montar_gate().avaliar(acao_de(pista, alvo), alvo, pista).aprovada


def test_fonte_de_origem_sem_entrada_na_tabela_e_negada() -> None:
    alvo = manifesto(FONTE_RFB, accepts=("cnpj",), capabilities=("consultar",))
    pista = descoberta(CNPJ, "Fonte que o manifesto não conhece")
    decisao = montar_gate().avaliar(acao_de(pista, alvo), alvo, pista)
    assert (decisao.aprovada, decisao.motivo) == (
        False,
        MotivoNegacao.ORIGEM_DESCONHECIDA,
    )


def test_fonte_de_destino_sem_entrada_na_tabela_e_negada() -> None:
    sem_rfb = {f: d for f, d in DIREITOS_PADRAO.items() if f != FONTE_RFB}
    alvo = manifesto(FONTE_RFB, accepts=("cnpj",), capabilities=("consultar",))
    pista = semente(CNPJ)
    decisao = montar_gate(direitos=sem_rfb).avaliar(acao_de(pista, alvo), alvo, pista)
    assert (decisao.aprovada, decisao.motivo) == (
        False,
        MotivoNegacao.DESTINO_DESCONHECIDO,
    )


def test_tabela_injetada_separa_executar_de_repassar() -> None:
    # Fonte que o Sift pode consultar, mas cujo dado não pode seguir para outra fonte.
    tabela = {
        **DIREITOS_PADRAO,
        FONTE_SITES: Direitos("permitido", executar=True, repassar=False),
    }
    gate = montar_gate(direitos=tabela)
    alvo = manifesto(FONTE_RFB, accepts=("cnpj",), capabilities=("consultar",))
    pista = descoberta(CNPJ, FONTE_SITES)
    decisao = gate.avaliar(acao_de(pista, alvo), alvo, pista)
    assert decisao.motivo == MotivoNegacao.ORIGEM_SEM_DIREITO
    consulta = manifesto(FONTE_SITES, accepts=("cnpj",), capabilities=("consultar",))
    assert gate.avaliar(
        acao_de(semente(CNPJ), consulta), consulta, semente(CNPJ)
    ).aprovada


def test_a_origem_e_conferida_antes_do_destino_e_o_destino_antes_da_rede() -> None:
    dns = ResolvedorFalso()
    gate = montar_gate(dns)
    alvo = manifesto(FONTE_LINKEDIN, accepts=("url_canonica",))
    pista = descoberta(Node("url_canonica", "https://10.0.0.5/"), FONTE_AGREGADOR)
    # Origem e destino sem direito, e a URL também é insegura: vale a origem.
    assert (
        gate.avaliar(acao_de(pista, alvo), alvo, pista).motivo
        == MotivoNegacao.ORIGEM_SEM_DIREITO
    )
    pista = descoberta(Node("url_canonica", "https://10.0.0.5/"), FONTE_SITES)
    assert (
        gate.avaliar(acao_de(pista, alvo), alvo, pista).motivo
        == MotivoNegacao.DESTINO_SEM_DIREITO
    )
    assert dns.consultas == []


@pytest.mark.parametrize(
    ("status", "executar", "repassar"),
    [("inventado", True, True), ("permitido", "sim", True), ("permitido", True, 1)],
)
def test_direitos_malformados_sao_recusados(
    status: str, executar: object, repassar: object
) -> None:
    with pytest.raises(PistaInvalida):
        Direitos(status, executar, repassar)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "tabela",
    [
        {},
        {"": Direitos("permitido", True, True)},
        {FONTE_RFB: "permitido"},
        [("Dados abertos RFB/CNPJ", Direitos("permitido", True, True))],
    ],
)
def test_tabela_de_direitos_malformada_e_recusada(tabela: object) -> None:
    with pytest.raises(PistaInvalida):
        montar_gate(direitos=tabela)  # type: ignore[arg-type]


def test_entrada_malformada_nao_passa_como_valida() -> None:
    gate = montar_gate()
    alvo = manifesto(FONTE_RFB, accepts=("cnpj",), capabilities=("consultar",))
    pista = semente(CNPJ)
    acao = acao_de(pista, alvo)
    outra_acao = Action(
        "consultar", Node("cnpj", cnpj_sintetico(2)), "completo", alvo.nome
    )
    outro_adaptador = Action("consultar", CNPJ, "completo", "outro_adaptador")
    for ruim in (
        ("não é Action", alvo, pista),
        (acao, "não é Manifesto", pista),
        (acao, alvo, "não é Clue"),
        (outra_acao, alvo, pista),
        (outro_adaptador, alvo, pista),
    ):
        with pytest.raises(PistaInvalida):
            gate.avaliar(*ruim)  # type: ignore[arg-type]
