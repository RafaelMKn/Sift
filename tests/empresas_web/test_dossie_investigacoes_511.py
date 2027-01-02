"""Investigações da empresa e bloqueio ativo no dossiê (#511). Dados inventados."""

import json
import logging
import re
import shutil
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pytest
from base_sintetica import AGORA, OUTRO_WS
from catalogo_sintetico import cnpj_sintetico
from dossie_sintetico import POLITICA, Dossie
from checks_da_0022 import com_os_checks_da_0022
from gatilhos_da_0020 import sem_os_trocados

_TESTES = Path(__file__).resolve().parent.parent
sys.path[:0] = [
    str(_TESTES / p)
    for p in ("investigacao", "execucao", "site", "orquestracao", "persistencia_sqlite")
]

from duravel_sintetico import WS  # noqa: E402
from saida_sintetica import (  # noqa: E402
    RODADA_A,
    construir_saida,
    sufixos_da_saida_sintetica,
)
from test_analise_duravel import OFERTAS  # noqa: E402
from test_analise_duravel import correr as correr_analise  # noqa: E402
from test_atualizacao_analise import (  # noqa: E402
    COM_IA,
    SEM_TOKENS,
    analise_de,
    atualizar,
    correr,
    investigacoes,
)
from test_dossie_431 import bloquear, cliente, ler  # noqa: E402
from test_investigacao_servico import B, C, P, Servidor, servico, site  # noqa: E402
from test_qualificacao_servico import (  # noqa: E402
    OUTRO_CNPJ,
    TELEFONE,
    Cenario,
    pagina,
)

import raio_x.empresas  # noqa: E402
from raio_x import cli  # noqa: E402
from raio_x.db.sqlite import (  # noqa: E402
    ARQUIVO_TRANSACIONAL,
    PASTA_MIGRACOES,
    ArmazenamentoSqlite,
    aplicar_migracoes,
    pasta_do_banco,
)
from raio_x.db.sqlite_dossie_investigacoes import (  # noqa: E402
    _CONSULTA,
    investigacoes_da_empresa,
)
from raio_x.empresas import Alvo, ServicoEmpresas  # noqa: E402
from raio_x.evidencias import ServicoEvidencias  # noqa: E402
from raio_x.execucao.investigacao_modelo import (  # noqa: E402
    OrcamentoDaInvestigacao,
    id_da_atualizacao,
)
from raio_x.execucao.qualificacao import ServicoQualificacao  # noqa: E402
from raio_x.listas import TipoDeBloqueio  # noqa: E402
from raio_x.listas.servico import ListasGravadas  # noqa: E402
from raio_x.migracao_beta import migrar  # noqa: E402
from raio_x.oportunidades import OfertaAnalisada  # noqa: E402
from raio_x.qualificacao import Icp  # noqa: E402
from raio_x.qualificacao.servico import HistoricoDeQualificacoes  # noqa: E402

pytestmark = pytest.mark.integracao

EMAIL = "contato@example.com"
PRIMEIRA = OrcamentoDaInvestigacao(8, 30 * 1024**2, 400_000)
CEDO = "2026-11-30T00:00:00+00:00"
TARDE = "2026-12-27T00:00:00+00:00"
DESCARTE = {"decisao": "descartada", "codigo": "sem_adaptador", "quantidade": 1}
OFERTA_2 = OfertaAnalisada(
    WS, "oferta-2", "Oferta dois", "", "Ordenar pedidos", ("Equipe", "Pedidos"), "v1"
)
MIGRADA = {"tipo": "migrada", "origem": "o", "id_legado": "1", "migrado_em": CEDO}
POSICAO_77 = {"atualizacao": {"posicao": 77, "n": 1}}
GATILHOS = (
    "investigation_run_prospeccao_existe",
    "prospecting_candidate_so_na_previa",
    "run_event_execucao_existe",
)


# ---------------------------------------------------------------- cenário


@dataclass(frozen=True)
class Modelo:
    """Três empresas da mesma prospecção, com os identificadores do cenário."""

    saida: Path
    agora: datetime
    c1: str
    c2: str
    c3: str
    alvo: Alvo  # a unidade de C1
    run: str
    run2: str
    run3: str
    atu1: str
    atu2: str
    atu3: str
    criada: dict[str, str]


def _semear(saida: Path) -> Modelo:
    """C1 com duas atualizações; C2 só a prospecção; C3 cancelada antes da análise e atualizada."""
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm:
        c = Cenario(arm, pag=pagina(email=EMAIL))
        c.ativar_icp()
        run2, run3 = c.outras
        pag_b = pagina(
            legalName="Padaria Exemplo",
            taxID=OUTRO_CNPJ,
            telephone="(11) 5555-0303",
        )
        pag_c = pagina(
            legalName="Mercado Exemplo",
            taxID=cnpj_sintetico(375),
            telephone="(11) 5555-0404",
        )
        s = servico(arm, Servidor(**{B: pag_b}), agora=c.agora, ia_com_limite=True)
        s.iniciar(P, orcamento=PRIMEIRA, sites=[site(2, B)])
        s.executar(run2)
        correr_analise(analise_de(c))
        s.iniciar(P, orcamento=PRIMEIRA, sites=[site(3, C)])
        s.cancelar(run3)
        c.agora.avancar(days=1)
        s3 = servico(
            arm,
            Servidor(**{C: pag_c}),
            analise=analise_de(c),
            agora=c.agora,
            ia_com_limite=True,
        )
        atu3 = s3.atualizar(P, run3, orcamento=SEM_TOKENS).investigation_run_id
        correr(s3)
        # Com tokens: a análise da atualização tem Fit, e a unidade de C1 fica pronta.
        atu1 = atualizar(c, orcamento=COM_IA)
        c.agora.avancar(days=1)
        s4 = investigacoes(c)
        atu2 = s4.atualizar(P, c.run, orcamento=SEM_TOKENS).investigation_run_id
        s4.cancelar(atu2)
        correr(s4)
        agora = c.agora()
    d = Dossie(saida, ws=WS, prefixo="e")
    try:
        empresas = dict(
            d.arm.tx.execute(
                "SELECT escopo,"
                " json_extract(resultado_parcial,'$.conteudo.resolucao.company_id')"
                " FROM work_item"
                " WHERE acao='preparar_analise' AND estado='concluido'"
            )
        )
        criada = dict(
            d.arm.tx.execute(
                "SELECT investigation_run_id, criada_em FROM investigation_run"
            )
        )
        d.afirmar(empresas[c.run], "email", EMAIL, run=c.run, alvo=c.alvo, ha_dias=19)
    finally:
        d.fechar()
    c1, c2, c3 = empresas[c.run], empresas[run2], empresas[atu3]
    assert len({c1, c2, c3}) == 3
    return Modelo(
        saida, agora, c1, c2, c3, c.alvo, c.run, run2, run3, atu1, atu2, atu3, criada
    )


@pytest.fixture(scope="module")
def modelo(tmp_path_factory) -> Modelo:
    return _semear(tmp_path_factory.mktemp("dossie_511") / "saida")


@pytest.fixture
def copia(modelo, tmp_path) -> Path:
    shutil.copytree(modelo.saida, tmp_path / "saida")
    return tmp_path / "saida"


def dossie(pasta, monkeypatch, agora, empresa, ws=WS, ofertas=OFERTAS) -> dict:
    monkeypatch.setattr(cli, "_ofertas_do_portfolio", lambda *_: lambda: list(ofertas))
    with cliente(pasta, monkeypatch, ws, agora) as api:
        return ler(api, f"/api/empresas/{empresa}/dossie")[0]


def retrato(corpo: dict) -> tuple:
    return (
        corpo["investigacoes"],
        corpo["investigacoes_total"],
        corpo["linha_do_tempo"],
    )


@pytest.fixture(scope="module")
def retratos(modelo, tmp_path_factory) -> dict:
    """O que C1 e C3 mostram antes de qualquer intruso; a cópia é igual à de cada teste."""
    pasta = tmp_path_factory.mktemp("retratos_511")
    shutil.copytree(modelo.saida, pasta / "saida")
    with pytest.MonkeyPatch.context() as mp:
        return {
            e: retrato(dossie(pasta, mp, modelo.agora, e))
            for e in (modelo.c1, modelo.c3)
        }


def linha(
    numero, run, tipo, estado, data, *, original, prospeccao=P, descartes=()
) -> dict:
    return {
        "numero": numero,
        "investigation_run_id": run,
        "original_id": original,
        "prospecting_run_id": prospeccao,
        "tipo": tipo,
        "estado": estado,
        "data": data,
        "descartes": list(descartes),
    }


# ---------------------------------------------------------------- gravação direta


@contextmanager
def sql(saida: Path) -> Iterator[sqlite3.Connection]:
    """Gravação direta, sem chave estrangeira nem os gatilhos: cria o que a aplicação não cria."""
    caminho = pasta_do_banco(saida) / ARQUIVO_TRANSACIONAL
    with closing(sqlite3.connect(caminho, isolation_level=None)) as db:
        for gatilho in GATILHOS:
            db.execute(f"DROP TRIGGER IF EXISTS {gatilho}")
        yield db


def inserir(db, tabela, **campos) -> None:
    colunas, marcas = ", ".join(campos), ", ".join("?" * len(campos))
    db.execute(
        f"INSERT INTO {tabela} ({colunas}) VALUES ({marcas})",  # noqa: S608
        tuple(campos.values()),
    )


def execucao(db, id_, *, ws=WS, tipo="avulsa", criada=CEDO, **campos) -> str:
    inserir(
        db,
        "investigation_run",
        workspace_id=ws,
        investigation_run_id=id_,
        estado="concluida",
        tipo_origem=tipo,
        criada_em=criada,
        terminada_em=criada,
        **campos,
    )
    return id_


def preparacao(
    db,
    empresa,
    escopo,
    *,
    ws=WS,
    run=None,
    acao="preparar_analise",
    estado="concluido",
) -> None:
    resultado = {"conteudo": {"resolucao": {"company_id": empresa}}}
    inserir(
        db,
        "work_item",
        workspace_id=ws,
        work_item_id=f"w-{acao}-{escopo}",
        investigation_run_id=run or f"ana-{escopo}",
        acao=acao,
        recurso="x",
        escopo=escopo,
        estado=estado,
        tentativas=1,
        limite_tentativas=1,
        resultado_parcial=json.dumps(resultado),
        criado_em=CEDO,
        atualizado_em=CEDO,
    )


def candidato(
    db, run, *, ws=WS, prospeccao=P, posicao, grupo="candidato", selecionado=1
) -> None:
    inserir(
        db,
        "prospecting_candidate",
        workspace_id=ws,
        prospecting_run_id=prospeccao,
        grupo=grupo,
        posicao=posicao,
        identidade=f"x-{run}",
        dados="{}",
        selecionado=selecionado,
        investigation_run_id=run if selecionado else None,
    )


def evento(
    db,
    run,
    *,
    ws=WS,
    tipo="investigation_run",
    seq=1,
    nome="execucao_falhou",
    carga=None,
) -> None:
    inserir(
        db,
        "run_event",
        workspace_id=ws,
        event_id=f"ev-{tipo}-{run}-{seq}",
        tipo_execucao=tipo,
        execucao_id=run,
        sequencia=seq,
        ts=CEDO,
        evento=nome,
        carga=json.dumps(carga or {}),
    )


def descarte(
    db,
    run,
    *,
    ws=WS,
    decisao="descartada",
    codigo="sem_adaptador",
    sha="a" * 64,
) -> None:
    inserir(
        db,
        "grafo_descarte",
        workspace_id=ws,
        investigation_run_id=run,
        decisao=decisao,
        codigo=codigo,
        recurso_tipo="dominio",
        recurso_sha256=sha,
        criado_em=CEDO,
    )


def ocorrencia(db, id_, run, *, ws=WS, dominio="example.com") -> None:
    inserir(
        db,
        "source_occurrence",
        workspace_id=ws,
        occurrence_id=id_,
        recurso_tipo="dominio",
        recurso_valor=dominio,
        fonte="site",
        referencia_de_origem=f"https://{dominio}/{id_}",
        execucao=run,
        politica_fonte=POLITICA,
        criado_em=CEDO,
    )


def snapshot(db, id_, occurrence_id, *, ws=WS) -> None:
    inserir(
        db,
        "snapshot",
        workspace_id=ws,
        snapshot_id=id_,
        occurrence_id=occurrence_id,
        sha256="a" * 64,
        tamanho=1,
        capturado_em=CEDO,
        criado_em=CEDO,
    )


def lead(db, empresa, *, ws=WS) -> None:
    inserir(
        db,
        "migracao_lead",
        workspace_id=ws,
        origem="o",
        id_legado="1",
        tipo_origem="raiz",
        company_id=empresa,
        migrado_em=CEDO,
    )


def ler_direto(saida: Path, empresa: str, snapshots=()) -> tuple[int, list[dict]]:
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm:
        return investigacoes_da_empresa(
            arm, WS, empresa, list(snapshots), id_da_atualizacao=id_da_atualizacao
        )


# ---------------------------------------------------------------- investigações


def test_prospeccao_e_atualizacoes_com_tipo_original_e_data(
    modelo, copia, tmp_path, monkeypatch
):
    m = modelo
    corpo = dossie(tmp_path, monkeypatch, m.agora, m.c1)
    assert corpo["investigacoes"] == [
        linha(3, m.atu2, "atualizacao", "cancelada", m.criada[m.atu2], original=m.run),
        linha(
            2,
            m.atu1,
            "atualizacao",
            "concluida",
            m.criada[m.atu1],
            original=m.run,
            descartes=[DESCARTE],
        ),
        linha(
            1,
            m.run,
            "prospeccao",
            "concluida",
            m.criada[m.run],
            original=m.run,
            descartes=[DESCARTE],
        ),
    ]
    assert corpo["investigacoes_total"] == 3


def test_cada_empresa_ve_so_as_suas_inclusive_sem_evidencia(
    modelo, copia, tmp_path, monkeypatch
):
    m = modelo
    c2 = dossie(tmp_path, monkeypatch, m.agora, m.c2)
    assert c2["investigacoes"] == [
        linha(
            1,
            m.run2,
            "prospeccao",
            "concluida",
            m.criada[m.run2],
            original=m.run2,
            descartes=[DESCARTE],
        )
    ]
    assert c2["investigacoes_total"] == 1
    c3 = dossie(tmp_path, monkeypatch, m.agora, m.c3)
    assert c3["investigacoes"] == [
        linha(
            2,
            m.atu3,
            "atualizacao",
            "concluida",
            m.criada[m.atu3],
            original=m.run3,
            descartes=[DESCARTE],
        ),
        linha(1, m.run3, "prospeccao", "cancelada", m.criada[m.run3], original=m.run3),
    ]
    assert c3["investigacoes_total"] == 2


def test_avulsa_entra_pela_evidencia_e_sem_ela_nao(
    modelo, copia, tmp_path, monkeypatch
):
    d = Dossie(copia, ws=WS, prefixo="a")
    try:
        com, sem = d.investigacao(), d.investigacao()
        d.afirmar(modelo.c1, "agenda", "sem agenda", run=com, ha_dias=19)
    finally:
        d.fechar()
    with sql(copia) as db:
        # Item que não é a preparação: não pode desviar a ligação pela Evidence.
        preparacao(db, modelo.c1, "x", run=com, acao="ler_site")
        [(criada,)] = db.execute(
            "SELECT criada_em FROM investigation_run WHERE investigation_run_id = ?",
            (com,),
        )
    corpo = dossie(tmp_path, monkeypatch, modelo.agora, modelo.c1)
    assert corpo["investigacoes"][0] == linha(
        4, com, "avulsa", "concluida", criada, original=None, prospeccao=None
    )
    assert sem not in {i["investigation_run_id"] for i in corpo["investigacoes"]}
    assert corpo["investigacoes_total"] == 4


def test_lead_migrado_sem_original_e_com_a_data_do_inicio(tmp_path, monkeypatch):
    monkeypatch.setattr(
        raio_x.empresas, "_sufixos_publicos", sufixos_da_saida_sintetica
    )
    s = construir_saida(tmp_path)
    assert s.pasta == tmp_path / "saida"
    migrar(s.pasta, backup=tmp_path / "antes.tar.gz")
    with closing(sqlite3.connect(pasta_do_banco(s.pasta) / ARQUIVO_TRANSACIONAL)) as db:
        [(datada, run), (sem_data, run_sem_data)] = (
            db.execute(
                "SELECT l.company_id, r.investigation_run_id FROM migracao_lead l"
                " JOIN investigation_run r USING (workspace_id, origem, id_legado)"
                " WHERE l.workspace_id = 'beta' AND l.tipo_origem = ?"
                " AND l.lote_id IS ? AND l.id_legado = ?",
                chave,
            ).fetchone()
            for chave in (("lote", s.lote_a, "1"), ("raiz", None, "3"))
        )
    corpo = dossie(tmp_path, monkeypatch, AGORA, datada, ws="beta")
    assert corpo["investigacoes"] == [
        linha(
            1,
            run,
            "migrada",
            "concluida",
            RODADA_A["iniciada_em"],
            original=None,
            prospeccao=None,
        )
    ]
    assert corpo["investigacoes_total"] == 1
    assert corpo["linha_do_tempo"] == []
    corpo = dossie(tmp_path, monkeypatch, AGORA, sem_data, ws="beta")
    assert [(i["investigation_run_id"], i["data"]) for i in corpo["investigacoes"]] == [
        (run_sem_data, None)
    ]


def test_linha_do_tempo_traz_so_execucao_e_parada_das_listadas(
    modelo, copia, tmp_path, monkeypatch
):
    inteira = ["execucao_criada", "execucao_iniciada", "execucao_concluida"]
    inteira.append("orquestracao_parada")
    cancelada = ["execucao_criada", "execucao_cancelada"]
    c1 = dossie(tmp_path, monkeypatch, modelo.agora, modelo.c1)["linha_do_tempo"]
    assert [(e["investigacao"], e["evento"]) for e in c1] == [
        *((1, e) for e in inteira),
        *((2, e) for e in inteira),
        *((3, e) for e in cancelada),
    ]
    paradas = [e["motivo"] for e in c1 if e["evento"] == "orquestracao_parada"]
    assert paradas == ["meta_atingida", "meta_atingida"]
    c3 = dossie(tmp_path, monkeypatch, modelo.agora, modelo.c3)["linha_do_tempo"]
    assert [(e["investigacao"], e["evento"]) for e in c3] == [
        *((1, e) for e in cancelada),
        *((2, e) for e in inteira),
    ]


def test_com_25_saem_as_20_mais_novas_e_com_20_saem_todas(
    modelo, copia, tmp_path, monkeypatch
):
    def mais(inicio, fim):
        with sql(copia) as db:
            for i in range(inicio, fim):
                id_ = execucao(
                    db, f"x-{i:02d}", criada=f"2026-12-05T00:{i:02d}:00+00:00"
                )
                preparacao(db, modelo.c2, id_)

    mais(0, 19)
    corpo = dossie(tmp_path, monkeypatch, modelo.agora, modelo.c2)
    assert corpo["investigacoes_total"] == 20
    assert [i["numero"] for i in corpo["investigacoes"]] == list(range(20, 0, -1))
    assert {e["investigacao"] for e in corpo["linha_do_tempo"]} == {1}
    mais(19, 24)
    corpo = dossie(tmp_path, monkeypatch, modelo.agora, modelo.c2)
    assert corpo["investigacoes_total"] == 25
    assert [i["numero"] for i in corpo["investigacoes"]] == list(range(25, 5, -1))
    assert corpo["investigacoes"][0]["investigation_run_id"] == "x-23"
    # A prospecção virou a mais antiga e saiu da lista: os eventos dela saem junto.
    assert corpo["linha_do_tempo"] == []


def test_issue_499_empate_de_data_no_corte_das_20_sai_pelo_id(
    modelo, copia, tmp_path, monkeypatch
):
    with sql(copia) as db:  # gravadas fora da ordem do id, todas na mesma data
        for i in reversed(range(22)):
            preparacao(db, modelo.c2, execucao(db, f"x-{i:02d}", criada=TARDE))
    corpo = dossie(tmp_path, monkeypatch, modelo.agora, modelo.c2)
    assert corpo["investigacoes_total"] == 23
    assert [i["investigation_run_id"] for i in corpo["investigacoes"]] == [
        f"x-{i:02d}" for i in range(20)
    ]


def test_issue_499_o_corte_e_a_saida_desempatam_pelo_id():
    """Sem o desempate o SQL não promete ordem, e o plano de hoje a entrega mesmo assim."""
    achados = re.findall(r"DESC NULLS LAST, \w+\.investigation_run_id\b", _CONSULTA)
    assert len(achados) == 2


def test_ordem_pela_data_que_sai_e_data_ilegivel_vai_para_o_fim(tmp_path):
    saida = tmp_path / "saida"
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)):
        pass
    with sql(saida) as db:
        for id_, criada in (
            ("r-b", "2026-12-01T07:00:00-03:00"),
            ("r-a", "2026-12-01T10:00:00+00:00"),
        ):
            preparacao(db, "emp-o", execucao(db, id_, criada=criada))
        for id_, inicio in (
            ("m1", "2026-12-01T08:00:00-03:00"),
            ("m2", "2026-12-01 12:00:00"),
            ("m3", "2026-12-02"),
            ("m4", "ontem"),
            ("m5", None),
        ):
            execucao(
                db,
                id_,
                tipo="migrada",
                criada=TARDE,
                origem="o",
                id_legado=id_,
                migrado_em=TARDE,
                iniciada_em=inicio,
            )
            preparacao(db, "emp-o", id_)
    total, lidas = ler_direto(saida, "emp-o")
    assert total == 7
    assert [(i["numero"], i["investigation_run_id"], i["data"]) for i in lidas] == [
        (7, "m3", "2026-12-02"),
        (6, "m2", "2026-12-01 12:00:00"),
        (5, "m1", "2026-12-01T08:00:00-03:00"),
        (4, "r-a", "2026-12-01T10:00:00+00:00"),
        (3, "r-b", "2026-12-01T07:00:00-03:00"),
        (2, "m4", None),
        (1, "m5", None),
    ]


@pytest.mark.parametrize(
    "caso",
    ["sem_candidato_no_workspace", "run_avulso", "candidato_de_outra_prospeccao"],
)
def test_original_id_nulo_quando_atualizar_nao_aceitaria(
    caso, modelo, copia, tmp_path, monkeypatch
):
    with sql(copia) as db:
        if caso == "run_avulso":
            execucao(db, "y")
            candidato(db, "y", posicao=89)
            execucao(db, "y", ws=OUTRO_WS, tipo="prospeccao", prospecting_run_id=P)
        else:
            execucao(db, "y", tipo="prospeccao", prospecting_run_id=P)
        if caso == "sem_candidato_no_workspace":
            execucao(db, "y", ws=OUTRO_WS, tipo="prospeccao", prospecting_run_id=P)
            candidato(db, "y", ws=OUTRO_WS, posicao=88)
        if caso == "candidato_de_outra_prospeccao":
            candidato(db, "y", prospeccao="p-9", posicao=0)
        preparacao(db, modelo.c1, "y")
    corpo = dossie(tmp_path, monkeypatch, modelo.agora, modelo.c1)
    [achada] = [i for i in corpo["investigacoes"] if i["investigation_run_id"] == "y"]
    assert achada["original_id"] is None


def test_original_id_da_atualizacao_nao_depende_da_ordem_dos_ids(tmp_path):
    """O id da original é sorteado: aqui ele vem antes de `atu-` na ordem do texto."""
    saida = tmp_path / "saida"
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)):
        pass
    atualizacao = id_da_atualizacao(WS, "0-original", 1)
    with sql(saida) as db:
        for id_, criada in (("0-original", CEDO), (atualizacao, TARDE)):
            execucao(db, id_, tipo="prospeccao", criada=criada, prospecting_run_id=P)
        candidato(db, "0-original", posicao=0)
        carga = {"atualizacao": {"posicao": 0, "n": 1}}
        evento(db, atualizacao, nome="execucao_criada", carga=carga)
        preparacao(db, "emp-a", atualizacao)
    _, lidas = ler_direto(saida, "emp-a")
    assert [(i["investigation_run_id"], i["original_id"]) for i in lidas] == [
        (atualizacao, "0-original"),
        ("0-original", "0-original"),
    ]


def test_descarte_gravado_sai_com_codigo_e_quantidade_e_sem_registro_sai_vazio(
    modelo, copia, tmp_path, monkeypatch
):
    with sql(copia) as db:
        descarte(db, modelo.run, sha="b" * 64)
        descarte(db, modelo.run, sha="c" * 64)
        descarte(db, modelo.run, decisao="negada", codigo="fora_do_escopo")
    corpo = dossie(tmp_path, monkeypatch, modelo.agora, modelo.c1)
    assert {
        i["investigation_run_id"]: i["descartes"] for i in corpo["investigacoes"]
    } == {
        modelo.atu2: [],
        modelo.atu1: [DESCARTE],
        modelo.run: [
            {**DESCARTE, "quantidade": 3},
            {"decisao": "negada", "codigo": "fora_do_escopo", "quantidade": 1},
        ],
    }


# ---------------------------------------------------------------- só o vínculo certo


def _solta(db, id_="x") -> str:
    """Investigação deste Workspace sem vínculo com empresa: só um intruso a ligaria."""
    return execucao(db, id_)


def _prova_de(db, m: Modelo) -> tuple[str, str, str]:
    """Uma leitura que já sustenta uma afirmação da unidade de C1."""
    return db.execute(
        "SELECT s.snapshot_id, s.occurrence_id, o.execucao FROM claim k"
        " JOIN claim_evidence_ref r USING (workspace_id, claim_id)"
        " JOIN claim_evidence e USING (workspace_id, evidence_id)"
        " JOIN snapshot s USING (workspace_id, snapshot_id)"
        " JOIN source_occurrence o USING (workspace_id, occurrence_id)"
        " WHERE k.workspace_id = ? AND k.alvo_id = ? ORDER BY s.snapshot_id LIMIT 1",
        (WS, m.alvo.id),
    ).fetchone()


def preparacao_de_outro_workspace(db, m):
    preparacao(db, m.c1, _solta(db), ws=OUTRO_WS)
    return m.c1


def item_que_nao_e_preparacao(db, m):
    preparacao(db, m.c1, _solta(db), acao="ler_site")
    return m.c1


def preparacao_que_falhou(db, m):
    preparacao(db, m.c1, _solta(db), estado="falhou")
    return m.c1


def lead_migrado_de_outro_workspace(db, m):
    _solta(db)
    lead(db, m.c1, ws=OUTRO_WS)
    execucao(db, "x", ws=OUTRO_WS, **MIGRADA)
    return m.c1


def execucao_migrada_de_outro_workspace(db, m):
    _solta(db)
    lead(db, m.c1)
    execucao(db, "x", ws=OUTRO_WS, **MIGRADA)
    return m.c1


def snapshot_de_outro_workspace(db, m):
    snapshot_id, _, _ = _prova_de(db, m)
    [(da_outra_empresa,)] = db.execute(
        "SELECT occurrence_id FROM source_occurrence"
        " WHERE workspace_id = ? AND execucao = ? LIMIT 1",
        (WS, m.run2),
    )
    snapshot(db, snapshot_id, da_outra_empresa, ws=OUTRO_WS)
    return m.c1


def ocorrencia_de_outro_workspace(db, m):
    _, occurrence_id, _ = _prova_de(db, m)
    ocorrencia(db, occurrence_id, _solta(db), ws=OUTRO_WS)
    return m.c1


def preparacao_da_leitura_de_outro_workspace(db, m):
    _, _, leitura = _prova_de(db, m)
    preparacao(db, "emp-x", _solta(db), ws=OUTRO_WS, run=leitura)
    return m.c1


def item_da_leitura_que_nao_e_preparacao(db, m):
    _, _, leitura = _prova_de(db, m)
    preparacao(db, "emp-x", _solta(db), run=leitura, acao="ler_site")
    return m.c1


def analise_e_pedido_nao_sao_investigacao(db, m):
    for id_ in ("ana-x", "req-x"):
        preparacao(db, m.c1, _solta(db, id_))
    return m.c1


def numero_de_atualizacao_de_outro_workspace(db, m):
    execucao(db, id_da_atualizacao(WS, m.run, 3), ws=OUTRO_WS)
    _solta(db, id_da_atualizacao(WS, m.run, 4))
    return m.c1


def execucao_homonima_de_outro_workspace(db, m):
    execucao(db, m.run, ws=OUTRO_WS)
    return m.c1


def evento_de_outro_workspace(db, m):
    evento(db, m.run, ws=OUTRO_WS)
    return m.c1


def evento_de_prospeccao_com_o_mesmo_id(db, m):
    evento(db, m.run, tipo="prospecting_run")
    return m.c1


def descarte_de_outro_workspace(db, m):
    descarte(db, m.run, ws=OUTRO_WS, decisao="negada")
    return m.c1


def origem_da_atualizacao_de_outro_workspace(db, m):
    execucao(db, m.atu3, ws=OUTRO_WS, tipo="prospeccao", prospecting_run_id="p-9")
    candidato(db, _solta(db), prospeccao="p-9", posicao=2)
    return m.c3


def vinculo_da_atualizacao_de_outro_workspace(db, m):
    execucao(db, m.atu3, ws=OUTRO_WS)
    evento(db, m.atu3, ws=OUTRO_WS, nome="execucao_criada", carga=POSICAO_77)
    candidato(db, _solta(db), posicao=77)
    return m.c3


def vinculo_em_evento_de_prospeccao(db, m):
    evento(db, m.atu3, tipo="prospecting_run", carga=POSICAO_77)
    candidato(db, _solta(db), posicao=77)
    return m.c3


def candidato_de_outro_workspace(db, m):
    candidato(db, _solta(db), ws=OUTRO_WS, posicao=2)
    return m.c3


def candidato_de_outra_prospeccao(db, m):
    candidato(db, _solta(db), prospeccao="p-9", posicao=2)
    return m.c3


def candidato_ambiguo(db, m):
    db.execute("PRAGMA ignore_check_constraints = ON")
    candidato(db, _solta(db), posicao=2, grupo="ambiguo")
    return m.c3


INTRUSOS = [
    preparacao_de_outro_workspace,
    item_que_nao_e_preparacao,
    preparacao_que_falhou,
    lead_migrado_de_outro_workspace,
    execucao_migrada_de_outro_workspace,
    snapshot_de_outro_workspace,
    ocorrencia_de_outro_workspace,
    preparacao_da_leitura_de_outro_workspace,
    item_da_leitura_que_nao_e_preparacao,
    analise_e_pedido_nao_sao_investigacao,
    numero_de_atualizacao_de_outro_workspace,
    execucao_homonima_de_outro_workspace,
    evento_de_outro_workspace,
    evento_de_prospeccao_com_o_mesmo_id,
    descarte_de_outro_workspace,
    origem_da_atualizacao_de_outro_workspace,
    vinculo_da_atualizacao_de_outro_workspace,
    vinculo_em_evento_de_prospeccao,
    candidato_de_outro_workspace,
    candidato_de_outra_prospeccao,
    candidato_ambiguo,
]


@pytest.mark.parametrize("intruso", INTRUSOS, ids=lambda f: f.__name__)
def test_so_o_vinculo_deste_workspace_liga_a_investigacao(
    intruso, modelo, retratos, copia, tmp_path, monkeypatch
):
    with sql(copia) as db:
        empresa = intruso(db, modelo)
    corpo = dossie(tmp_path, monkeypatch, modelo.agora, empresa)
    assert retrato(corpo) == retratos[empresa]


# ---------------------------------------------------------------- custo


def _muitas(saida: Path, empresas: int) -> None:
    """Cada empresa com prospecção, análise, eventos, descarte, lead migrado e leitura."""
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)):
        pass
    with sql(saida) as db:
        db.execute("BEGIN")
        for k in range(empresas):
            empresa = f"emp-{k}"
            run = execucao(db, f"r-{k}")
            preparacao(db, empresa, run)
            evento(db, run, nome="execucao_criada")
            evento(db, run, seq=2, nome="execucao_concluida")
            descarte(db, run)
            execucao(db, f"m-{k}", **{**MIGRADA, "id_legado": str(k)})
            inserir(
                db,
                "migracao_lead",
                workspace_id=WS,
                origem="o",
                id_legado=str(k),
                tipo_origem="raiz",
                company_id=empresa,
                migrado_em=CEDO,
            )
            ocorrencia(db, f"o-{k}", run)
            snapshot(db, f"s-{k}", f"o-{k}")
        db.execute("COMMIT")


def _passos(saida: Path) -> int:
    """Passos da máquina do SQLite na leitura de emp-0, que precisa ser um comando só."""
    passos, comandos = [], []
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm:
        arm.tx.set_trace_callback(comandos.append)
        arm.tx.set_progress_handler(lambda: passos.append(1) or 0, 1)
        total, lidas = investigacoes_da_empresa(
            arm, WS, "emp-0", ["s-0"], id_da_atualizacao=id_da_atualizacao
        )
        arm.tx.set_progress_handler(None, 1)
        arm.tx.set_trace_callback(None)
    assert len(comandos) == 1
    assert total == 2
    assert {i["investigation_run_id"] for i in lidas} == {"r-0", "m-0"}
    return len(passos)


def test_custo_de_uma_consulta_nao_cresce_com_o_numero_de_empresas(tmp_path):
    for empresas in (10, 100):
        _muitas(tmp_path / str(empresas), empresas)
    assert _passos(tmp_path / "100") - _passos(tmp_path / "10") < 90
    for empresas in (10, 100):
        with sql(tmp_path / str(empresas)) as db:
            db.execute("DROP INDEX work_item_preparacao_empresa")
    assert _passos(tmp_path / "100") - _passos(tmp_path / "10") >= 90


def test_banco_no_0018_recebe_o_indice_sem_perder_dado(tmp_path):
    transacional = PASTA_MIGRACOES / "transacional"
    ate_18 = tmp_path / "ate-18"
    ate_18.mkdir()
    for arquivo in transacional.glob("*.sql"):
        if arquivo.name < "0019":
            (ate_18 / arquivo.name).write_bytes(arquivo.read_bytes())
    with closing(sqlite3.connect(tmp_path / "x.db", isolation_level=None)) as db:
        db.execute("PRAGMA foreign_keys = ON")
        aplicar_migracoes(db, ate_18)
        preparacao(db, "emp-1", "r", run=execucao(db, "r"))
        antes = set(db.iterdump())
        assert aplicar_migracoes(db, transacional) == [
            "0019_preparacao_por_empresa",
            "0020_exclusao_de_contato",
            "0021_icp_historico",
            "0022_escala_e_criterios_do_fit",
        ]
        assert com_os_checks_da_0022(sem_os_trocados(antes)) <= set(db.iterdump())
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert aplicar_migracoes(db, transacional) == []


# ---------------------------------------------------------------- bloqueio ativo


BLOQUEIOS = {
    "empresa": (TipoDeBloqueio.COMPANY, lambda m: m.c1),
    "unidade": (TipoDeBloqueio.ESTABLISHMENT, lambda m: m.alvo.id),
    "dominio": (TipoDeBloqueio.DOMINIO, lambda _: "example.com"),
    "telefone": (TipoDeBloqueio.TELEFONE, lambda _: TELEFONE),
    "email": (TipoDeBloqueio.EMAIL, lambda _: EMAIL),
}


def qualificar(saida, agora, *alvos, criterio=None, ofertas=OFERTAS) -> dict:
    """Avalia os alvos e devolve o que a qualificação diz de cada linha."""
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm:
        if criterio:
            historico = HistoricoDeQualificacoes(
                arm.qualificacoes, lambda _ws, r: r, agora=lambda: agora
            )
            historico.gravar_icp(Icp(WS, "icp", 2, (criterio,)))
            historico.ativar_icp(WS, "icp", 2, autor="pessoa")
        avaliador = ServicoQualificacao(
            arm,
            WS,
            ofertas=lambda: list(ofertas),
            fonte_restrita=lambda _: False,
            agora=lambda: agora,
        )
        for alvo in alvos:
            for oferta in ofertas:
                avaliador.qualificar(alvo, oferta.oferta_id)
        return {
            (alvo.id, lida["oferta_id"]): lida
            for alvo in alvos
            for lida in avaliador.leitura(alvo)["ofertas"]
        }


def desfazer(saida: Path) -> None:
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm:
        listas = ListasGravadas(
            arm.listas, vigente=lambda *_: None, contatos=lambda *_: None
        )
        [gravado] = listas.historico_de_bloqueios(WS)
        listas.desfazer(WS, gravado.bloqueio.bloqueio_id, autor="pessoa")


@pytest.mark.parametrize("bloqueio", BLOQUEIOS)
@pytest.mark.parametrize(
    ("criterio", "estado"),
    [(None, "actionable"), ("uf:qualquer", "pending"), ("uf:um_de:SP", "ineligible")],
    ids=["pronto", "pendente", "nao_elegivel"],
)
def test_bloqueio_posterior_a_avaliacao_marca_a_linha(
    criterio, estado, bloqueio, modelo, copia, tmp_path, monkeypatch
):
    def linha_de_gates():
        [lida] = dossie(tmp_path, monkeypatch, modelo.agora, modelo.c1)["gates"]
        return lida

    qualificar(copia, modelo.agora, modelo.alvo, criterio=criterio)
    antes = linha_de_gates()
    assert (antes["estado"], antes["bloqueio_ativo"]) == (estado, False)
    tipo, valor = BLOQUEIOS[bloqueio]
    bloquear(copia, tipo, valor(modelo), WS)
    marcada = linha_de_gates()
    assert marcada["bloqueio_ativo"] is True
    assert marcada["gates"] == antes["gates"]
    desfazer(copia)
    livre = linha_de_gates()
    assert livre["bloqueio_ativo"] is False
    assert livre["gates"] == antes["gates"]


@pytest.mark.parametrize(
    "bloqueado", [TELEFONE, "(11) 5555-0777"], ids=["original", "vigente"]
)
def test_bloqueio_vale_pelo_valor_original_e_pelo_vigente(
    bloqueado, modelo, copia, tmp_path, monkeypatch
):
    qualificar(copia, modelo.agora, modelo.alvo)
    with ArmazenamentoSqlite.abrir(pasta_do_banco(copia)) as arm:
        [(claim_id,)] = arm.tx.execute(
            "SELECT claim_id FROM claim"
            " WHERE workspace_id = ? AND alvo_id = ? AND campo = 'telefone'",
            (WS, modelo.alvo.id),
        )
        ServicoEvidencias(
            arm.evidencias,
            arm.observacoes,
            fonte_restrita=lambda _: False,
            agora=lambda: modelo.agora,
        ).registrar_revisao(
            WS,
            claim_id,
            revisor="pessoa",
            motivo="teste",
            valor_corrigido="(11) 5555-0777",
        )
    [antes] = dossie(tmp_path, monkeypatch, modelo.agora, modelo.c1)["gates"]
    assert antes["bloqueio_ativo"] is False
    bloquear(copia, TipoDeBloqueio.TELEFONE, bloqueado, WS)
    [marcada] = dossie(tmp_path, monkeypatch, modelo.agora, modelo.c1)["gates"]
    assert marcada["bloqueio_ativo"] is True


def test_bloqueio_no_dominio_do_site_lido_que_nenhuma_afirmacao_cita(
    modelo, copia, tmp_path, monkeypatch
):
    qualificar(copia, modelo.agora, modelo.alvo)
    with sql(copia) as db:
        ocorrencia(db, "o-net", "leitura-x", dominio="example.net")
        snapshot(db, "s-net", "o-net")
        db.execute(
            "UPDATE work_item SET resultado_parcial = json_insert("
            "resultado_parcial, '$.conteudo.snapshot_ids[#]', 's-net')"
            " WHERE workspace_id = ? AND acao = 'preparar_analise'"
            " AND json_extract(resultado_parcial, '$.conteudo.resolucao.alvo[1]') = ?",
            (WS, modelo.alvo.id),
        )
    [antes] = dossie(tmp_path, monkeypatch, modelo.agora, modelo.c1)["gates"]
    assert antes["bloqueio_ativo"] is False
    bloquear(copia, TipoDeBloqueio.DOMINIO, "example.net", WS)
    [marcada] = dossie(tmp_path, monkeypatch, modelo.agora, modelo.c1)["gates"]
    assert marcada["bloqueio_ativo"] is True


def test_bloqueio_no_dominio_gravado_da_empresa_fora_do_site_lido(
    modelo, copia, tmp_path, monkeypatch
):
    qualificar(copia, modelo.agora, modelo.alvo)
    d = Dossie(copia, ws=WS, prefixo="g")
    try:
        recurso = d.empresas.registrar_recurso(WS, "dominio", "example.org").entidade
        origem = d.observacoes.registrar_ocorrencia(
            WS,
            recurso,
            fonte="site",
            referencia_de_origem="https://example.org/",
            execucao=modelo.run,
            politica_fonte=POLITICA,
        ).entidade
        foto = d.observacoes.registrar_snapshot(
            WS, origem, b"<p>agenda</p>", capturado_em=AGORA
        ).entidade
        d.observacoes.registrar_observacao(
            WS,
            snapshot=foto,
            ocorrencia=origem,
            recurso=recurso,
            campo="agenda",
            valor="sem agenda",
            versao_extracao="1",
            lido_em=AGORA,
            alvo=Alvo("company", modelo.c1),
        )
    finally:
        d.fechar()
    [antes] = dossie(tmp_path, monkeypatch, modelo.agora, modelo.c1)["gates"]
    assert antes["bloqueio_ativo"] is False
    bloquear(copia, TipoDeBloqueio.DOMINIO, "example.org", WS)
    [marcada] = dossie(tmp_path, monkeypatch, modelo.agora, modelo.c1)["gates"]
    assert marcada["bloqueio_ativo"] is True


def test_contato_ilegivel_nao_conta_no_bloqueio_ativo_e_nao_vaza(
    modelo, copia, tmp_path, monkeypatch, caplog
):
    qualificar(copia, modelo.agora, modelo.alvo)
    d = Dossie(copia, ws=WS, prefixo="i")
    try:
        d.afirmar(
            modelo.c1,
            "telefone",
            "ligar no ramal sete",
            run=modelo.run,
            alvo=modelo.alvo,
            ha_dias=19,
        )
    finally:
        d.fechar()
    bloquear(copia, TipoDeBloqueio.TELEFONE, "(11) 5555-0999", WS)
    caplog.set_level(logging.DEBUG)
    [antes] = dossie(tmp_path, monkeypatch, modelo.agora, modelo.c1)["gates"]
    assert antes["bloqueio_ativo"] is False

    bloquear(copia, TipoDeBloqueio.TELEFONE, TELEFONE, WS)
    bloquear(copia, TipoDeBloqueio.EMAIL, EMAIL, WS)
    with sql(copia) as db:
        eventos = db.execute("SELECT * FROM run_event ORDER BY rowid").fetchall()
    corpo = dossie(tmp_path, monkeypatch, modelo.agora, modelo.c1)
    [marcada] = corpo["gates"]
    assert marcada["bloqueio_ativo"] is True
    with sql(copia) as db:
        assert (
            db.execute("SELECT * FROM run_event ORDER BY rowid").fetchall() == eventos
        )
    # Uma leitura que quebra depois de passar pelos contatos também não os leva (#499).
    with sql(copia) as db:
        db.execute("DROP TABLE grafo_descarte")
    with cliente(tmp_path, monkeypatch, WS, modelo.agora) as api:
        falha = api.get(f"/api/empresas/{modelo.c1}/dossie")
    assert falha.status_code == 500, falha.text
    assert falha.json()["detail"]["codigo"] == "leitura_falhou"
    for valor in ("5555-0101", "55550101", EMAIL, "ramal sete"):
        assert valor not in caplog.text
        assert valor not in json.dumps(corpo, ensure_ascii=False)
        assert valor not in falha.text
        assert valor not in str(eventos)


def test_cada_linha_traz_os_gates_dela_e_so_a_unidade_bloqueada_fica_marcada(
    modelo, copia, tmp_path, monkeypatch
):
    with ArmazenamentoSqlite.abrir(pasta_do_banco(copia)) as arm:
        ServicoEmpresas(
            arm.empresas, agora=lambda: modelo.agora, novo_id=lambda: "unidade-2"
        ).registrar_estabelecimento(WS, modelo.c1, establishment_id="unidade-2")
    outra = Alvo("establishment", "unidade-2")
    d = Dossie(copia, ws=WS, prefixo="u")
    try:
        d.afirmar(
            modelo.c1,
            "telefone",
            "(21) 5555-0102",
            run=modelo.run,
            alvo=outra,
            ha_dias=19,
        )
    finally:
        d.fechar()
    with sql(copia) as db:
        db.execute(
            "INSERT INTO work_item (workspace_id, work_item_id, investigation_run_id,"
            " acao, recurso, escopo, estado, tentativas, limite_tentativas,"
            " resultado_parcial, criado_em, atualizado_em)"
            " SELECT workspace_id, 'w-unidade-2', investigation_run_id, acao,"
            " 'unidade-2', escopo, estado, tentativas, limite_tentativas,"
            " json_set(resultado_parcial, '$.conteudo.resolucao.alvo[1]', 'unidade-2'),"
            " criado_em, atualizado_em FROM work_item"
            " WHERE workspace_id = ? AND acao = 'preparar_analise'"
            " AND json_extract(resultado_parcial, '$.conteudo.resolucao.alvo[1]') = ?"
            " ORDER BY rowid DESC LIMIT 1",
            (WS, modelo.alvo.id),
        )
    ofertas = (*OFERTAS, OFERTA_2)
    lidas = qualificar(copia, modelo.agora, modelo.alvo, outra, ofertas=ofertas)
    assert len(lidas) == 4
    bloquear(copia, TipoDeBloqueio.TELEFONE, "(21) 5555-0102", WS)
    corpo = dossie(tmp_path, monkeypatch, modelo.agora, modelo.c1, ofertas=ofertas)
    linhas = {(g["establishment_id"], g["oferta_id"]): g for g in corpo["gates"]}
    assert {chave: g["bloqueio_ativo"] for chave, g in linhas.items()} == {
        (modelo.alvo.id, "oferta"): False,
        (modelo.alvo.id, "oferta-2"): False,
        ("unidade-2", "oferta"): True,
        ("unidade-2", "oferta-2"): True,
    }
    assert {chave: g["gates"] for chave, g in linhas.items()} == {
        chave: lida["gates"] for chave, lida in lidas.items()
    }
