"""Migração dos JSON e Lotes (#104), segunda rodada: atomicidade, rodada nova, atribuição do contato,
inventário de markdown por layout e confinamento dos caminhos. Só dados sintéticos.

Achado do QA e o teste que o prova (cada um falha sem a correção):

1. Carga parcial depois de falha: `test_falha_na_carga_nao_deixa_linha_visivel_e_preserva_o_que_ja_existia`
   e `test_falha_ao_confirmar_desfaz_o_conteudo_dos_snapshots`.
2. Rodada nova do mesmo Lead: `test_rodada_nova_do_mesmo_lead_cria_outra_execucao_e_preserva_a_anterior`.
3. Atribuição inequívoca do contato: `test_contato_recebe_alvo_so_quando_o_trecho_resolve_uma_company`.
4. Markdown por layout: `test_markdown_por_layout_nao_depende_de_virar_snapshot`.
5. Confinamento dos caminhos: `test_link_simbolico_na_saida_e_recusado_antes_de_qualquer_leitura`.

Pontos do Revisor de IA, na mesma rodada:

6. A recusa por divergência não deixa efeito (sem backup, sem tocar o banco):
   `test_recusa_por_divergencia_nao_cria_backup_nem_toca_o_banco`.
7. O dry-run e o `migrar` não leem `workspace/config_ia.json`:
   `test_dry_run_e_migrar_nao_leem_o_config_ia`.
8. Duas execuções ao mesmo tempo: a trava de escrita do banco serializa a carga:
   `test_segunda_migracao_com_o_banco_travado_falha_sem_deixar_linha`.

Rodada 3 (QA e Revisor de IA sobre `a7e7b4c`):

10. A conferência que decide o sucesso roda antes da confirmação, e a mensagem de falha diz o
    estado verdadeiro do banco:
    `test_falha_ao_ler_as_contagens_desfaz_a_carga_e_a_mensagem_diz_isso` e
    `test_falha_depois_da_confirmacao_diz_que_a_carga_ficou_gravada`.
11. A recusa por divergência não tem efeito com commits no WAL:
    `test_recusa_com_commits_no_wal_nao_cria_backup_nem_toca_o_banco`.
12. O `lote_id` do histórico é validado antes de virar caminho:
    `test_lote_id_fora_do_formato_e_recusado_antes_de_ler_a_pasta`.

Rodada 4 (QA sobre `84d05e7`): um checkpoint entre a cópia do banco e a do `-wal` dá uma imagem
legível e antiga, que a leitura prévia não pode aceitar:
13. `test_checkpoint_entre_as_copias_nao_deixa_passar_a_imagem_antiga` (a cópia é repetida e a
    segunda sai coerente: recusa por divergência) e
    `test_banco_que_muda_durante_as_duas_copias_e_recusado_como_em_uso` (muda nas duas tentativas:
    recusa por banco em uso). Nos dois: nenhum backup e banco, `-wal` e `-shm` iguais.

Cópia fiel por rodada (`registro_legado` com `rodada_id` na chave, migração 0002):

9. Cada rodada do Lead tem a sua cópia, a anterior fica intacta, repetir é idempotente:
   `test_rodada_nova_do_mesmo_lead_cria_outra_execucao_e_preserva_a_anterior`; sem rodada guarda
   `''`: `test_registro_sem_rodada_guarda_a_copia_com_a_rodada_vazia`; mudar a mesma rodada, mesmo
   depois de outra rodada, é recusado: `test_mudar_a_mesma_rodada_continua_recusado` e
   `test_mudar_o_conteudo_de_qualquer_rodada_ja_migrada_e_recusado`.
"""

import hashlib
import json
import shutil
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest

from raio_x import empresas
from raio_x.arquivos import gravar_json_resultado, ler_json_resultado
from raio_x.db import sqlite as banco_sqlite
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.db.sqlite_migracao import MigracaoSqlite
from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.erros import BancoOcupado, ErroPersistencia
from raio_x.migracao_beta import (
    WORKSPACE_BETA,
    MigracaoFalhou,
    MigracaoRecusada,
    dry_run,
    migrar,
)
from raio_x.migracao_beta import leitura
from raio_x.observacoes import ServicoObservacoes
from saida_sintetica import (
    CONTAGENS_PREVISTAS,
    RODADA_A,
    construir_saida,
    evidencia,
    registro_verificado,
    sufixos_da_saida_sintetica,
    telefones,
)

TABELAS_DA_CARGA = (
    "company", "resource_identity", "source_occurrence", "snapshot", "field_observation",
    "evidence", "migracao_lead", "investigation_run", "registro_legado", "lote_legado",
    "oferta",
)  # fmt: skip


@pytest.fixture
def s(tmp_path, monkeypatch):
    monkeypatch.setattr(empresas, "_sufixos_publicos", sufixos_da_saida_sintetica)
    return construir_saida(tmp_path)


def _estado(saida: Path) -> dict[str, int]:
    """Linhas de cada tabela da carga e conteúdos de Snapshot, lidos por uma conexão à parte."""
    banco = pasta_do_banco(saida)
    with closing(sqlite3.connect(banco / "sift.sqlite3")) as tx:
        estado = {
            t: tx.execute(f"SELECT count(*) FROM {t}").fetchone()[0]  # noqa: S608 — nomes fixos.
            for t in TABELAS_DA_CARGA
        }
    with closing(sqlite3.connect(banco / "snapshots.sqlite3")) as snap:
        estado["conteudo"] = snap.execute("SELECT count(*) FROM conteudo").fetchone()[0]
    return estado


def _semear_o_que_ja_existia(saida: Path) -> None:
    """Uma Company, um Snapshot e seu conteúdo que já estavam no banco antes da migração."""
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm:
        empresas = ServicoEmpresas(arm.empresas)
        observacoes = ServicoObservacoes(arm.observacoes)
        empresas.registrar_company(WORKSPACE_BETA, "Empresa Anterior Exemplo")
        recurso = empresas.registrar_recurso(
            WORKSPACE_BETA, "dominio", "anterior.example.com"
        ).entidade
        ocorrencia = observacoes.registrar_ocorrencia(
            WORKSPACE_BETA,
            recurso,
            fonte="https://anterior.example.com/",
            referencia_de_origem="anterior/1",
            execucao="x",
            politica_fonte="manual",
        ).entidade
        observacoes.registrar_snapshot(
            WORKSPACE_BETA,
            ocorrencia,
            b"conteudo anterior",
            capturado_em=datetime(2026, 12, 1, tzinfo=UTC),
        )


# ------------------------------------------------------------------ 1. atomicidade
def test_falha_na_carga_nao_deixa_linha_visivel_e_preserva_o_que_ja_existia(
    s, tmp_path, monkeypatch
):
    _semear_o_que_ja_existia(s.pasta)
    antes = _estado(s.pasta)
    assert antes["company"] == 1 and antes["conteudo"] == 1
    visto_no_meio: list[dict[str, int]] = []
    chamadas = {"n": 0}
    real = ServicoObservacoes.registrar_snapshot

    def falha_no_terceiro(self, *args, **kwargs):
        chamadas["n"] += 1
        if chamadas["n"] == 3:
            visto_no_meio.append(_estado(s.pasta))  # outro leitor, no meio da carga
            raise RuntimeError("falha injetada")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(ServicoObservacoes, "registrar_snapshot", falha_no_terceiro)
    backup = tmp_path / "b0.tar.gz"
    with pytest.raises(MigracaoFalhou) as erro:
        migrar(s.pasta, backup=backup)
    assert visto_no_meio == [
        antes
    ]  # a carga em andamento não aparece para outro leitor
    assert (
        _estado(s.pasta) == antes
    )  # nem lotes, ofertas, Leads, nem conteúdo de Snapshot
    assert backup.is_file() and str(backup) in str(erro.value)

    monkeypatch.setattr(ServicoObservacoes, "registrar_snapshot", real)
    de_novo = migrar(s.pasta, backup=tmp_path / "b1.tar.gz")
    assert de_novo.criados == CONTAGENS_PREVISTAS  # nada ficou da tentativa anterior
    assert de_novo.existentes == dict.fromkeys(CONTAGENS_PREVISTAS, 0)
    assert de_novo.no_banco == CONTAGENS_PREVISTAS
    final = _estado(s.pasta)
    assert (
        final["company"] == 1 + CONTAGENS_PREVISTAS["leads"]
    )  # a anterior continua lá
    assert final["conteudo"] == 1 + CONTAGENS_PREVISTAS["snapshots"]


def test_falha_ao_confirmar_desfaz_o_conteudo_dos_snapshots(s, tmp_path, monkeypatch):
    """Os dois arquivos têm confirmações separadas: o conteúdo já confirmado é apagado se a
    referência não puder ser confirmada."""
    _semear_o_que_ja_existia(s.pasta)
    antes = _estado(s.pasta)

    def nao_confirma(self):
        raise ErroPersistencia("falha ao confirmar")

    monkeypatch.setattr(ArmazenamentoSqlite, "_confirmar_transacional", nao_confirma)
    with pytest.raises(MigracaoFalhou):
        migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
    assert _estado(s.pasta) == antes


# ------------------------------------------------------------------ 2. rodada nova
def _com_rodada_nova(saida: Path, rodada_id: str) -> None:
    """Troca só a rodada do Lead `1` da raiz, como uma nova execução do mesmo Lead."""
    arquivo = saida / "resultado.json"
    registros = ler_json_resultado(arquivo)
    for registro in registros:
        if str(registro["id"]) == "1":
            registro["rodada"]["rodada_id"] = rodada_id
    gravar_json_resultado(arquivo, registros)


def _execucoes(saida: Path, origem: str, id_legado: str) -> list[tuple[str, ...]]:
    with closing(sqlite3.connect(pasta_do_banco(saida) / "sift.sqlite3")) as tx:
        return [
            tuple(linha)
            for linha in tx.execute(
                "SELECT investigation_run_id, rodada_id, migrado_em FROM investigation_run"
                " WHERE origem = ? AND id_legado = ? ORDER BY rodada_id",
                (origem, id_legado),
            )
        ]


def _copias(saida: Path, origem: str, id_legado: str) -> list[tuple[str, str, str]]:
    """As cópias fiéis do Lead, uma por rodada: (rodada_id, registro, sha256)."""
    with closing(sqlite3.connect(pasta_do_banco(saida) / "sift.sqlite3")) as tx:
        return [
            tuple(linha)
            for linha in tx.execute(
                "SELECT rodada_id, registro, sha256 FROM registro_legado"
                " WHERE origem = ? AND id_legado = ? ORDER BY rodada_id",
                (origem, id_legado),
            )
        ]


def _registro_do_lead_1(saida: Path) -> dict:
    return next(
        r for r in ler_json_resultado(saida / "resultado.json") if str(r["id"]) == "1"
    )


def test_rodada_nova_do_mesmo_lead_cria_outra_execucao_e_preserva_a_anterior(
    s, tmp_path
):
    migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
    primeira = _execucoes(s.pasta, "raiz", "1")
    assert [x[1] for x in primeira] == ["rodada-bbbb"]
    copia_bbbb = _copias(s.pasta, "raiz", "1")
    assert [c[0] for c in copia_bbbb] == ["rodada-bbbb"]
    assert json.loads(copia_bbbb[0][1]) == _registro_do_lead_1(s.pasta)
    with closing(sqlite3.connect(pasta_do_banco(s.pasta) / "sift.sqlite3")) as tx:
        lead = tx.execute(
            "SELECT company_id FROM migracao_lead WHERE origem = 'raiz' AND id_legado = '1'"
        ).fetchone()

    _com_rodada_nova(s.pasta, "rodada-cccc")
    segunda = migrar(s.pasta, backup=tmp_path / "b1.tar.gz")
    assert segunda.criados["execucoes"] == 1 and segunda.criados["leads"] == 0
    assert segunda.criados["registros_legado"] == 1  # a cópia fiel da rodada nova
    duas = _execucoes(s.pasta, "raiz", "1")
    assert [x[1] for x in duas] == ["rodada-bbbb", "rodada-cccc"]
    assert duas[0] == primeira[0]  # a anterior ficou como estava
    copias = _copias(s.pasta, "raiz", "1")
    assert [c[0] for c in copias] == ["rodada-bbbb", "rodada-cccc"]
    assert copias[0] == copia_bbbb[0]  # a cópia da rodada anterior, intacta
    assert json.loads(copias[1][1]) == _registro_do_lead_1(s.pasta)  # a da nova, fiel
    assert copias[1][2] == hashlib.sha256(copias[1][1].encode("utf-8")).hexdigest()
    with closing(sqlite3.connect(pasta_do_banco(s.pasta) / "sift.sqlite3")) as tx:
        assert (
            tx.execute(
                "SELECT company_id FROM migracao_lead WHERE origem = 'raiz' AND id_legado = '1'"
            ).fetchone()
            == lead  # uma Company só
        )

    repetida = migrar(s.pasta, backup=tmp_path / "b2.tar.gz")  # a última, de novo
    assert repetida.criados == dict.fromkeys(CONTAGENS_PREVISTAS, 0)
    assert _execucoes(s.pasta, "raiz", "1") == duas
    assert _copias(s.pasta, "raiz", "1") == copias


def test_registro_sem_rodada_guarda_a_copia_com_a_rodada_vazia(s, tmp_path):
    esperado = dry_run(s.pasta).leads_sem_rodada
    assert esperado > 0
    migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
    with closing(sqlite3.connect(pasta_do_banco(s.pasta) / "sift.sqlite3")) as tx:
        assert (
            tx.execute(
                "SELECT count(*) FROM registro_legado WHERE rodada_id = ''"
            ).fetchone()[0]
            == esperado
        )
        assert (
            tx.execute(
                "SELECT count(*) FROM registro_legado WHERE rodada_id IS NULL"
            ).fetchone()[0]
            == 0
        )


def test_mudar_o_conteudo_de_qualquer_rodada_ja_migrada_e_recusado(s, tmp_path):
    """Com uma cópia por rodada, a mudança é detectada na última rodada e também numa anterior;
    antes, só a primeira rodada tinha cópia, e a mudança da segunda passava sem aviso."""
    migrar(s.pasta, backup=tmp_path / "b0.tar.gz")  # rodada-bbbb
    _com_rodada_nova(s.pasta, "rodada-cccc")
    migrar(s.pasta, backup=tmp_path / "b1.tar.gz")
    antes = _copias(s.pasta, "raiz", "1")
    assert [c[0] for c in antes] == ["rodada-bbbb", "rodada-cccc"]
    for rodada in ("rodada-cccc", "rodada-bbbb"):  # a última e uma anterior
        _com_rodada_nova(s.pasta, rodada)
        arquivo = s.pasta / "resultado.json"
        registros = ler_json_resultado(arquivo)
        for registro in registros:
            if str(registro["id"]) == "1":
                registro["analise"] = {"tipo_negocio": f"outro-{rodada}"}
        gravar_json_resultado(arquivo, registros)
        backup = tmp_path / f"{rodada}.tar.gz"
        with pytest.raises(MigracaoRecusada) as erro:
            migrar(s.pasta, backup=backup)
        assert "mudaram na origem" in str(erro.value)
        assert not backup.exists()
        assert _copias(s.pasta, "raiz", "1") == antes


def test_mudar_a_mesma_rodada_continua_recusado(s, tmp_path):
    migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
    arquivo = s.pasta / "resultado.json"
    registros = ler_json_resultado(arquivo)
    registros[0]["analise"] = {
        "tipo_negocio": "outro"
    }  # mesma rodada, conteúdo diferente
    gravar_json_resultado(arquivo, registros)
    with pytest.raises(MigracaoRecusada) as erro:
        migrar(s.pasta, backup=tmp_path / "b1.tar.gz")
    assert "mudaram" in str(erro.value)


# ------------------------------------------------------------------ 3. atribuição do contato
TRECHO_NORTE = "Empresa Exemplo Norte atende todo o país"
TRECHO_NORTE_E_SUL = "Empresa Exemplo Norte e Empresa Exemplo Sul atendem todo o país"


def _saida_de_um_lead(raiz: Path, trecho: str) -> Path:
    saida = raiz / "saida"
    (saida / "md").mkdir(parents=True)
    (saida / "md" / "001.md").write_text(
        f"# Loja de exemplo\n{trecho}.\nFale: (11) 90000-1111\n", encoding="utf-8"
    )
    registro = registro_verificado(
        "1",
        "https://loja-n.example.com/",
        "md/001.md",
        rodada=RODADA_A,
        evidencias=(evidencia("observado", trecho),),
        contatos=telefones("(11) 90000-1111"),
    )
    gravar_json_resultado(saida / "resultado.json", [registro])
    return saida


def _cadastrar(saida: Path, aliases: dict[str, list[str]]) -> dict[str, str]:
    """Companies do Workspace com seus Aliases (`{company: [alias, ...]}`); devolve os ids."""
    ids: dict[str, str] = {}
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm:
        empresas = ServicoEmpresas(arm.empresas)
        for nome, nomes in aliases.items():
            company = empresas.registrar_company(WORKSPACE_BETA, nome).entidade
            ids[nome] = company.company_id
            for alias in nomes:
                empresas.registrar_alias(
                    WORKSPACE_BETA, Alvo("company", company.company_id), alias, "teste"
                )
    return ids


def _alvos(saida: Path) -> list[tuple[str | None, str | None]]:
    with closing(sqlite3.connect(pasta_do_banco(saida) / "sift.sqlite3")) as tx:
        return [
            tuple(linha)
            for linha in tx.execute("SELECT alvo_tipo, alvo_id FROM field_observation")
        ]


@pytest.mark.parametrize(
    ("trecho", "aliases", "esperado"),
    [
        pytest.param(
            "A loja atende todo o país",
            {"X": ["Empresa Exemplo Norte"], "Y": ["Empresa Exemplo Sul"]},
            None,
            id="zero-companies",
        ),
        pytest.param(
            TRECHO_NORTE,
            {"X": ["Empresa Exemplo Norte"], "Y": ["Empresa Exemplo Sul"]},
            "X",
            id="uma-company",
        ),
        pytest.param(
            TRECHO_NORTE_E_SUL,
            {"X": ["Empresa Exemplo Norte"], "Y": ["Empresa Exemplo Sul"]},
            None,
            id="duas-companies-no-mesmo-trecho",
        ),
        pytest.param(
            TRECHO_NORTE,
            {"X": ["Empresa Exemplo Norte"], "Y": ["Empresa Exemplo Norte"]},
            None,
            id="o-mesmo-alias-em-duas-companies",
        ),
        pytest.param(
            "empresa exemplo acao atende todo o país",
            {"X": ["Empresa Exemplo Ação"], "Y": ["Empresa Exemplo Sul"]},
            "X",
            id="sem-acento-nem-caixa",
        ),
        pytest.param(
            "Nortelandia atende todo o país",
            {"X": ["Norte"], "Y": ["Empresa Exemplo Sul"]},
            None,
            id="alias-dentro-de-outra-palavra",
        ),
    ],
)
def test_contato_recebe_alvo_so_quando_o_trecho_resolve_uma_company(
    tmp_path, trecho, aliases, esperado
):
    saida = _saida_de_um_lead(tmp_path, trecho)
    ids = _cadastrar(saida, aliases)
    migrar(saida, backup=tmp_path / "b0.tar.gz")
    alvo = ("company", ids[esperado]) if esperado else (None, None)
    assert _alvos(saida) == [alvo]
    with closing(sqlite3.connect(pasta_do_banco(saida) / "sift.sqlite3")) as tx:
        origem = tx.execute(  # os três vínculos de origem ficam em todos os casos
            "SELECT count(*) FROM field_observation f JOIN snapshot s"
            " ON s.workspace_id = f.workspace_id AND s.snapshot_id = f.snapshot_id"
            " AND s.occurrence_id = f.occurrence_id JOIN resource_identity r"
            " ON r.workspace_id = f.workspace_id AND r.tipo = f.recurso_tipo"
            " AND r.valor_canonico = f.recurso_valor"
        ).fetchone()[0]
    assert origem == 1


def test_alias_cadastrado_depois_nao_muda_a_observacao_ja_gravada(tmp_path):
    saida = _saida_de_um_lead(tmp_path, TRECHO_NORTE)
    migrar(saida, backup=tmp_path / "b0.tar.gz")
    assert _alvos(saida) == [(None, None)]
    _cadastrar(saida, {"X": ["Empresa Exemplo Norte"]})
    de_novo = migrar(saida, backup=tmp_path / "b1.tar.gz")
    assert de_novo.criados == dict.fromkeys(CONTAGENS_PREVISTAS, 0)
    assert _alvos(saida) == [
        (None, None)
    ]  # atribuir depois é outra observação, não esta


# ------------------------------------------------------------------ 4. markdown por layout
def _sem_data_de_captura(saida: Path, lote_id: str) -> None:
    arquivo = saida / "lotes" / lote_id / "resultado.json"
    registros = ler_json_resultado(arquivo)
    for registro in registros:
        if str(registro["id"]) == "1":
            registro["coleta"].pop("coletado_em")
    gravar_json_resultado(arquivo, registros)


def test_markdown_por_layout_nao_depende_de_virar_snapshot(s):
    base = dry_run(s.pasta)
    assert base.markdown_por_layout == {"md": 6, "direto": 1}
    assert base.markdown_ausente_por_layout == {"md": 1, "direto": 1}

    _sem_data_de_captura(s.pasta, s.lote_a)  # o arquivo continua no disco
    sem_data = dry_run(s.pasta)
    assert sem_data.markdown_por_layout == base.markdown_por_layout
    assert sem_data.markdown_ausente_por_layout == base.markdown_ausente_por_layout
    assert sem_data.contagens["snapshots"] == base.contagens["snapshots"] - 1
    assert sem_data.nao_migra["sem_snapshot_sem_data_de_captura"] == 1  # o motivo
    assert "Markdown ausente, por layout: md=1, direto=1" in sem_data.como_texto()


def test_markdown_vazio_conta_como_presente_e_registro_sem_arquivo_nao_conta_layout(
    tmp_path,
):
    saida = tmp_path / "saida"
    (saida / "md").mkdir(parents=True)
    (saida / "md" / "001.md").write_bytes(b"")  # existe, mas vazio: não vira Snapshot
    vazio = registro_verificado(
        "1", "https://loja-v.example.com/", "md/001.md", rodada=RODADA_A
    )
    sem_arquivo = registro_verificado(
        "2", "https://loja-w.example.com/", None, rodada=RODADA_A
    )
    sem_arquivo["coleta"]["evidencia"] = {"fonte": "https://loja-w.example.com/"}
    gravar_json_resultado(saida / "resultado.json", [vazio, sem_arquivo])
    plano = dry_run(saida)
    assert plano.markdown_por_layout == {"md": 1, "direto": 0}
    assert plano.markdown_ausente_por_layout == {"md": 0, "direto": 0}
    assert plano.nao_migra["sem_snapshot_markdown_vazio"] == 1
    assert plano.nao_migra["sem_snapshot_sem_markdown"] == 1
    assert plano.contagens["snapshots"] == 0 and plano.contagens["ocorrencias"] == 2


# ------------------------------------------------------------------ 5. confinamento dos caminhos
def _arquivo_vira_link(s, tmp_path):
    alvo = tmp_path / "fora.md"
    alvo.write_text("# fora da saída\n", encoding="utf-8")
    md = s.pasta / "lotes" / s.lote_a / "md" / "001.md"
    md.unlink()
    md.symlink_to(alvo)


def _pasta_vira_link(pasta: Path, tmp_path: Path) -> None:
    real = tmp_path / ("real-" + pasta.name)
    pasta.rename(real)
    pasta.symlink_to(real, target_is_directory=True)


def _lote_vira_link(s, tmp_path):
    _pasta_vira_link(s.pasta / "lotes" / s.lote_b, tmp_path)


def _md_do_lote_vira_link(s, tmp_path):  # diretório intermediário
    _pasta_vira_link(s.pasta / "lotes" / s.lote_a / "md", tmp_path)


def _consulta_vira_link(s, tmp_path):
    _pasta_vira_link(s.pasta / "consultas" / s.id_consulta, tmp_path)


def _portfolio_vira_link(s, tmp_path):
    arquivo = s.pasta / "workspace" / "portfolio.json"
    copia = tmp_path / "portfolio-fora.json"
    copia.write_bytes(arquivo.read_bytes())
    arquivo.unlink()
    arquivo.symlink_to(copia)


def _historico_vira_link(s, tmp_path):
    arquivo = s.pasta / "lotes" / "historico.json"
    copia = tmp_path / "historico-fora.json"
    copia.write_bytes(arquivo.read_bytes())
    arquivo.unlink()
    arquivo.symlink_to(copia)


@pytest.mark.parametrize(
    "preparar",
    [
        _arquivo_vira_link,
        _lote_vira_link,
        _md_do_lote_vira_link,
        _consulta_vira_link,
        _portfolio_vira_link,
        _historico_vira_link,
    ],
    ids=[
        "markdown",
        "pasta-de-lote",
        "pasta-intermediaria",
        "consulta",
        "portfolio",
        "historico",
    ],
)
def test_link_simbolico_na_saida_e_recusado_antes_de_qualquer_leitura(
    s, tmp_path, monkeypatch, preparar
):
    preparar(s, tmp_path)

    def leitor_chamado(*args, **kwargs):
        raise AssertionError("leu conteúdo antes de validar os caminhos")

    for nome in ("_ler_lotes", "_ler_ofertas", "_ler_markdown", "ler_json_resultado"):
        monkeypatch.setattr(leitura, nome, leitor_chamado)
    backup = tmp_path / "b0.tar.gz"
    with pytest.raises(MigracaoRecusada) as erro:
        dry_run(s.pasta)  # o dry-run também aplica a política
    assert "link simbólico" in str(erro.value)
    assert str(tmp_path) not in str(erro.value)  # só o caminho relativo
    with pytest.raises(MigracaoRecusada):
        migrar(s.pasta, backup=backup)
    assert not backup.exists()
    assert not pasta_do_banco(s.pasta).exists()


def test_saida_sem_link_simbolico_passa_pela_validacao(s):
    assert dry_run(s.pasta).contagens == CONTAGENS_PREVISTAS


# ------------------------------------------------------------------ 6. recusa sem efeito
def _arvore(saida: Path) -> dict[str, tuple[str, int]]:
    """Cada arquivo da pasta (`-wal` e `-shm` inclusive) com o SHA-256 e o instante de modificação."""
    return {
        str(arquivo.relative_to(saida)): (
            hashlib.sha256(arquivo.read_bytes()).hexdigest(),
            arquivo.stat().st_mtime_ns,
        )
        for arquivo in sorted(saida.rglob("*"))
        if arquivo.is_file()
    }


def _mudar_registro(saida: Path) -> None:
    arquivo = saida / "resultado.json"
    registros = ler_json_resultado(arquivo)
    registros[0]["analise"] = {"tipo_negocio": "outro"}  # mesma rodada, outro conteúdo
    gravar_json_resultado(arquivo, registros)


def _mudar_lote(saida: Path) -> None:
    arquivo = saida / "lotes" / "historico.json"
    historico = json.loads(arquivo.read_text(encoding="utf-8"))
    historico["lotes"][0]["ignoradas"] = 7
    arquivo.write_text(json.dumps(historico), encoding="utf-8")


def _mudar_oferta(saida: Path) -> None:
    arquivo = saida / "workspace" / "portfolio.json"
    portfolio = json.loads(arquivo.read_text(encoding="utf-8"))
    portfolio["ofertas"][0]["descricao"] = "Descrição alterada depois da migração"
    arquivo.write_text(json.dumps(portfolio), encoding="utf-8")


@pytest.mark.parametrize(
    "mudar", [_mudar_registro, _mudar_lote, _mudar_oferta], ids=lambda f: f.__name__
)
def test_recusa_por_divergencia_nao_cria_backup_nem_toca_o_banco(s, tmp_path, mudar):
    migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
    mudar(s.pasta)
    antes = _arvore(s.pasta)
    arquivos_de_fora = sorted(p.name for p in tmp_path.iterdir())
    with pytest.raises(MigracaoRecusada) as erro:
        migrar(s.pasta, backup=tmp_path / "b1.tar.gz")
    assert "mudaram na origem" in str(erro.value)
    assert not (tmp_path / "b1.tar.gz").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == arquivos_de_fora  # nem parcial
    assert _arvore(s.pasta) == antes  # nem um byte nem um instante de modificação


# ------------------------------------------------------------------ 7. config_ia.json
def test_dry_run_e_migrar_nao_leem_o_config_ia(s, tmp_path):
    """O arquivo fica em arquivo e fora das contagens (seção 3.1 do plano): ilegível ou de versão
    mais nova, não muda o resultado."""
    config = s.pasta / "workspace" / "config_ia.json"
    for conteudo in (b"isto nao e json", b'{"versao_esquema": 99, "dados": {}}'):
        config.write_bytes(conteudo)
        assert dry_run(s.pasta).contagens == CONTAGENS_PREVISTAS
    migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
    assert config.read_bytes() == conteudo


# ------------------------------------------------------------------ 8. execuções simultâneas
def test_segunda_migracao_com_o_banco_travado_falha_sem_deixar_linha(
    s, tmp_path, monkeypatch
):
    """A trava de escrita (`BEGIN IMMEDIATE`) da carga serializa duas execuções: a que chega
    com o banco travado espera o `busy_timeout` e termina em `MigracaoFalhou`, sem linha."""
    abrir_real = ArmazenamentoSqlite.abrir.__func__  # type: ignore[attr-defined]
    monkeypatch.setattr(
        ArmazenamentoSqlite,
        "abrir",
        classmethod(lambda cls, pasta, **_: abrir_real(cls, pasta, busy_timeout_ms=50)),
    )
    with ArmazenamentoSqlite.abrir(pasta_do_banco(s.pasta)) as outra:
        antes = _estado(s.pasta)
        with outra.transacao_unica():  # a outra execução está carregando
            with pytest.raises(MigracaoFalhou) as erro:
                migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
            assert isinstance(erro.value.__cause__, BancoOcupado)
    assert _estado(s.pasta) == antes  # nenhuma linha da carga que não entrou
    assert (tmp_path / "b0.tar.gz").exists()  # o backup de antes da tentativa continua
    depois = migrar(s.pasta, backup=tmp_path / "b1.tar.gz")  # com a trava livre, passa
    assert depois.criados == CONTAGENS_PREVISTAS


# ------------------------------------------------------------------ 10. conferência na transação
def test_falha_ao_ler_as_contagens_desfaz_a_carga_e_a_mensagem_diz_isso(
    s, tmp_path, monkeypatch
):
    """A leitura das contagens que fecham o resultado roda antes da confirmação: se ela falha,
    a carga é desfeita de fato, como a mensagem diz."""
    _semear_o_que_ja_existia(s.pasta)
    antes = _estado(s.pasta)

    def falha(self, workspace_id, politica_fonte):
        raise ErroPersistencia("falha injetada só na leitura das contagens")

    monkeypatch.setattr(MigracaoSqlite, "contagens_da_migracao", falha)
    with pytest.raises(MigracaoFalhou) as erro:
        migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
    assert erro.value.carga_confirmada is False
    assert "foi desfeita" in str(erro.value)
    assert _estado(s.pasta) == antes  # lido por outra conexão: nada da carga ficou


def test_falha_depois_da_confirmacao_diz_que_a_carga_ficou_gravada(
    s, tmp_path, monkeypatch
):
    """O que ainda pode falhar depois do commit é fechar o armazenamento: a mensagem não pode
    dizer que a carga foi desfeita, porque as linhas estão no banco."""
    fechar_real = ArmazenamentoSqlite.fechar

    def fecha_e_falha(self):
        fechar_real(self)
        raise ErroPersistencia("falha injetada ao fechar")

    monkeypatch.setattr(ArmazenamentoSqlite, "fechar", fecha_e_falha)
    with pytest.raises(MigracaoFalhou) as erro:
        migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
    assert erro.value.carga_confirmada is True
    assert "foi confirmada" in str(erro.value) and "desfeita" not in str(erro.value)
    previsto = dry_run(s.pasta).contagens
    estado = _estado(s.pasta)  # por outra conexão: a carga está lá
    assert estado["migracao_lead"] == previsto["leads"]
    assert estado["registro_legado"] == previsto["registros_legado"]
    assert estado["snapshot"] == previsto["snapshots"]
    monkeypatch.setattr(ArmazenamentoSqlite, "fechar", fechar_real)  # a falha acabou
    repetida = migrar(s.pasta, backup=tmp_path / "b1.tar.gz")  # nada a duplicar
    assert repetida.criados == dict.fromkeys(CONTAGENS_PREVISTAS, 0)


# ------------------------------------------------------------------ 11. recusa com o WAL ativo
@pytest.mark.parametrize(
    "mudar", [_mudar_registro, _mudar_lote, _mudar_oferta], ids=lambda f: f.__name__
)
def test_recusa_com_commits_no_wal_nao_cria_backup_nem_toca_o_banco(s, tmp_path, mudar):
    """Com outra conexão aberta, os commits da carga ficam no WAL e uma leitura prévia que
    ignore o WAL não os veria: a recusa por divergência precisa vir antes do backup."""
    with ArmazenamentoSqlite.abrir(pasta_do_banco(s.pasta)):  # a outra conexão, aberta
        migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
        wal = pasta_do_banco(s.pasta) / "sift.sqlite3-wal"
        assert wal.exists() and wal.stat().st_size > 0  # a carga está no WAL
        mudar(s.pasta)
        antes = _arvore(s.pasta)
        arquivos_de_fora = sorted(p.name for p in tmp_path.iterdir())
        with pytest.raises(MigracaoRecusada) as erro:
            migrar(s.pasta, backup=tmp_path / "b1.tar.gz")
        assert "mudaram na origem" in str(erro.value)
        assert not (tmp_path / "b1.tar.gz").exists()
        assert sorted(p.name for p in tmp_path.iterdir()) == arquivos_de_fora
        assert _arvore(s.pasta) == antes  # banco, WAL e SHM: nem um byte nem um mtime


def test_com_o_wal_vazio_a_recusa_por_divergencia_continua_sem_efeito(s, tmp_path):
    with ArmazenamentoSqlite.abrir(pasta_do_banco(s.pasta)) as outra:
        migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
        outra.tx.execute("PRAGMA wal_checkpoint(TRUNCATE)")  # tudo no arquivo principal
        _mudar_registro(s.pasta)
        antes = _arvore(s.pasta)
        with pytest.raises(MigracaoRecusada) as erro:
            migrar(s.pasta, backup=tmp_path / "b1.tar.gz")
        assert "mudaram na origem" in str(erro.value)
        assert not (tmp_path / "b1.tar.gz").exists()
        assert _arvore(s.pasta) == antes


# ------------------------------------------------------------------ 13. checkpoint entre as cópias
def _mexer_no_banco_entre_as_copias(monkeypatch, s, outra, acao, *, sempre):
    """Depois de copiar o `sift.sqlite3` e antes de copiar o `-wal`, roda `acao` na outra conexão.

    Devolve a lista com a árvore do banco medida logo depois de cada `acao`: o que o teste exige
    é que a migração não mexa em nada além disso.
    """
    banco = pasta_do_banco(s.pasta) / "sift.sqlite3"
    copiar = shutil.copyfile
    arvores: list[dict[str, tuple[str, int]]] = []

    def copyfile(origem, destino, **kwargs):
        resultado = copiar(origem, destino, **kwargs)
        if Path(origem) == banco and (sempre or not arvores):
            acao(outra)
            arvores.append(_arvore(s.pasta))
        return resultado

    monkeypatch.setattr(banco_sqlite.shutil, "copyfile", copyfile)
    return arvores


def test_checkpoint_entre_as_copias_nao_deixa_passar_a_imagem_antiga(
    s, tmp_path, monkeypatch
):
    """O banco copiado é de antes do checkpoint e o `-wal` copiado, de depois: sem as tabelas da
    migração, a leitura diria "nada migrado". A conferência prévia precisa recusar mesmo assim."""
    with ArmazenamentoSqlite.abrir(pasta_do_banco(s.pasta)) as outra:
        migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
        assert (pasta_do_banco(s.pasta) / "sift.sqlite3-wal").stat().st_size > 0
        _mudar_registro(s.pasta)
        arquivos_de_fora = sorted(p.name for p in tmp_path.iterdir())
        arvores = _mexer_no_banco_entre_as_copias(
            monkeypatch,
            s,
            outra,
            lambda c: c.tx.execute("PRAGMA wal_checkpoint(TRUNCATE)"),
            sempre=False,
        )
        with pytest.raises(MigracaoRecusada) as erro:
            migrar(s.pasta, backup=tmp_path / "b1.tar.gz")
        assert len(arvores) == 1  # a primeira cópia foi descartada
        assert "mudaram na origem" in str(
            erro.value
        )  # a segunda, coerente, viu a mudança
        assert not (tmp_path / "b1.tar.gz").exists()
        assert sorted(p.name for p in tmp_path.iterdir()) == arquivos_de_fora
        assert _arvore(s.pasta) == arvores[-1]


def test_banco_que_muda_durante_as_duas_copias_e_recusado_como_em_uso(
    s, tmp_path, monkeypatch
):
    with ArmazenamentoSqlite.abrir(pasta_do_banco(s.pasta)) as outra:
        migrar(s.pasta, backup=tmp_path / "b0.tar.gz")
        _mudar_registro(s.pasta)
        arquivos_de_fora = sorted(p.name for p in tmp_path.iterdir())
        contador = iter(range(1, 100))

        def escrever_e_checkpoint(c):
            c.tx.execute(f"PRAGMA application_id = {next(contador)}")  # um commit novo
            c.tx.execute("PRAGMA wal_checkpoint(PASSIVE)")

        arvores = _mexer_no_banco_entre_as_copias(
            monkeypatch, s, outra, escrever_e_checkpoint, sempre=True
        )
        with pytest.raises(MigracaoRecusada) as erro:
            migrar(s.pasta, backup=tmp_path / "b1.tar.gz")
        assert len(arvores) == 2  # uma tentativa e a repetição, e só
        assert "em uso" in str(erro.value) and "nada foi feito" in str(erro.value)
        assert not (tmp_path / "b1.tar.gz").exists()
        assert sorted(p.name for p in tmp_path.iterdir()) == arquivos_de_fora
        assert _arvore(s.pasta) == arvores[-1]


# ------------------------------------------------------------------ 12. lote_id do histórico
LOTES_FORA_DO_FORMATO = (
    "../fora",
    "L123",
    "L20261219191847C742",  # hexadecimal em maiúscula
    "L20261219191847c742/../x",
    "",
)


@pytest.mark.parametrize("ruim", LOTES_FORA_DO_FORMATO)
def test_lote_id_fora_do_formato_no_arquivo_e_recusado(s, tmp_path, ruim):
    arquivo = s.pasta / "lotes" / "historico.json"
    historico = json.loads(arquivo.read_text(encoding="utf-8"))
    historico["lotes"][0]["lote_id"] = ruim
    historico["lotes"][0]["pasta"] = f"lotes/{ruim}"
    historico["ativo"] = historico["lotes"][1]["lote_id"]
    arquivo.write_text(json.dumps(historico), encoding="utf-8")
    with pytest.raises(MigracaoRecusada):
        dry_run(s.pasta)
    backup = tmp_path / "b0.tar.gz"
    with pytest.raises(MigracaoRecusada):
        migrar(s.pasta, backup=backup)
    assert not backup.exists() and not pasta_do_banco(s.pasta).exists()


@pytest.mark.parametrize("ruim", LOTES_FORA_DO_FORMATO)
def test_lote_id_fora_do_formato_e_recusado_antes_de_ler_a_pasta(
    s, tmp_path, monkeypatch, ruim
):
    """A validação é do inventário e não depende de o leitor do histórico ter validado antes."""
    lote = {"lote_id": ruim, "ativo": False, "pasta": f"lotes/{ruim}"}
    monkeypatch.setattr(leitura, "_ler_lotes", lambda saida: [lote])

    def pasta_lida(*args, **kwargs):
        raise AssertionError("leu a pasta de um lote antes de validar o identificador")

    monkeypatch.setattr(leitura, "_registros_da_pasta", pasta_lida)
    with pytest.raises(MigracaoRecusada) as erro:
        dry_run(s.pasta)
    assert "identificador de lote" in str(erro.value)
    assert not ruim or ruim not in str(erro.value)  # a mensagem não repete o valor
