"""Policy Gate (#151): direitos de origem e de destino por fonte, conforme politicas-fontes.md."""

import re
from pathlib import Path
from types import MappingProxyType

import pytest
from catalogo_sintetico import cnpj_sintetico
from pistas_sinteticas import CNPJ
from politica_sintetica import (
    FONTE_AGREGADOR,
    FONTE_BRASILAPI_CNPJ,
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
    CONDICOES,
    DIREITOS_PADRAO,
    STATUS_DE_FONTE,
    Direitos,
    MotivoNegacao,
)

POLITICAS = (
    Path(__file__).resolve().parents[2] / "docs" / "coleta" / "politicas-fontes.md"
)


def linhas_de_status_no_documento() -> dict[str, str]:
    """A linha `| Status |` inteira de cada fonte, sem a coluna e sem a barra final."""
    texto = POLITICAS.read_text(encoding="utf-8")
    secoes = re.split(r"^### ", texto, flags=re.MULTILINE)[1:]
    linhas: dict[str, str] = {}
    for secao in secoes:
        titulo, _, corpo = secao.partition("\n")
        if titulo not in FONTES_DE_POLITICA:
            continue
        linha = next(
            (x for x in corpo.splitlines() if x.startswith("| Status |")), None
        )
        assert linha is not None, titulo
        linhas[titulo] = (
            linha.removeprefix("| Status |").strip().removesuffix("|").strip()
        )
    return linhas


def status_no_documento() -> dict[str, str]:
    """Status de cada fonte: o primeiro termo em código da linha `| Status |` da seção dela."""
    status: dict[str, str] = {}
    for fonte, linha in linhas_de_status_no_documento().items():
        codigo = re.search(r"`([^`]+)`", linha)
        status[fonte] = codigo.group(1) if codigo else "desligada"
    return status


# A linha de status de cada fonte como está em `docs/coleta/politicas-fontes.md`. Quem mudar o
# texto do documento (inclusive uma condição) falha aqui e precisa decidir o que o Gate faz.
LINHAS_DE_STATUS = {
    "Dados abertos RFB/CNPJ": "`permitido` (download do conjunto aberto, com atribuição).",
    "OpenStreetMap (Geofabrik + Pyosmium)": "`permitido` (download, uso interno e exportação sob a ODbL com atribuição).",
    "Sites das empresas (HTTPX + lxml, Extruct)": "`permitido` somente dentro da regra aprovada (decisão 1), verificada por site no momento da coleta.",
    "Busca web": "`só com API/contrato`. Decisão da etapa 2: só uso transitório, para descobrir URLs. | `só com API/contrato`. Não escolhida (a etapa 2 escolheu o Brave).",
    "Agregadores de links": "`proibido` (Linktree). Demais agregadores: `não testável`.",
    "Google Maps": "`só com API/contrato` (e sem exportação dos campos citados). Decisão 6: não contratar; fora do Beta.",
    "Instagram": "`proibido` para coleta direta. Business Discovery: `só com API/contrato`, fora do Beta (decisão), e só depois de a Meta confirmar a finalidade por escrito.",
    "LinkedIn": "`proibido`.",
    "Reclame Aqui": "`proibido` para raspagem. Data Hub: `só com API/contrato` e `a confirmar` (P15) por contrato; fora do Beta (decisão).",
    "BrasilAPI: CNPJ": "`permitido` só para consulta avulsa (etapa 2). Qualquer uso em volume: `proibido` pelo próprio serviço.",
    "BrasilAPI: CEP e geocodificação": "Desligada (decisão da etapa 2).",
}

# A condição de cada fonte que o Gate não consegue verificar e, por isso, nega, e a frase do
# documento de onde ela vem.
CONDICAO_NO_DOCUMENTO = {"consulta_avulsa": "só para consulta avulsa"}

# O que cada linha de status condiciona e o Gate não decide: o conector confere por site, no
# momento da coleta, ou a atribuição acompanha a exportação ao cliente.
CONDICAO_FORA_DO_GATE = {
    "Dados abertos RFB/CNPJ": "atribuição na exportação",
    "OpenStreetMap (Geofabrik + Pyosmium)": "ODbL e atribuição na exportação",
    "Sites das empresas (HTTPX + lxml, Extruct)": "regra de coleta, por site, no conector",
}

# Direitos esperados de cada fonte: (status, executar, repassar, condicao).
ESPERADO = {
    "Dados abertos RFB/CNPJ": ("permitido", True, True, ""),
    "OpenStreetMap (Geofabrik + Pyosmium)": ("permitido", True, True, ""),
    FONTE_SITES: ("permitido", True, True, ""),
    "Busca web": ("só com API/contrato", False, False, ""),
    "Agregadores de links": ("proibido", False, False, ""),
    "Google Maps": ("só com API/contrato", False, False, ""),
    "Instagram": ("proibido", False, False, ""),
    "LinkedIn": ("proibido", False, False, ""),
    "Reclame Aqui": ("proibido", False, False, ""),
    # Só para consulta avulsa e sem exportação confirmada (P8): executar depende de um contexto
    # que o contrato da parte 1 não traz, e o dado dela não repassa.
    FONTE_BRASILAPI_CNPJ: ("permitido", True, False, "consulta_avulsa"),
    "BrasilAPI: CEP e geocodificação": ("desligada", False, False, ""),
}


def test_a_tabela_de_direitos_cobre_exatamente_as_fontes_do_manifesto() -> None:
    assert set(DIREITOS_PADRAO) == set(FONTES_DE_POLITICA)
    assert isinstance(DIREITOS_PADRAO, MappingProxyType)


def test_o_status_da_tabela_e_o_do_documento_de_politicas() -> None:
    documento = status_no_documento()
    assert set(documento) == set(FONTES_DE_POLITICA)
    assert {f: d.status for f, d in DIREITOS_PADRAO.items()} == documento
    assert set(documento.values()) <= set(STATUS_DE_FONTE)


def test_as_condicoes_de_cada_linha_do_documento_estao_na_tabela() -> None:
    linhas = linhas_de_status_no_documento()
    # Nenhuma palavra do documento muda sem este teste falhar: a linha inteira é conferida.
    assert linhas == LINHAS_DE_STATUS
    for fonte, direitos in DIREITOS_PADRAO.items():
        if direitos.condicao:
            # A condição da tabela vem de uma frase da linha da própria fonte.
            assert CONDICAO_NO_DOCUMENTO[direitos.condicao] in linhas[fonte], fonte
    com_condicao = {f for f, d in DIREITOS_PADRAO.items() if d.condicao}
    assert com_condicao == {FONTE_BRASILAPI_CNPJ}
    assert set(CONDICAO_NO_DOCUMENTO) == set(CONDICOES) - {""}
    # Toda fonte `permitido` com uma ressalva na linha tem a ressalva no Gate ou fora dele,
    # declarada: nenhuma passa em silêncio.
    for fonte, linha in linhas.items():
        if status_no_documento()[fonte] != "permitido":
            continue
        ressalva = re.sub(r"^`permitido`\s*", "", linha).strip(" .")
        if ressalva:
            assert fonte in com_condicao | set(CONDICAO_FORA_DO_GATE), fonte


def test_os_direitos_de_cada_fonte_sao_os_esperados() -> None:
    assert set(ESPERADO) == set(FONTES_DE_POLITICA)
    assert {
        f: (d.status, d.executar, d.repassar, d.condicao)
        for f, d in DIREITOS_PADRAO.items()
    } == ESPERADO


def test_executar_e_repassar_sao_direitos_separados() -> None:
    separados = {f for f, d in DIREITOS_PADRAO.items() if d.executar and not d.repassar}
    assert separados == {FONTE_BRASILAPI_CNPJ}
    for fonte, direitos in DIREITOS_PADRAO.items():
        if direitos.executar or direitos.repassar:
            assert direitos.status == "permitido", fonte


def test_as_fontes_liberadas_sem_condicao_e_a_condicional() -> None:
    livres = {f for f, d in DIREITOS_PADRAO.items() if d.executar and not d.condicao}
    assert livres == {
        "Dados abertos RFB/CNPJ",
        "OpenStreetMap (Geofabrik + Pyosmium)",
        FONTE_SITES,
    }
    assert DIREITOS_PADRAO[FONTE_BRASILAPI_CNPJ].condicao == "consulta_avulsa"


@pytest.mark.parametrize(
    "fonte",
    sorted(f for f, d in DIREITOS_PADRAO.items() if d.executar and not d.condicao),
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


@pytest.mark.parametrize("escopo", ["completo", "avulsa", "consulta_avulsa"])
@pytest.mark.parametrize(
    "capacidade", ["consultar", "consultar_avulso", "consulta_avulsa"]
)
def test_destino_condicional_e_negado_porque_o_contrato_nao_traz_o_contexto(
    escopo: str, capacidade: str
) -> None:
    # `escopo` e `capabilities` são rótulos livres da pista e do adaptador: nenhum deles diz,
    # de forma inequívoca, que a consulta é avulsa. Sem o contexto, a fonte condicional é negada.
    alvo = manifesto(
        FONTE_BRASILAPI_CNPJ, accepts=("cnpj",), capabilities=(capacidade,)
    )
    pista = semente(CNPJ, escopo)
    decisao = montar_gate().avaliar(acao_de(pista, alvo), alvo, pista)
    assert (decisao.aprovada, decisao.motivo) == (
        False,
        MotivoNegacao.FONTE_CONDICIONAL_SEM_CONTEXTO,
    )


def test_destino_condicional_nao_consulta_o_dns() -> None:
    dns = ResolvedorFalso()
    alvo = manifesto(FONTE_BRASILAPI_CNPJ, accepts=("url_canonica",))
    pista = semente(Node("url_canonica", "https://example.com/"))
    decisao = montar_gate(dns).avaliar(acao_de(pista, alvo), alvo, pista)
    assert decisao.motivo == MotivoNegacao.FONTE_CONDICIONAL_SEM_CONTEXTO
    assert dns.consultas == []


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


def test_permissao_de_executar_nao_cria_direito_de_repasse() -> None:
    # A BrasilAPI de CNPJ executa (sob condição) e mesmo assim não repassa o que devolveu.
    direitos = DIREITOS_PADRAO[FONTE_BRASILAPI_CNPJ]
    assert (direitos.executar, direitos.repassar) == (True, False)
    alvo = manifesto(FONTE_RFB, accepts=("cnpj",), capabilities=("consultar",))
    pista = descoberta(CNPJ, FONTE_BRASILAPI_CNPJ)
    decisao = montar_gate().avaliar(acao_de(pista, alvo), alvo, pista)
    assert decisao.motivo == MotivoNegacao.ORIGEM_SEM_DIREITO


def test_origem_condicional_que_repassa_e_negada_sem_o_contexto() -> None:
    tabela = {
        **DIREITOS_PADRAO,
        FONTE_BRASILAPI_CNPJ: Direitos(
            "permitido", executar=True, repassar=True, condicao="consulta_avulsa"
        ),
    }
    alvo = manifesto(FONTE_RFB, accepts=("cnpj",), capabilities=("consultar",))
    pista = descoberta(CNPJ, FONTE_BRASILAPI_CNPJ)
    decisao = montar_gate(direitos=tabela).avaliar(acao_de(pista, alvo), alvo, pista)
    assert (decisao.aprovada, decisao.motivo) == (
        False,
        MotivoNegacao.FONTE_CONDICIONAL_SEM_CONTEXTO,
    )


def test_a_tabela_injetada_sem_condicao_nao_libera_a_fonte_condicional() -> None:
    # A condição do padrão vale mesmo se a tabela injetada vier sem ela (L-062): só o contrato
    # com o contexto de consulta avulsa (#34) libera a BrasilAPI de CNPJ.
    tabela = {
        **DIREITOS_PADRAO,
        FONTE_BRASILAPI_CNPJ: Direitos("permitido", executar=True, repassar=True),
    }
    alvo = manifesto(
        FONTE_BRASILAPI_CNPJ, accepts=("cnpj",), capabilities=("consultar",)
    )
    pista = semente(CNPJ)
    decisao = montar_gate(direitos=tabela).avaliar(acao_de(pista, alvo), alvo, pista)
    assert (decisao.aprovada, decisao.motivo) == (
        False,
        MotivoNegacao.FONTE_CONDICIONAL_SEM_CONTEXTO,
    )


def test_origem_injetada_que_repassa_sem_condicao_continua_negada() -> None:
    tabela = {
        **DIREITOS_PADRAO,
        FONTE_BRASILAPI_CNPJ: Direitos("permitido", executar=True, repassar=True),
    }
    alvo = manifesto(FONTE_RFB, accepts=("cnpj",), capabilities=("consultar",))
    pista = descoberta(CNPJ, FONTE_BRASILAPI_CNPJ)
    decisao = montar_gate(direitos=tabela).avaliar(acao_de(pista, alvo), alvo, pista)
    assert (decisao.aprovada, decisao.motivo) == (
        False,
        MotivoNegacao.FONTE_CONDICIONAL_SEM_CONTEXTO,
    )


def test_a_condicao_do_padrao_vale_so_para_a_fonte_que_o_padrao_condiciona() -> None:
    sem_condicao = Direitos("permitido", executar=True, repassar=True)
    # Só o que o padrão condiciona herda a condição; o resto da tabela injetada fica como veio.
    gate = montar_gate(
        direitos={FONTE_BRASILAPI_CNPJ: sem_condicao, FONTE_RFB: sem_condicao}
    )
    for fonte, motivo in (
        (FONTE_BRASILAPI_CNPJ, MotivoNegacao.FONTE_CONDICIONAL_SEM_CONTEXTO),
        (FONTE_RFB, ""),  # a aprovada não traz motivo
    ):
        alvo = manifesto(fonte, accepts=("cnpj",), capabilities=("consultar",))
        pista = semente(CNPJ)
        decisao = gate.avaliar(acao_de(pista, alvo), alvo, pista)
        assert decisao.motivo == motivo, fonte


def test_a_condicao_injetada_vale_numa_fonte_que_o_padrao_nao_condiciona() -> None:
    # A condição efetiva é a injetada; se vier vazia, a do padrão.
    tabela = {
        **DIREITOS_PADRAO,
        FONTE_RFB: Direitos(
            "permitido", executar=True, repassar=True, condicao="consulta_avulsa"
        ),
    }
    alvo = manifesto(FONTE_RFB, accepts=("cnpj",), capabilities=("consultar",))
    pista = semente(CNPJ)
    decisao = montar_gate(direitos=tabela).avaliar(acao_de(pista, alvo), alvo, pista)
    assert decisao.motivo == MotivoNegacao.FONTE_CONDICIONAL_SEM_CONTEXTO


def test_a_tabela_injetada_nao_muda_a_tabela_padrao() -> None:
    antes = dict(DIREITOS_PADRAO)
    montar_gate(
        direitos={
            **DIREITOS_PADRAO,
            FONTE_BRASILAPI_CNPJ: Direitos("permitido", executar=True, repassar=True),
        }
    )
    assert dict(DIREITOS_PADRAO) == antes
    assert DIREITOS_PADRAO[FONTE_BRASILAPI_CNPJ].condicao == "consulta_avulsa"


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
    ("status", "executar", "repassar", "condicao"),
    [
        ("inventado", True, True, ""),
        ("permitido", "sim", True, ""),
        ("permitido", True, 1, ""),
        ("permitido", True, True, "condicao_inventada"),
        ("permitido", True, True, None),
    ],
)
def test_direitos_malformados_sao_recusados(
    status: str, executar: object, repassar: object, condicao: object
) -> None:
    with pytest.raises(PistaInvalida):
        Direitos(status, executar, repassar, condicao)  # type: ignore[arg-type]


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
