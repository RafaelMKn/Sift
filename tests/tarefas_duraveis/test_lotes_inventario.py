"""A migração do Beta (#104) lê os lotes do banco quando ele é a fonte (#195, rodada 2).

O `historico.json` é derivado e pode ficar atrás do banco depois de uma falha de regravação. Só
dados sintéticos (domínios reservados), sem rede.
"""

import hashlib
import json
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from apoio import URL_A, csv_de, esperar_estado, montar  # noqa: E402

from raio_x import migracao_beta  # noqa: E402
from raio_x.lotes import HistoricoLotes  # noqa: E402
from raio_x.migracao_beta.leitura import MigracaoRecusada, inventariar  # noqa: E402
from raio_x.web import lotes_duraveis  # noqa: E402


def _fotografia(pasta: Path) -> dict[str, tuple[int, str]]:
    """Cada arquivo da pasta, com o tamanho e o hash: o que a leitura não pode mudar."""
    return {
        p.relative_to(pasta).as_posix(): (
            p.stat().st_size,
            hashlib.sha256(p.read_bytes()).hexdigest(),
        )
        for p in sorted(pasta.rglob("*"))
        if p.is_file()
    }


def _falhar_a_projecao(monkeypatch):
    def recusa(*_args, **_kwargs):
        raise OSError("disco cheio (sintético)")

    monkeypatch.setattr(lotes_duraveis, "gravar_json_atomico", recusa)


def test_inventario_enxerga_lote_confirmado_quando_a_projecao_do_json_falhou(
    tmp_path, monkeypatch
):
    tarefas = montar(tmp_path)
    primeiro = tarefas.processar_planilha(csv_de(tmp_path, [URL_A]))
    assert esperar_estado(tarefas, primeiro["id"])["estado"] == "concluida"
    _falhar_a_projecao(
        monkeypatch
    )  # a partir daqui o COMMIT vale e o arquivo não acompanha
    segundo = tarefas.processar_planilha(csv_de(tmp_path, [URL_A]))
    assert esperar_estado(tarefas, segundo["id"])["estado"] == "concluida"
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001
    saida = tmp_path / "saida"
    no_arquivo = json.loads((saida / "lotes" / "historico.json").read_text("utf-8"))
    assert [x["lote_id"] for x in no_arquivo["lotes"]] == [
        primeiro["lote_id"]
    ]  # atrás do banco

    inventario = inventariar(saida)
    assert {x.lote_id for x in inventario.lotes} == {
        primeiro["lote_id"],
        segundo["lote_id"],
    }
    assert [x.lote_id for x in inventario.lotes if x.ativo] == [segundo["lote_id"]]
    # O dry-run e a carga usam o mesmo inventário: a contagem prevista inclui o lote confirmado.
    assert migracao_beta.dry_run(saida).contagens["lotes"] == 2
    # E a carga grava os dois lotes na cópia da migração (`lote_legado`), não só o do arquivo.
    resultado = migracao_beta.migrar(saida, backup=tmp_path / "antes.tar.gz")
    assert resultado.criados["lotes"] == 2


def test_inventario_continua_lendo_o_json_antes_da_importacao_para_o_banco(tmp_path):
    antigo = HistoricoLotes(tmp_path / "saida")
    lote = antigo.registrar("a.csv", 1, 0, "url")
    antigo.concluir(lote["lote_id"])
    inventario = inventariar(tmp_path / "saida")  # nenhum banco existe ainda
    assert [x.lote_id for x in inventario.lotes] == [lote["lote_id"]]
    assert not (tmp_path / "saida" / "banco").exists()  # ler não criou o banco


def test_leitura_do_banco_pelo_inventario_nao_altera_nenhum_arquivo(tmp_path):
    tarefas = montar(tmp_path)
    tarefa = tarefas.processar_planilha(csv_de(tmp_path, [URL_A]))
    assert esperar_estado(tarefas, tarefa["id"])["estado"] == "concluida"
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001
    saida = tmp_path / "saida"
    antes = _fotografia(saida)
    migracao_beta.dry_run(saida)
    inventariar(saida)
    assert _fotografia(saida) == antes  # nem o banco, nem o -wal, nem o JSON


def test_banco_ilegivel_recusa_o_inventario_sem_citar_caminho(tmp_path):
    saida = tmp_path / "saida"
    (saida / "banco").mkdir(parents=True)
    (saida / "banco" / "sift.sqlite3").write_bytes(b"isto nao e um banco sqlite")
    with pytest.raises(MigracaoRecusada) as erro:
        inventariar(saida)
    assert str(tmp_path) not in str(erro.value)
