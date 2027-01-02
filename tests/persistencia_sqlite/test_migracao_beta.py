"""Migração dos JSON e Lotes para o banco (#104): dry-run, carga, idempotência e rollback.

Só dados sintéticos (`saida_sintetica`). Critérios de aceite da issue e o teste que prova cada um:

1. Dry-run, contagens e rollback: `test_dry_run_conta_por_origem_layout_e_motivo_sem_escrever_nada`,
   `test_migra_com_as_mesmas_contagens_do_dry_run_e_idempotente` e
   `test_rollback_devolve_a_pasta_ao_estado_anterior`.
2. Importação repetida idempotente: `test_migra_com_as_mesmas_contagens_do_dry_run_e_idempotente`
   (segunda migração, 0 linhas novas). Falha no meio da carga, rodada nova do mesmo Lead, atribuição do
   contato, inventário de markdown e confinamento dos caminhos: `test_migracao_beta_correcoes.py`.
3. IDs e rotas preservados:
   `test_rotas_respondem_igual_antes_e_depois_e_cada_id_resolve_na_correspondencia`.
4. Histórico e dados antigos preservados: `test_registro_legado_lotes_e_ofertas_sao_copias_fieis` e
   `test_observacoes_que_ja_existiam_no_banco_continuam_intactas`.
"""

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from raio_x.arquivos import gravar_json_resultado
from raio_x import empresas
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.erros import ErroBackup
from raio_x.migracao_beta import (
    POLITICA_FONTE,
    WORKSPACE_BETA,
    MigracaoFalhou,
    MigracaoRecusada,
    dry_run,
    migrar,
    reverter,
)
from raio_x.observacoes import ServicoObservacoes
from raio_x.portfolio import Portfolio
from raio_x.web import dados as web_dados
from saida_sintetica import (
    CONTAGENS_PREVISTAS,
    ID_CONSULTA,
    MD_FORA,
    NAO_MIGRA_PREVISTO,
    construir_saida,
    escrever_json,
    registro_direto,
    sufixos_da_saida_sintetica,
)


def arvore(pasta: Path, *, sem_banco: bool = False) -> dict[str, str]:
    """Todo arquivo e pasta de `pasta` com o SHA-256 dos bytes (pastas: marcador)."""
    itens: dict[str, str] = {}
    for caminho in sorted(pasta.rglob("*")):
        rel = caminho.relative_to(pasta).as_posix()
        if sem_banco and (rel == "banco" or rel.startswith("banco/")):
            continue
        itens[rel] = (
            "<pasta>"
            if caminho.is_dir()
            else hashlib.sha256(caminho.read_bytes()).hexdigest()
        )
    return itens


@pytest.fixture
def s(tmp_path, monkeypatch):
    monkeypatch.setattr(empresas, "_sufixos_publicos", sufixos_da_saida_sintetica)
    return construir_saida(tmp_path)


def _banco(saida: Path) -> closing[sqlite3.Connection]:
    """Conexão de leitura que fecha ao sair do `with` (o `with` da conexão só confirma)."""
    conexao = sqlite3.connect(pasta_do_banco(saida) / "sift.sqlite3")
    conexao.row_factory = sqlite3.Row
    return closing(conexao)


# ------------------------------------------------------------------ dry-run
def test_dry_run_conta_por_origem_layout_e_motivo_sem_escrever_nada(s):
    antes = arvore(s.pasta)
    relatorio = dry_run(s.pasta)
    assert arvore(s.pasta) == antes  # byte a byte, sem banco/ nem temporário
    assert not (s.pasta / "banco").exists()
    assert relatorio.contagens == CONTAGENS_PREVISTAS
    assert relatorio.nao_migra == NAO_MIGRA_PREVISTO
    assert relatorio.leads_por_origem == {"lote": 5, "consulta": 1, "raiz": 4}
    assert relatorio.leads_por_lote == {s.lote_a: 3, s.lote_b: 2}
    assert relatorio.markdown_por_layout == {"md": 6, "direto": 1}
    assert relatorio.leads_sem_rodada == 2
    assert relatorio.pastas_de_lote_fora_do_historico == 0


def test_dry_run_numa_saida_vazia_nao_cria_portfolio_nem_pastas(tmp_path):
    saida = tmp_path / "saida"
    saida.mkdir()
    relatorio = dry_run(saida)
    assert list(saida.iterdir()) == []  # nem workspace/portfolio.json nem lotes/
    assert set(relatorio.contagens.values()) == {0}
    assert relatorio.nao_migra == {}


def test_dry_run_texto_traz_as_contagens_e_o_que_nao_migra(s):
    texto = dry_run(s.pasta).como_texto()
    assert "leads: 10" in texto and "snapshots: 7" in texto
    assert "markdown_ausente" in texto and "evidencia_tipo_invalido" in texto


# ------------------------------------------------------------------ carga
def test_migra_com_as_mesmas_contagens_do_dry_run_e_idempotente(s, tmp_path):
    previsto = dry_run(s.pasta)
    resultado = migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
    assert resultado.plano == previsto
    assert resultado.criados == CONTAGENS_PREVISTAS
    assert (
        resultado.no_banco == CONTAGENS_PREVISTAS
    )  # as mesmas contagens, agora do banco
    assert resultado.existentes == {k: 0 for k in CONTAGENS_PREVISTAS}

    with _banco(s.pasta) as bd:
        linhas = {
            t: bd.execute(f"SELECT count(*) FROM {t}").fetchone()[0]  # noqa: S608 — nomes fixos.
            for t in ("company", "migracao_lead", "investigation_run", "registro_legado",
                      "snapshot", "evidence", "field_observation", "resource_identity",
                      "source_occurrence", "lote_legado", "oferta")
        }  # fmt: skip
    segunda = migrar(s.pasta, backup=tmp_path / "b1.tar.gz")
    assert segunda.criados == {k: 0 for k in CONTAGENS_PREVISTAS}  # 0 linhas novas
    assert segunda.existentes == CONTAGENS_PREVISTAS
    assert segunda.no_banco == CONTAGENS_PREVISTAS
    with _banco(s.pasta) as bd:
        depois = {
            t: bd.execute(f"SELECT count(*) FROM {t}").fetchone()[0]  # noqa: S608
            for t in linhas
        }
    assert depois == linhas


def test_migrar_nao_altera_a_pasta_de_origem(s, tmp_path):
    antes = arvore(s.pasta)
    migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
    depois = arvore(s.pasta)
    assert {k: v for k, v in depois.items() if not k.startswith("banco")} == antes
    assert set(depois) - set(antes) <= {
        "banco",
        "banco/sift.sqlite3",
        "banco/sift.sqlite3-wal",
        "banco/sift.sqlite3-shm",
        "banco/snapshots.sqlite3",
        "banco/snapshots.sqlite3-wal",
        "banco/snapshots.sqlite3-shm",
    }


def test_rollback_devolve_a_pasta_ao_estado_anterior(s, tmp_path):
    antes = arvore(s.pasta)
    backup = tmp_path / "b0.tar.gz"
    migrar(s.pasta, backup=backup)
    assert arvore(s.pasta) != antes  # a migração criou o banco
    reverter(s.pasta, backup)
    assert arvore(s.pasta) == antes  # pasta igual, byte a byte, sem banco/
    assert not (s.pasta / "banco").exists()
    guardadas = list(tmp_path.glob("saida.anterior-*"))
    assert len(guardadas) == 1  # o estado migrado fica guardado, nada é apagado
    assert (guardadas[0] / "banco" / "sift.sqlite3").is_file()


def test_rollback_exige_backup_existente_e_nao_mexe_na_pasta(s, tmp_path):
    antes = arvore(s.pasta)
    with pytest.raises(ErroBackup):
        reverter(s.pasta, tmp_path / "nao-existe.tar.gz")
    assert arvore(s.pasta) == antes


def test_falha_no_meio_da_carga_preserva_o_backup_e_o_rollback_restaura(
    s, tmp_path, monkeypatch
):
    antes = arvore(s.pasta)
    chamadas = {"n": 0}
    real = ServicoObservacoes.registrar_snapshot

    def falha_no_terceiro(self, *args, **kwargs):
        chamadas["n"] += 1
        if chamadas["n"] == 3:
            raise RuntimeError("falha injetada")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(ServicoObservacoes, "registrar_snapshot", falha_no_terceiro)
    backup = tmp_path / "b0.tar.gz"
    with pytest.raises(MigracaoFalhou) as erro:
        migrar(s.pasta, backup=backup)
    assert backup.is_file()  # o ponto de retorno existe
    assert "reverter" in str(erro.value) and str(backup) in str(erro.value)
    assert "falha injetada" not in str(
        erro.value
    )  # a causa fica encadeada, não na mensagem
    assert isinstance(erro.value.__cause__, RuntimeError)
    reverter(s.pasta, backup)
    assert arvore(s.pasta) == antes


# ------------------------------------------------------------------ recusas antes do efeito
def _futura(pasta: Path) -> None:
    escrever_json(pasta, {"versao_esquema": 99, "dados": []})


def _duplicado(saida: Path) -> None:
    gravar_json_resultado(
        saida / "resultado.json",
        [
            registro_direto("1", "https://loja-a.example.com/", "md/001.md"),
            registro_direto(1, "https://loja-b.example.com/", "md/001.md"),
        ],
    )


def _sem_id(saida: Path) -> None:
    gravar_json_resultado(
        saida / "resultado.json", [{"url_bruta": "https://loja-a.example.com/"}]
    )


def _nao_lista(saida: Path) -> None:
    escrever_json(saida / "resultado.json", {"versao_esquema": 2, "dados": {"id": "1"}})


def _historico_corrompido(saida: Path) -> None:
    (saida / "lotes" / "historico.json").write_text("{nao e json", encoding="utf-8")


def _portfolio_futuro(saida: Path) -> None:
    escrever_json(
        saida / "workspace" / "portfolio.json", {"versao_esquema": 99, "ofertas": []}
    )


def _resultado_de_lote_futuro(saida: Path) -> None:
    lote = next((saida / "lotes").glob("L*"))
    _futura(lote / "resultado.json")


@pytest.mark.parametrize(
    ("preparar", "motivo"),
    [
        (lambda p: _futura(p / "resultado.json"), "resultado.json"),
        (_resultado_de_lote_futuro, "resultado.json"),
        (_duplicado, "repetido"),
        (_sem_id, "sem id"),
        (_nao_lista, "resultado.json"),
        (_historico_corrompido, "histórico"),
        (_portfolio_futuro, "portfolio.json"),
    ],
    ids=[
        "raiz-futura",
        "lote-futuro",
        "id-repetido",
        "sem-id",
        "nao-lista",
        "historico",
        "portfolio",
    ],
)
def test_recusa_antes_de_qualquer_escrita_com_o_motivo(s, tmp_path, preparar, motivo):
    preparar(s.pasta)
    antes = arvore(s.pasta)
    backup = tmp_path / "b0.tar.gz"
    for chamada in (lambda: dry_run(s.pasta), lambda: migrar(s.pasta, backup=backup)):
        with pytest.raises(MigracaoRecusada) as erro:
            chamada()
        assert motivo in str(erro.value)
        assert str(tmp_path) not in str(erro.value)  # sem caminho absoluto
    assert arvore(s.pasta) == antes  # nada foi alterado, nem banco/
    assert not backup.exists()  # nem backup: a recusa vem antes


def test_id_repetido_na_raiz_nomeia_a_origem_e_o_id(s):
    _duplicado(s.pasta)
    with pytest.raises(MigracaoRecusada) as erro:
        dry_run(s.pasta)
    assert "raiz" in str(erro.value) and "'1'" in str(erro.value)


@pytest.mark.parametrize("backup", ["dentro", "existente", "sem-sufixo"])
def test_backup_invalido_e_recusado_antes_de_escrever(s, tmp_path, backup):
    destino = {
        "dentro": s.pasta / "b0.tar.gz",
        "existente": tmp_path / "ja-existe.tar.gz",
        "sem-sufixo": tmp_path / "b0",
    }[backup]
    if backup == "existente":
        destino.write_bytes(b"outro backup, nao pode ser sobrescrito")
    antes = arvore(s.pasta)
    with pytest.raises(MigracaoRecusada):
        migrar(s.pasta, backup=destino)
    assert arvore(s.pasta) == antes
    if backup == "existente":
        assert destino.read_bytes() == b"outro backup, nao pode ser sobrescrito"


def test_saida_inexistente_e_recusada(tmp_path):
    with pytest.raises(MigracaoRecusada):
        dry_run(tmp_path / "nao-existe")


def test_registro_que_mudou_depois_da_migracao_e_recusado_sem_gravar(s, tmp_path):
    migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
    lote = s.pasta / "lotes" / s.lote_a / "resultado.json"
    dados = json.loads(lote.read_text(encoding="utf-8"))
    dados["dados"][0]["url_bruta"] = "https://loja-a.example.com/mudou"
    lote.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    antes = arvore(s.pasta, sem_banco=True)
    with _banco(s.pasta) as bd:
        linhas = bd.execute("SELECT count(*) FROM registro_legado").fetchone()[0]
    with pytest.raises(MigracaoRecusada) as erro:
        migrar(s.pasta, backup=tmp_path / "b1.tar.gz")
    assert "mudaram" in str(erro.value)
    assert arvore(s.pasta, sem_banco=True) == antes
    with _banco(s.pasta) as bd:
        assert (
            bd.execute("SELECT count(*) FROM registro_legado").fetchone()[0] == linhas
        )


# ------------------------------------------------------------------ oferta com o par antigo (#585)
def _migrar_com_copias_antigas(saida: Path, backup: Path) -> list[dict]:
    """Deixa o portfólio na versão 1 e o banco com as cópias do par `criterio_3`/`criterio_7`.

    A primeira oferta tem os dois textos iguais, que na leitura viram um critério só.
    """
    arquivo = saida / "workspace" / "portfolio.json"
    antigas = []
    for oferta in json.loads(arquivo.read_text(encoding="utf-8"))["ofertas"]:
        primeiro, segundo = oferta.pop("criterios")
        antigas.append(oferta | {"criterio_3": primeiro, "criterio_7": segundo})
    antigas[0]["criterio_7"] = antigas[0]["criterio_3"]
    escrever_json(arquivo, {"versao_esquema": 1, "ofertas": antigas})
    migrar(saida, backup=backup)
    with _banco(saida) as bd, bd:
        for oferta in antigas:
            bd.execute(
                "UPDATE oferta SET registro = ? WHERE oferta_id = ?",
                (json.dumps(oferta, ensure_ascii=False), oferta["id"]),
            )
    return antigas


def _copias_das_ofertas(saida: Path) -> dict[str, str]:
    with _banco(saida) as bd:
        return {
            r["oferta_id"]: r["registro"] for r in bd.execute("SELECT * FROM oferta")
        }


@pytest.mark.parametrize("versao_no_arquivo", [1, 2])
def test_oferta_guardada_com_o_par_antigo_nao_conta_como_mudanca(
    s, tmp_path, versao_no_arquivo
):
    antigas = _migrar_com_copias_antigas(s.pasta, tmp_path / "b0.tar.gz")
    arquivo = s.pasta / "workspace" / "portfolio.json"
    if versao_no_arquivo == 2:  # uma gravação qualquer depois da atualização
        portfolio = Portfolio(s.pasta)
        portfolio.atualizar(antigas[1]["id"], ativo=False)
        portfolio.atualizar(antigas[1]["id"], ativo=True)
    lido = arquivo.read_bytes()
    assert json.loads(lido)["versao_esquema"] == versao_no_arquivo
    copias = _copias_das_ofertas(s.pasta)

    segunda = migrar(s.pasta, backup=tmp_path / "b1.tar.gz")

    assert segunda.criados == {k: 0 for k in CONTAGENS_PREVISTAS}  # 0 linhas novas
    assert segunda.existentes == CONTAGENS_PREVISTAS
    assert _copias_das_ofertas(s.pasta) == copias  # a cópia guardada não é regravada
    assert arquivo.read_bytes() == lido


@pytest.mark.parametrize(
    "mudar",
    [
        lambda primeiro, segundo: [primeiro, "Critério sintético trocado."],
        lambda primeiro, segundo: [primeiro, segundo, "Terceiro critério sintético."],
        lambda primeiro, segundo: [segundo, primeiro],
    ],
    ids=["texto", "criterio-a-mais", "ordem"],
)
def test_oferta_com_o_par_antigo_que_mudou_de_verdade_continua_recusada(
    s, tmp_path, mudar
):
    antigas = _migrar_com_copias_antigas(s.pasta, tmp_path / "b0.tar.gz")
    oferta = antigas[1]
    Portfolio(s.pasta).atualizar(
        oferta["id"], criterios=mudar(oferta["criterio_3"], oferta["criterio_7"])
    )
    antes = arvore(s.pasta, sem_banco=True)
    copias = _copias_das_ofertas(s.pasta)

    with pytest.raises(MigracaoRecusada, match=f"oferta '{oferta['id']}'") as erro:
        migrar(s.pasta, backup=tmp_path / "b1.tar.gz")

    assert "mudaram na origem" in str(erro.value)
    assert "1 item(ns)" in str(erro.value)  # só a oferta alterada
    assert arvore(s.pasta, sem_banco=True) == antes
    assert _copias_das_ofertas(s.pasta) == copias


# ------------------------------------------------------------------ regras da #105
def test_leads_do_mesmo_dominio_nao_se_fundem_e_o_mesmo_id_nao_colide(s, tmp_path):
    migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
    with _banco(s.pasta) as bd:
        leads = bd.execute(
            "SELECT origem, id_legado, tipo_origem, lote_id, company_id, dominio_legado"
            " FROM migracao_lead ORDER BY origem, id_legado"
        ).fetchall()
        assert len(leads) == 10
        assert len({r["company_id"] for r in leads}) == 10  # uma Company por Lead
        assert bd.execute("SELECT count(*) FROM company").fetchone()[0] == 10
        por_dominio = {}
        for r in leads:
            por_dominio.setdefault(r["dominio_legado"], []).append(
                (r["origem"], r["id_legado"])
            )
        # loja-a: lote A/1, lote A/3 (www) e raiz/1; loja-e: raiz/2 e raiz/3 (layouts diferentes).
        assert len(por_dominio["loja-a.example.com"]) == 3
        assert len(por_dominio["loja-e.example.com"]) == 2
        # Uma só ResourceIdentity por domínio, compartilhada pelas ocorrências.
        recursos = bd.execute(
            "SELECT valor_canonico FROM resource_identity ORDER BY valor_canonico"
        ).fetchall()
        assert [r[0] for r in recursos] == sorted({r[0] for r in recursos})
        assert len(recursos) == CONTAGENS_PREVISTAS["recursos"]
        # O mesmo id ("1") existe em lote A, lote B e raiz sem colidir.
        com_id_1 = [
            (r["origem"], r["tipo_origem"]) for r in leads if r["id_legado"] == "1"
        ]
        assert sorted(t for _, t in com_id_1) == ["lote", "lote", "raiz"]
        # Nenhuma Establishment nem CNPJ foi inventado.
        assert bd.execute("SELECT count(*) FROM establishment").fetchone()[0] == 0
        assert (
            bd.execute(
                "SELECT count(*) FROM company WHERE cnpj_raiz IS NOT NULL"
            ).fetchone()[0]
            == 0
        )


def test_contato_migrado_fica_sem_empresa_e_com_os_tres_vinculos_de_origem(s, tmp_path):
    migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
    with _banco(s.pasta) as bd:
        observacoes = bd.execute("SELECT * FROM field_observation").fetchall()
        assert len(observacoes) == CONTAGENS_PREVISTAS["observacoes"]
        assert {(o["alvo_tipo"], o["alvo_id"]) for o in observacoes} == {(None, None)}
        assert {o["campo"] for o in observacoes} == {"telefone", "email"}
        assert {o["politica_fonte"] for o in observacoes} == {POLITICA_FONTE}
        # Snapshot, ocorrência e recurso de origem sempre presentes e coerentes (chave composta).
        sem_vinculo = bd.execute(
            "SELECT count(*) FROM field_observation f LEFT JOIN snapshot s"
            " ON s.workspace_id = f.workspace_id AND s.snapshot_id = f.snapshot_id"
            " AND s.occurrence_id = f.occurrence_id WHERE s.snapshot_id IS NULL"
        ).fetchone()[0]
        assert sem_vinculo == 0
        valores = {(o["campo"], o["valor"]) for o in observacoes}
        assert ("telefone", "(11) 91234-5678") in valores
        assert (
            "email",
            "loja@loja.example",
        ) in valores  # extraído do markdown do lead A/3
        assert (
            "telefone",
            "(31) 98888-7777",
        ) not in valores  # lead B/2 não tem Snapshot


def test_evidence_so_com_snapshot_tipo_valido_e_trecho_literal(s, tmp_path):
    migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
    with _banco(s.pasta) as bd:
        linhas = bd.execute(
            "SELECT e.trecho, e.tipo, e.url_origem, e.coletado_em, o.referencia_de_origem"
            " FROM evidence e JOIN snapshot s ON s.snapshot_id = e.snapshot_id"
            " JOIN source_occurrence o ON o.occurrence_id = s.occurrence_id ORDER BY 1"
        ).fetchall()
    assert [(r["trecho"], r["tipo"]) for r in linhas] == [
        ("Camiseta Exemplo", "observado"),
        ("Garantia de 30 dias", "observado"),
        ("Ofertas da semana", "observado"),
        ("R$ 59,90", "observado"),
        ("frete grátis", "estimado"),
    ]
    por_trecho = {r["trecho"]: r for r in linhas}
    assert por_trecho["R$ 59,90"]["url_origem"] == "https://loja-a.example.com/"
    assert por_trecho["R$ 59,90"]["coletado_em"] == "2026-12-01T10:05:00+00:00"
    assert por_trecho["R$ 59,90"]["referencia_de_origem"] == f"{s.lote_a}/1"


def test_snapshot_guarda_os_bytes_do_markdown_e_o_hash_confere(s, tmp_path):
    migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
    original = (s.pasta / "lotes" / s.lote_a / "md" / "001.md").read_bytes()
    with ArmazenamentoSqlite.abrir(pasta_do_banco(s.pasta)) as arm:
        linha = arm.tx.execute(
            "SELECT s.snapshot_id, s.sha256, s.capturado_em FROM snapshot s"
            " JOIN source_occurrence o ON o.occurrence_id = s.occurrence_id"
            " WHERE o.referencia_de_origem = ?",
            (f"{s.lote_a}/1",),
        ).fetchone()
        servico = ServicoObservacoes(arm.observacoes)
        assert servico.ler_conteudo(WORKSPACE_BETA, linha[0]) == original
    assert linha[1] == hashlib.sha256(original).hexdigest()
    assert linha[2] == "2026-12-01T10:05:00+00:00"


def test_markdown_fora_da_pasta_nao_e_lido(s, tmp_path):
    migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
    with ArmazenamentoSqlite.abrir(pasta_do_banco(s.pasta)) as arm:
        conteudos = arm.snap.execute("SELECT dados FROM conteudo").fetchall()
        import zlib

        textos = [zlib.decompress(c[0]).decode("utf-8") for c in conteudos]
        assert MD_FORA not in textos
        assert (
            arm.tx.execute(
                "SELECT count(*) FROM source_occurrence WHERE referencia_de_origem = 'raiz/4'"
            ).fetchone()[0]
            == 1  # a ocorrência existe; só não há Snapshot
        )
        assert (
            arm.tx.execute(
                "SELECT count(*) FROM snapshot s JOIN source_occurrence o"
                " ON o.occurrence_id = s.occurrence_id WHERE o.referencia_de_origem = 'raiz/4'"
            ).fetchone()[0]
            == 0
        )


def test_execucao_avulsa_por_origem_id_e_rodada_com_rodada_nula_na_coleta_direta(
    s, tmp_path
):
    migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
    with _banco(s.pasta) as bd:
        execucoes = {
            (r["origem"], r["id_legado"]): (
                r["rodada_id"],
                r["iniciada_em"],
                r["versao_codigo"],
            )
            for r in bd.execute("SELECT * FROM investigation_run")
        }
    assert len(execucoes) == 10
    assert execucoes[(s.lote_a, "1")][0] == "rodada-aaaa"
    assert (
        execucoes[(s.lote_a, "1")][0] == execucoes[(s.lote_a, "3")][0]
    )  # a mesma rodada
    assert execucoes[("raiz", "3")] == (None, None, None)  # coleta direta, sem carimbo
    assert execucoes[("raiz", "4")][0] is None
    assert execucoes[("raiz", "1")][0] == "rodada-bbbb"


# ------------------------------------------------------------------ histórico preservado
def test_registro_legado_lotes_e_ofertas_sao_copias_fieis(s, tmp_path):
    migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
    with _banco(s.pasta) as bd:
        registros = {
            (r["origem"], r["id_legado"]): r
            for r in bd.execute("SELECT * FROM registro_legado")
        }
        lotes = {r["lote_id"]: r for r in bd.execute("SELECT * FROM lote_legado")}
        ofertas = [
            json.loads(r["registro"])
            for r in bd.execute("SELECT * FROM oferta ORDER BY rowid")
        ]
    # Registro: o JSON de cada resultado.json, inteiro (análise, fit, liberação, dimensões).
    for origem, pasta in (
        (s.lote_a, s.pasta / "lotes" / s.lote_a),
        (s.lote_b, s.pasta / "lotes" / s.lote_b),
        (ID_CONSULTA, s.pasta / "consultas" / ID_CONSULTA),
        ("raiz", s.pasta),
    ):
        originais = web_dados.ler_resultado(pasta)
        assert originais
        for original in originais:
            linha = registros[(origem, str(original["id"]))]
            assert json.loads(linha["registro"]) == original
            assert (
                linha["sha256"]
                == hashlib.sha256(linha["registro"].encode("utf-8")).hexdigest()
            )
    a1 = json.loads(registros[(s.lote_a, "1")]["registro"])
    assert a1["fit"][0]["nota"] == 7 and a1["analise"]["tipo_negocio"] == "ecommerce"
    assert (
        a1["verificacao"]["dimensoes"]["comercial"]["evidencias"][3]["tipo"]
        == "inferido"
    )
    # Lotes: o registro de lotes/historico.json e o lote ativo.
    historico = json.loads(
        (s.pasta / "lotes" / "historico.json").read_text(encoding="utf-8")
    )
    assert {k: json.loads(v["registro"]) for k, v in lotes.items()} == {
        lote["lote_id"]: lote for lote in historico["lotes"]
    }
    assert {k: v["ativo"] for k, v in lotes.items()} == {s.lote_a: 1, s.lote_b: 0}
    assert historico["ativo"] == s.lote_a
    # Ofertas: o id atual vira oferta_id, com o registro inteiro.
    portfolio = json.loads(
        (s.pasta / "workspace" / "portfolio.json").read_text(encoding="utf-8")
    )
    assert ofertas == portfolio["ofertas"]
    with _banco(s.pasta) as bd:
        ids = [r[0] for r in bd.execute("SELECT oferta_id FROM oferta ORDER BY rowid")]
    assert ids == [o["id"] for o in portfolio["ofertas"]]


def test_observacoes_que_ja_existiam_no_banco_continuam_intactas(s, tmp_path):
    from datetime import UTC, datetime

    from raio_x.empresas import ServicoEmpresas

    with ArmazenamentoSqlite.abrir(pasta_do_banco(s.pasta)) as arm:
        empresas = ServicoEmpresas(arm.empresas)
        observacoes = ServicoObservacoes(arm.observacoes)
        recurso = empresas.registrar_recurso(
            WORKSPACE_BETA, "dominio", "antiga.example.org"
        ).entidade
        ocorrencia = observacoes.registrar_ocorrencia(
            WORKSPACE_BETA, recurso, fonte="https://antiga.example.org/",
            referencia_de_origem="manual/1", execucao="manual", politica_fonte="manual",
        ).entidade  # fmt: skip
        snapshot = observacoes.registrar_snapshot(
            WORKSPACE_BETA, ocorrencia, b"pagina antiga de exemplo",
            capturado_em=datetime(2026, 11, 1, tzinfo=UTC),
        ).entidade  # fmt: skip
        antiga = observacoes.registrar_observacao(
            WORKSPACE_BETA, snapshot=snapshot, ocorrencia=ocorrencia, recurso=recurso,
            campo="email", valor="antiga@antiga.example.org", versao_extracao="manual",
            lido_em=datetime(2026, 11, 1, tzinfo=UTC),
        ).entidade  # fmt: skip
    migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
    with ArmazenamentoSqlite.abrir(pasta_do_banco(s.pasta)) as arm:
        lida = ServicoObservacoes(arm.observacoes).obter_observacao(
            WORKSPACE_BETA, antiga.observation_id
        )
        assert lida == antiga
        total = arm.tx.execute("SELECT count(*) FROM field_observation").fetchone()[0]
    assert total == CONTAGENS_PREVISTAS["observacoes"] + 1


# ------------------------------------------------------------------ IDs e rotas preservados
def _respostas(cliente, rotas: list[str]) -> dict[str, tuple[int, str]]:
    corpos = {}
    for rota in rotas:
        r = cliente.get(rota)
        corpos[rota] = (r.status_code, r.text)
    return corpos


@pytest.mark.parametrize(
    "com_lotes", [True, False], ids=["com-lotes", "sem-historico-so-raiz"]
)
def test_rotas_respondem_igual_antes_e_depois_e_cada_id_resolve_na_correspondencia(
    tmp_path, com_lotes
):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from raio_x.web.app import criar_app

    s = construir_saida(tmp_path, com_lotes=com_lotes)
    sufixos = [""] + (
        [f"?lote_id={s.lote_a}", f"?lote_id={s.lote_b}"] if com_lotes else []
    )
    rotas = ["/api/lotes", "/api/portfolio", "/api/produtos", f"/api/lojas/{ID_CONSULTA}",
             f"/api/lojas/{ID_CONSULTA}/markdown", "/api/lojas/inexistente"]  # fmt: skip
    for sufixo in sufixos:
        rotas += [f"/api/fila{sufixo}", f"/api/fit{sufixo}"]
        rotas.append(f"/api/fila/exportar.csv{sufixo}")
        for id_ in ("1", "2", "3", "4"):
            rotas += [f"/api/lojas/{id_}{sufixo}", f"/api/lojas/{id_}/markdown{sufixo}"]
    dist = tmp_path / "sem-dist"
    antes = _respostas(TestClient(criar_app(s.pasta, dist=dist)), rotas)
    assert any(codigo == 200 for codigo, _ in antes.values())

    migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
    depois = _respostas(TestClient(criar_app(s.pasta, dist=dist)), rotas)
    assert depois == antes  # mesmos ids, mesmas rotas, mesmos corpos e códigos

    # Todo id que a API serve resolve para uma Company na correspondência, pela mesma regra de `_achar`.
    with _banco(s.pasta) as bd:
        pares = {
            (r["origem"], r["id_legado"])
            for r in bd.execute("SELECT * FROM migracao_lead")
        }
    assert ("raiz", "1") in pares and (ID_CONSULTA, ID_CONSULTA) in pares
    if com_lotes:
        for lote in (s.lote_a, s.lote_b):
            ids = [
                x["id"]
                for x in json.loads(antes[f"/api/fila?lote_id={lote}"][1])["lojas"]
            ]
            assert ids and all((lote, i) in pares for i in ids)
    else:
        ids = [x["id"] for x in json.loads(antes["/api/fila"][1])["lojas"]]
        assert sorted(ids) == ["1", "2", "3", "4"]
        assert all(("raiz", i) in pares for i in ids)


def test_dominio_legado_e_o_que_a_rota_devolve(s, tmp_path):
    migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
    with _banco(s.pasta) as bd:
        gravados = {
            (r["origem"], r["id_legado"]): r["dominio_legado"]
            for r in bd.execute(
                "SELECT origem, id_legado, dominio_legado FROM migracao_lead"
            )
        }
    for origem, pasta in (
        (s.lote_a, s.pasta / "lotes" / s.lote_a),
        (s.lote_b, s.pasta / "lotes" / s.lote_b),
        (ID_CONSULTA, s.pasta / "consultas" / ID_CONSULTA),
        ("raiz", s.pasta),
    ):
        for registro in web_dados.ler_resultado(pasta):
            loja = web_dados.montar_loja(registro, pasta)
            assert gravados[(origem, loja["id"])] == loja["dominio"]


def test_migracao_nao_cria_o_portfolio_semente_numa_saida_sem_ele(tmp_path):
    saida = tmp_path / "saida"
    saida.mkdir()
    migrar(saida, backup=tmp_path / "b0.tar.gz")
    assert not (saida / "workspace").exists()
    with _banco(saida) as bd:
        assert bd.execute("SELECT count(*) FROM oferta").fetchone()[0] == 0


def test_issue_290_migracao_valida_porta_como_a_web(tmp_path):
    saida = tmp_path / "saida"
    saida.mkdir()
    casos = {
        "1": ("https://www.example.com:abc/", None),
        "2": ("https://www.example.com:65536/", None),
        "3": ("https://www.example.com:65535/", "example.com"),
        "4": ("www.example.com:443", "example.com"),
        "5": ("www.example.com:abc", None),
        "6": ("www.example.com:65536", None),
    }
    registros = [{"id": i, "url_bruta": url} for i, (url, _) in casos.items()]
    gravar_json_resultado(saida / "resultado.json", registros)
    migrar(saida, backup=tmp_path / "b0.tar.gz")
    with _banco(saida) as bd:
        gravados = dict(
            bd.execute("SELECT id_legado, dominio_legado FROM migracao_lead")
        )
    web = {r["id"]: web_dados.montar_loja(r, saida)["dominio"] for r in registros}
    assert gravados == web == {i: dominio for i, (_, dominio) in casos.items()}
