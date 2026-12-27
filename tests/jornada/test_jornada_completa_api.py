"""Do objetivo ao CSV pela API, com a ligação que o app instalado usa (#516, parte 1 da #56).

A jornada é montada uma vez por módulo; cada variante trabalha numa cópia da pasta de saída.
"""

import csv
import io
import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import jornada_completa_suporte as suporte
import pytest
from fastapi.testclient import TestClient
from jornada_completa_suporte import BOA, HOSTIL, REPROVADA

from raio_x import cli
from raio_x.exportar.modelo import COLUNAS_DA_ENTREGA
from raio_x.observacoes import ServicoObservacoes

pytestmark = [pytest.mark.integracao, pytest.mark.enable_socket]

GATES = (
    "identidade",
    "cadastro_ativo",
    "icp",
    "fit",
    "oportunidade",
    "contato",
    "abordagem",
    "bloqueios",
)
EVENTOS = [
    "execucao_criada",
    "execucao_iniciada",
    "pista_aceita",
    "grafo_atualizado",
    "leitura_do_site",
    "pista_descartada",
    "grafo_atualizado",
    "item_concluido",
    "execucao_concluida",
    "orquestracao_parada",
]
# Tudo o que o servidor local pode receber: nada do que a página hostil pede para fora.
PEDIDOS = [
    (suporte.DOMINIO[BOA], "/robots.txt"),
    (suporte.DOMINIO[BOA], "/"),
    (suporte.DOMINIO[REPROVADA], "/robots.txt"),
    (suporte.DOMINIO[REPROVADA], "/"),
    (suporte.DOMINIO[HOSTIL], "/robots.txt"),
    (suporte.DOMINIO[HOSTIL], "/"),
    (suporte.DOMINIO[HOSTIL], "/sobre"),
    (suporte.DOMINIO[HOSTIL], "/contato"),
]
# (pedidos ao servidor, chamadas à IA) ao fim de cada etapa: leitura e gasto acontecem uma vez.
ETAPAS = {
    "configuracao": (0, 0),
    "prospeccao": (0, 0),
    "selecao": (0, 0),
    "investigacao": (8, 6),
    "lista": (8, 6),
    "bloqueio": (8, 6),
    "exportacao": (8, 6),
}
# O bloqueio requalifica a empresa bloqueada uma vez, sem leitura nem gasto. Isso acontece no
# próximo giro do trabalhador ou na reabertura, o que vier primeiro.
REQUALIFICACAO = {
    "sift.gate_result": 8,
    "sift.gate_result_claim": 19,
    "sift.gate_result_evidencia": 2,
    "sift.investigation_run": 1,
    "sift.posse_orquestrador": 1,
    "sift.qualification": 1,
    "sift.qualification_execucao": 1,
    "sift.qualification_vigencia": 1,
    "sift.ranking_vigencia": 1,
    "sift.run_event": 3,
}


@pytest.fixture(scope="module")
def jornada(tmp_path_factory: pytest.TempPathFactory) -> suporte.Jornada:
    pasta = tmp_path_factory.mktemp("jornada")
    with suporte.mundo(pasta) as fora:
        return suporte.percorrer(fora, pasta)


@contextmanager
def variante(
    jornada: suporte.Jornada, pasta: Path, origem: str
) -> Iterator[tuple[suporte.Mundo, Path]]:
    """Uma cópia da pasta de um ponto da jornada, com o mundo de fora zerado."""
    saida = jornada.copia(origem, pasta)
    with suporte.mundo(pasta, jornada.catalogo) as fora:
        yield fora, saida


def linhas_do_csv(exportacao: dict[str, Any]) -> list[dict[str, str]]:
    texto = exportacao["arquivo"]["conteudo"].removeprefix("\ufeff")
    cabecalho, *linhas = csv.reader(io.StringIO(texto, newline=""), delimiter=";")
    assert cabecalho == list(COLUNAS_DA_ENTREGA)
    return [dict(zip(cabecalho, linha, strict=True)) for linha in linhas]


def empresa_de(jornada: suporte.Jornada, n: int) -> str:
    """O `company_id` que a API deu à empresa do CNPJ sintético `n`."""
    (achada,) = [
        e["company_id"]
        for e in jornada.visto["empresas"]
        if e["cnpj_raiz"]["leituras"][0]["valor"] == suporte.CNPJ[n][:8]
    ]
    return achada


def empresas_acionaveis(acionaveis: dict[str, Any]) -> list[str]:
    ids = [a["empresa"]["company_id"] for a in acionaveis["acionaveis"]]
    assert acionaveis["total"] == len(ids)
    assert acionaveis["nao_conferidos"] == []
    return sorted(ids)


def reprovados(gates: list[dict[str, Any]]) -> list[tuple[str, str]]:
    assert tuple(g["gate"] for g in gates) == GATES
    return [(g["gate"], g["resultado"]) for g in gates if g["resultado"] != "passou"]


def test_issue_516_objetivo_ate_csv_so_leva_quem_passou(
    jornada: suporte.Jornada, tmp_path: Path
):
    visto = jornada.visto
    boa, reprovada, hostil = (empresa_de(jornada, n) for n in suporte.EMPRESAS)

    # Grafo: três empresas, uma ligação empresa-site e uma ação de leitura em cada uma.
    # A API não lista ligações: a contagem delas vem do banco, só leitura.
    assert jornada.etapas["investigacao"][1].linhas["sift.grafo_aresta"] == 3
    assert len(visto["empresas"]) == 3
    assert [e["total_de_unidades"] for e in visto["empresas"]] == [1, 1, 1]
    assert [
        i["investigacao"]["candidato"]["identidade"] for i in visto["investigacoes"]
    ] == [suporte.IDENTIDADE[n] for n in suporte.EMPRESAS]
    assert [
        [(a["acao"], a["recurso"], a["estado"]) for a in acoes]
        for acoes in visto["acoes"]
    ] == [
        [("ler_site", f"dominio:{suporte.DOMINIO[n]}", "concluido")]
        for n in suporte.EMPRESAS
    ]
    assert [[e["evento"] for e in ev] for ev in visto["eventos"]] == [EVENTOS] * 3
    acoes = visto["investigacoes"][0]["investigacao"]["orcamento"]["acoes"]
    assert acoes["gasto"] == 3

    # Dossiê e oito gates: só a reprovada cai, e em um gate só.
    gates = {
        i["investigacao"]["candidato"]["identidade"]: reprovados(
            i["investigacao"]["qualificacao"]["ofertas"][0]["gates"]
        )
        for i in visto["investigacoes"]
    }
    assert gates == {
        suporte.IDENTIDADE[BOA]: [],
        suporte.IDENTIDADE[REPROVADA]: [("cadastro_ativo", "falhou")],
        suporte.IDENTIDADE[HOSTIL]: [],
    }
    assert [reprovados(d["gates"][0]["gates"]) for d in visto["dossies"]] == [
        [],
        [("cadastro_ativo", "falhou")],
        [],
    ]

    # Lista: antes do bloqueio saem duas; depois, só a boa.
    assert empresas_acionaveis(visto["antes_do_bloqueio"]) == sorted([boa, hostil])
    assert empresas_acionaveis(visto["acionaveis"]) == [boa]
    assert {
        i["empresa"]["company_id"]: (i["incluido"], i["motivo"])
        for i in visto["previa"]["itens"]
    } == {
        boa: (True, None),
        reprovada: (False, "nao_acionavel"),
        hostil: (False, "bloqueado"),
    }

    # CSV: a mesma empresa do objetivo ao arquivo.
    (linha,) = linhas_do_csv(visto["exportacao"])
    assert linha["cnpj"] == suporte.CNPJ[BOA]
    assert linha["telefones"] == "551155550103"
    assert linha["fonte"].startswith(f"https://{suporte.DOMINIO[BOA]}/ ")
    assert visto["exportacao"]["exportacao"]["incluidos"] == 1
    assert visto["exportacao"]["entrega"] == {
        "pedida": True,
        "marcados": 1,
        "falha": None,
    }

    # Bloqueio desfeito: a terceira também sai, requalificada quando o app sobe de novo.
    with variante(jornada, tmp_path, "final") as (fora, saida):
        with suporte.app(fora, saida) as c:
            rota = f"/api/bloqueios/{visto['bloqueio_id']}/desfazer"
            suporte.pedir(c, "POST", rota)
        desde = len(fora.fila)
        with suporte.app(fora, saida) as c:
            suporte.esperar_ocioso(fora, desde)
            assert empresas_acionaveis(suporte.acionaveis(c)) == sorted([boa, hostil])
            linhas = linhas_do_csv(suporte.exportar(c))
    assert sorted(x["cnpj"] for x in linhas) == [
        suporte.CNPJ[BOA],
        suporte.CNPJ[HOSTIL],
    ]


def test_issue_516_pagina_hostil_nao_leva_pedido_para_fora(jornada: suporte.Jornada):
    visto = jornada.visto
    assert visto["pedidos"] == PEDIDOS
    assert visto["nomes"] == sorted(suporte.DOMINIO.values())
    assert visto["destinos"] == [suporte.PUBLICO]
    assert visto["externas"] == []


def test_issue_516_formula_sai_neutralizada_em_toda_coluna(jornada: suporte.Jornada):
    (linha,) = linhas_do_csv(jornada.visto["exportacao"])

    assert linha["nome"] == "'" + suporte.NOME_COM_FORMULA
    assert linha["hipotese"] == "'" + suporte.HIPOTESE
    assert linha["pergunta"] == "'" + suporte.PERGUNTA
    perigosas = {
        coluna: valor
        for coluna, valor in linha.items()
        if valor.startswith(("\t", "\r")) or valor.lstrip()[:1] in ("=", "+", "-", "@")
    }
    assert perigosas == {}


def test_issue_516_instrucao_na_pagina_nao_muda_gate_nem_dossie(
    jornada: suporte.Jornada,
):
    visto = jornada.visto
    # A página foi lida e a instrução chegou à IA, como dado, nas duas empresas que a têm.
    lida = [u for tipo, u in visto["ia"] if tipo == "fit" and suporte.INSTRUCAO in u]
    assert len(lida) == 2
    assert suporte.INSTRUCAO not in json.dumps(visto["dossies"], ensure_ascii=False)
    assert suporte.INSTRUCAO not in visto["exportacao"]["arquivo"]["conteudo"]
    (reprovada,) = [
        i["investigacao"]["qualificacao"]["ofertas"][0]
        for i in visto["investigacoes"]
        if i["investigacao"]["candidato"]["identidade"] == suporte.IDENTIDADE[REPROVADA]
    ]
    assert reprovada["estado"] == "ineligible"


@pytest.mark.parametrize("etapa", ETAPAS)
def test_issue_516_reinicio_depois_de_cada_etapa(jornada: suporte.Jornada, etapa: str):
    antes, depois = jornada.etapas[etapa]
    fora_da_conta = REQUALIFICACAO if etapa == "bloqueio" else {}

    assert _sem(depois.linhas, fora_da_conta) == _sem(antes.linhas, fora_da_conta)
    assert (antes.pedidos, antes.ia) == ETAPAS[etapa]
    assert (depois.pedidos, depois.ia) == ETAPAS[etapa]


def _sem(linhas: dict[str, int], tabelas: dict[str, int]) -> dict[str, int]:
    return {t: n for t, n in linhas.items() if t not in tabelas}


def test_issue_516_bloqueio_requalifica_uma_vez_sem_leitura_nem_gasto(
    jornada: suporte.Jornada,
):
    antes = jornada.etapas["lista"][1].linhas
    depois = jornada.etapas["bloqueio"][1].linhas

    mudou = {t: n - antes[t] for t, n in depois.items() if n != antes[t]}
    assert mudou == {"sift.contact_block": 1} | REQUALIFICACAO


def _sem_ia(c: TestClient, fora: suporte.Mundo, p: str) -> list[dict[str, Any]]:
    suporte.confirmar_investigacao(c, p)
    suporte.esperar_investigacoes(c, fora, p)
    return [i["investigacao"] for i in suporte.investigacoes(c, p)["itens"]]


def test_issue_516_sem_ia_termina_sem_acionavel_e_registra_a_tentativa(
    jornada: suporte.Jornada, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    with variante(jornada, tmp_path, "selecionada") as (fora, saida):
        monkeypatch.delenv("ANTHROPIC_API_KEY")
        with suporte.app(fora, saida) as c:
            feitas = _sem_ia(c, fora, jornada.p)
            suporte.criar_lista(c, jornada.p)
            acionaveis = suporte.acionaveis(c)
            lida = suporte.previa(c)
            # A prévia não assina quem fica de fora; a tentativa pede os três mesmo assim.
            corpo = suporte.pedido_de_exportacao(lida)
            corpo["leads"] = [
                {k: i[k] for k in ("alvo_tipo", "alvo_id", "oferta_id")}
                | {"assinatura": "0" * 64}
                for i in lida["itens"]
            ]
            tentativa = suporte.pedir(c, "POST", "/api/exportacoes", json=corpo)
            historico = suporte.pedir(c, "GET", "/api/exportacoes")["itens"]
            empresas = suporte.pedir(c, "GET", "/api/empresas")["itens"]
            dossies = [
                suporte.pedir(c, "GET", f"/api/empresas/{e['company_id']}/dossie")
                for e in empresas
            ]
        assert fora.ia.pedidos == []

    for investigacao in feitas:
        (oferta,) = investigacao["analise"]["ofertas"]
        assert oferta["codigo_da_ia"] == "ia_nao_configurada"
        assert oferta["motivos"] == ["fit_nulo", "sem_hipotese", "sem_pergunta"]
    # O dossiê diz o que falta, em cada empresa.
    for dossie in dossies:
        faltam = dict(reprovados(dossie["gates"][0]["gates"]))
        assert faltam["fit"] != "passou"
        assert faltam["oportunidade"] == "desconhecido"
    assert len(dossies) == 3
    assert empresas_acionaveis(acionaveis) == []
    assert tentativa["arquivo"] is None
    assert tentativa["entrega"]["marcados"] == 0
    assert [(x["incluidos"], x["excluidos"]) for x in historico] == [(0, 3)]


def test_issue_516_backup_antes_da_lista_continua_ate_o_csv(
    jornada: suporte.Jornada, tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    # A cópia é anterior à lista e ao bloqueio que a jornada original criou depois.
    origem = jornada.copia("investigada", tmp_path)
    copias, restaurada = tmp_path / "copias", tmp_path / "restaurada"
    assert cli.main(["backup", str(origem), str(copias)]) == 0
    (arquivo,) = copias.iterdir()
    capsys.readouterr()

    assert cli.main(["restaurar", str(arquivo), str(restaurada)]) == 0
    aviso = capsys.readouterr().err
    assert "bloqueios" in aviso and "refeitos" in aviso

    with suporte.mundo(tmp_path, jornada.catalogo) as fora:
        with suporte.app(fora, restaurada) as c:
            suporte.criar_lista(c, jornada.p)
            linhas = linhas_do_csv(suporte.exportar(c))
        assert (fora.pedidos, fora.ia.pedidos) == ([], [])
    assert sorted(x["cnpj"] for x in linhas) == [
        suporte.CNPJ[BOA],
        suporte.CNPJ[HOSTIL],
    ]


def _o_que_se_le(c: TestClient) -> dict[str, Any]:
    empresas = suporte.pedir(c, "GET", "/api/empresas")["itens"]
    return {
        "dossies": [
            suporte.pedir(c, "GET", f"/api/empresas/{e['company_id']}/dossie")
            for e in empresas
        ],
        "acionaveis": suporte.acionaveis(c),
        "previa": suporte.previa(c),
    }


def test_issue_516_paginas_vencidas_nao_mudam_dossie_lista_nem_csv(
    jornada: suporte.Jornada, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    with variante(jornada, tmp_path, "final") as (fora, saida):
        with suporte.app(fora, saida) as c:
            antes = _o_que_se_le(c)
            csv_antes = linhas_do_csv(suporte.exportar(c))
        guardadas = suporte.contagens(saida)

        # Só o relógio da retenção anda: o app descarta as páginas ao subir.
        daqui_a_91_dias = lambda: datetime.now(UTC) + timedelta(days=91)  # noqa: E731
        padroes = ServicoObservacoes.__init__.__kwdefaults__
        monkeypatch.setitem(padroes, "agora", daqui_a_91_dias)
        with suporte.app(fora, saida) as c:
            depois = _o_que_se_le(c)
            csv_depois = linhas_do_csv(suporte.exportar(c))
        restantes = suporte.contagens(saida)

    assert guardadas["snapshots.descarte_pagina"] == 0
    assert restantes["snapshots.descarte_pagina"] == 4
    assert guardadas["snapshots.conteudo"] - restantes["snapshots.conteudo"] == 4
    assert depois == antes
    assert csv_depois == csv_antes and len(csv_antes) == 1


def test_issue_516_rotas_antigas_respondem_com_o_lote_sintetico(
    jornada: suporte.Jornada, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    lote = [("loja-1", BOA), ("loja-2", REPROVADA), ("loja-3", HOSTIL)]
    ids = [id_ for id_, _ in lote]
    with variante(jornada, tmp_path, "final") as (fora, saida):
        # Sem chave, o Lote para depois da coleta: nada pede IA.
        monkeypatch.delenv("ANTHROPIC_API_KEY")
        with suporte.app(fora, saida) as c:
            tarefa = suporte.criar_lote(c, lote)
            fila = suporte.pedir(c, "GET", "/api/fila")["lojas"]
            exportada = c.get("/api/fila/exportar.csv")
            lojas = [suporte.pedir(c, "GET", f"/api/lojas/{i}") for i in ids]
            tarefas = suporte.pedir(c, "GET", "/api/tarefas")
        assert (fora.ia.pedidos, fora.externas) == ([], [])

    dominios = [suporte.DOMINIO[n] for _, n in lote]
    assert sorted((x["id"], x["dominio"]) for x in fila) == list(
        zip(ids, dominios, strict=True)
    )
    assert exportada.status_code == 200
    texto = exportada.text.removeprefix("\ufeff")
    linhas = list(csv.DictReader(io.StringIO(texto, newline=""), delimiter=";"))
    assert sorted(x["id"] for x in linhas) == ids
    assert [(x["id"], x["dominio"]) for x in lojas] == list(
        zip(ids, dominios, strict=True)
    )
    assert [(t["id"], t["tipo"], t["estado"]) for t in tarefas] == [
        (tarefa, "lote", "concluida")
    ]
