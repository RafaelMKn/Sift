"""Comando `raio-x evidencias claim` (#217): lê o Claim, a situação, as evidências e as revisões.

Só leitura, só do Workspace pedido, e sem payload de fonte restrita. Só dados sintéticos (L-001).
"""

import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import UTC, date, datetime
from hashlib import sha256
from pathlib import Path

import pytest
from evidencias_sinteticas import (
    ALVO,
    TEL_1,
    TEL_2,
    TRECHO_TEL_1,
    URL,
    WS_A,
    WS_B,
)
from evidencias_sqlite_suporte import abrir_backend, servico_sobre

from raio_x import cli
from raio_x.db import sqlite as banco_sqlite
from raio_x.db import sqlite_observacoes
from raio_x.db.sqlite import (
    ARQUIVO_SNAPSHOTS,
    ARQUIVO_TRANSACIONAL,
    PASTA_MIGRACOES,
    aplicar_migracoes,
    pasta_do_banco,
)


@pytest.fixture
def saida(tmp_path, monkeypatch, request):
    """Uma pasta de saída com o banco SQLite em `banco/`, já com um Claim, duas evidências e uma revisão."""
    with monkeypatch.context() as config:
        if getattr(request, "param", None) == 7:
            migracoes = tmp_path / "sqlite-0007"
            transacional = migracoes / "transacional"
            transacional.mkdir(parents=True)
            for arquivo in (PASTA_MIGRACOES / "transacional").glob("000[1-7]_*.sql"):
                (transacional / arquivo.name).write_bytes(arquivo.read_bytes())
            (migracoes / "snapshots").symlink_to(
                PASTA_MIGRACOES / "snapshots", target_is_directory=True
            )
            config.setattr(banco_sqlite, "PASTA_MIGRACOES", migracoes)
            # A montagem grava com o código atual, que consulta a exclusão da 0020: a tabela
            # não existe neste esquema. O comando testado roda depois, com o código real.
            config.setattr(
                sqlite_observacoes,
                "_APAGADA_A_PEDIDO",
                "SELECT 1 WHERE ? IS NULL AND ? IS NULL",
            )
        return _preparar_saida(tmp_path)


def _preparar_saida(tmp_path):
    pasta = pasta_do_banco(tmp_path / "saida")
    b = abrir_backend("sqlite", tmp_path)  # cria `tmp_path/dados`
    b.fechar()
    pasta.parent.mkdir(parents=True)
    (tmp_path / "dados").rename(pasta)
    from raio_x.db.sqlite import ArmazenamentoSqlite

    with ArmazenamentoSqlite.abrir(pasta) as arm:
        servico, _ = servico_sobre(arm.evidencias, arm.observacoes)
        claim = servico.registrar_claim(
            WS_A, alvo=ALVO, campo="telefone", valor=TEL_1,
            dimensao="comercial", natureza="fato", claim_id="claim-1",
        ).entidade  # fmt: skip
        livre = servico.registrar_evidencia(
            WS_A, snapshot_id="snap-1", trecho=TRECHO_TEL_1, url_origem=URL,
            tipo="observado", observation_id="obs-tel-1", evidence_id="ev-livre",
        ).entidade  # fmt: skip
        restrita = servico.registrar_evidencia(
            WS_A, snapshot_id="snap-restrito", trecho=TRECHO_TEL_1, url_origem=URL,
            tipo="observado", observation_id="obs-tel-restrito", evidence_id="ev-restrita",
        ).entidade  # fmt: skip
        servico.vincular(WS_A, claim.claim_id, livre.evidence_id)
        servico.vincular(WS_A, claim.claim_id, restrita.evidence_id)
        servico.registrar_revisao(
            WS_A, claim.claim_id, revisor="revisora-1",
            motivo="Número trocado", valor_corrigido=TEL_2,
        )  # fmt: skip
        servico.registrar_claim(
            WS_B, alvo=ALVO, campo="telefone", valor="(11) 5555-0999",
            dimensao="comercial", natureza="fato", claim_id="claim-b",
        )  # fmt: skip
    return tmp_path / "saida"


def _rodar(capsys, saida, *extra, claim="claim-1", prazo="3650", workspace=WS_A):
    argv = ["evidencias", "claim", claim, "--saida", str(saida), "--prazo-dias", prazo]
    if workspace is not None:
        argv += ["--workspace", workspace]
    codigo = cli.main([*argv, *extra])
    saida_padrao = capsys.readouterr()
    return codigo, saida_padrao.out, saida_padrao.err


def test_mostra_claim_situacao_evidencias_e_historico(capsys, saida):
    codigo, out, err = _rodar(capsys, saida)
    assert (codigo, err) == (0, "")
    dados = json.loads(out)
    assert dados["claim"]["claim_id"] == "claim-1"
    assert dados["claim"]["valor"] == TEL_1
    assert dados["situacao"]["estado"] == "observado"
    assert dados["situacao"]["valor_vigente"] == TEL_2
    assert [e["evidence_id"] for e in dados["evidencias"]] == [
        "ev-livre",
        "ev-restrita",
    ]
    assert [(h["versao"], h["valor"], h["revisor"]) for h in dados["historico"]] == [
        (1, TEL_1, None),
        (2, TEL_2, "revisora-1"),
    ]


def test_fonte_restrita_mostra_so_referencia_e_hash(capsys, saida):
    _, out, _ = _rodar(capsys, saida)
    por_id = {e["evidence_id"]: e for e in json.loads(out)["evidencias"]}
    restrita = por_id["ev-restrita"]
    assert (
        restrita["trecho"],
        restrita["valor_evidenciado"],
        restrita["restrita"],
    ) == (
        None,
        None,
        True,
    )
    assert len(restrita["trecho_sha256"]) == 64
    assert restrita["snapshot_id"] == "snap-restrito"
    assert por_id["ev-livre"]["trecho"] == TRECHO_TEL_1


def test_claim_de_outro_workspace_nao_aparece(capsys, saida):
    codigo, out, err = _rodar(capsys, saida, claim="claim-b")
    assert (codigo, out) == (1, "")
    assert "não existe neste Workspace" in err
    assert "5555-0999" not in err
    codigo, out, _ = _rodar(capsys, saida, claim="claim-b", workspace=WS_B)
    assert codigo == 0
    assert json.loads(out)["claim"]["valor"] == "(11) 5555-0999"
    assert json.loads(out)["evidencias"] == []


def test_o_workspace_padrao_e_o_do_beta(capsys, saida):
    codigo, _, err = _rodar(capsys, saida, workspace=None)
    assert codigo == 1  # os Claims do teste são de ws-a; o padrão é `beta`
    assert "não existe neste Workspace" in err


@pytest.mark.parametrize("prazo", ["0", "-5"])
def test_prazo_nao_positivo_e_recusado_com_motivo(capsys, saida, prazo):
    codigo, out, err = _rodar(capsys, saida, prazo=prazo)
    assert (codigo, out) == (1, "")
    assert "prazo" in err


@pytest.mark.parametrize("workspace", ["", "com espaço", "a" * 65])
def test_workspace_invalido_e_recusado_com_motivo(capsys, saida, workspace):
    codigo, out, err = _rodar(capsys, saida, workspace=workspace)
    assert (codigo, out) == (1, "")
    assert "workspace_id inválido" in err


def test_sem_banco_recusa_e_nao_cria_nada(capsys, tmp_path):
    vazia = tmp_path / "vazia"
    vazia.mkdir()
    codigo, out, err = _rodar(capsys, vazia)
    assert (codigo, out) == (1, "")
    assert "não tem banco" in err
    assert list(vazia.iterdir()) == []


def _estado_do_banco(pasta):
    arquivos = {p.name: sha256(p.read_bytes()).hexdigest() for p in pasta.iterdir()}
    uri = (pasta / ARQUIVO_TRANSACIONAL).as_uri()
    with closing(sqlite3.connect(f"{uri}?mode=ro&immutable=1", uri=True)) as banco:
        esquema_e_dados = tuple(banco.iterdump())
    return arquivos, esquema_e_dados


@pytest.fixture
def saida_0006(tmp_path):
    saida = tmp_path / "saida"
    pasta = pasta_do_banco(saida)
    pasta.mkdir(parents=True)
    migrations = tmp_path / "migracoes"
    migrations.mkdir()
    for arquivo in sorted((PASTA_MIGRACOES / "transacional").glob("*.sql"))[:6]:
        (migrations / arquivo.name).write_bytes(arquivo.read_bytes())
    with closing(
        sqlite3.connect(pasta / ARQUIVO_TRANSACIONAL, isolation_level=None)
    ) as banco:
        assert aplicar_migracoes(banco, migrations)[-1] == "0006_lotes"
        banco.execute(
            "INSERT INTO resource_identity VALUES (?, 'dominio', 'example.com', ?)",
            (WS_A, "2026-01-15T12:00:00+00:00"),
        )
    return saida


def test_issue_217_esquema_pendente_recusa_sem_migrar(capsys, saida_0006):
    pasta = pasta_do_banco(saida_0006)
    antes = _estado_do_banco(pasta)
    assert set(antes[0]) == {ARQUIVO_TRANSACIONAL}
    assert any("0006_lotes" in linha for linha in antes[1])

    codigo, out, err = _rodar(capsys, saida_0006, claim="inexistente")

    assert _estado_do_banco(pasta) == antes
    assert (codigo, out) == (1, "")
    assert "esquema" in err and "0007" in err


@pytest.mark.parametrize("claim", ["claim-1", "inexistente"])
@pytest.mark.parametrize("saida", [7, 8], indirect=True)
def test_issue_217_leitura_preserva_banco_sem_snapshots(
    capsys, saida, tmp_path, claim, request
):
    pasta = pasta_do_banco(saida)
    (pasta / ARQUIVO_SNAPSHOTS).rename(tmp_path / ARQUIVO_SNAPSHOTS)
    antes = _estado_do_banco(pasta)
    assert any("0007_evidencias" in linha for linha in antes[1])
    assert any("0008_orcamento_compartilhado" in linha for linha in antes[1]) == (
        request.node.callspec.params["saida"] == 8
    )

    codigo, out, err = _rodar(capsys, saida, claim=claim)

    assert _estado_do_banco(pasta) == antes
    if claim == "claim-1":
        assert (codigo, err) == (0, "")
        assert json.loads(out)["claim"]["claim_id"] == claim
    else:
        assert (codigo, out) == (1, "")
        assert "não existe neste Workspace" in err


@pytest.mark.parametrize("prazo", ["1000000000", "999999999", "apos_data_maxima"])
def test_issue_217_prazo_fora_do_limite_recusa_sem_efeitos(capsys, saida_0006, prazo):
    if prazo == "apos_data_maxima":
        prazo = str((date.max - datetime.now(UTC).date()).days + 1)
    pasta = pasta_do_banco(saida_0006)
    antes = _estado_do_banco(pasta)

    codigo, out, err = _rodar(capsys, saida_0006, prazo=prazo)

    assert _estado_do_banco(pasta) == antes
    assert (codigo, out) == (1, "")
    assert "prazo" in err and "intervalo" in err
    assert prazo not in err


@pytest.mark.parametrize("limite", ["minimo", "data_maxima"])
def test_issue_217_aceita_prazo_nos_limites(capsys, saida, limite):
    prazo = 1 if limite == "minimo" else (date.max - datetime.now(UTC).date()).days
    codigo, out, err = _rodar(capsys, saida, prazo=str(prazo))
    assert (codigo, err) == (0, "")
    assert json.loads(out)["situacao"]["prazo_dias"] == prazo


def test_prazo_que_nao_e_inteiro_e_recusado_sem_repetir_o_valor(capsys, saida):
    valor = "valor-sintetico-recusado"
    with pytest.raises(SystemExit) as saiu:
        _rodar(capsys, saida, prazo=valor)
    assert saiu.value.code == 2
    assert valor not in capsys.readouterr().err


def test_a_saida_em_terminal_ascii_sai_em_utf8_com_acentos(saida):
    """O comando real, com `PYTHONIOENCODING=ascii` e stdout redirecionado (L-026)."""
    raiz = Path(cli.__file__).resolve().parents[1]
    ambiente = {
        **os.environ,
        "PYTHONIOENCODING": "ascii",
        "PYTHONPATH": str(raiz),
    }
    resultado = subprocess.run(  # noqa: S603 — comando fixo, argumentos sintéticos.
        [
            sys.executable,
            "-m",
            "raio_x",
            "evidencias",
            "claim",
            "claim-1",
            "--saida",
            str(saida),
            "--prazo-dias",
            "3650",
            "--workspace",
            WS_A,
        ],
        capture_output=True,
        env=ambiente,
        check=False,
        timeout=120,
    )
    assert resultado.returncode == 0, resultado.stderr.decode("utf-8", "replace")
    dados = json.loads(resultado.stdout.decode("utf-8"))
    assert dados["historico"][1]["motivo"] == "Número trocado"


def _consulta_pela_politica(saida, claim="claim-1", workspace=WS_A):
    return [
        "evidencias",
        "claim",
        claim,
        "--saida",
        str(saida),
        "--workspace",
        workspace,
    ]


def test_cli_pela_politica_ou_prazo_explicito(capsys, saida):
    from raio_x.frescor import PoliticaFrescor
    from raio_x.site.manifesto import FONTE_SITES

    pasta = pasta_do_banco(saida)
    with closing(sqlite3.connect(pasta / ARQUIVO_TRANSACIONAL)) as banco:
        banco.execute("UPDATE source_occurrence SET politica_fonte = ?", (FONTE_SITES,))
        banco.commit()
    antes = _estado_do_banco(pasta)
    assert cli.main(_consulta_pela_politica(saida)) == 0
    padrao = json.loads(capsys.readouterr().out)
    assert padrao["situacao"] == {
        "estado": "desatualizado",
        "valor_vigente": TEL_2,
        "prazo_dias": 14,
        "regra": "campo",
        "versao": "f2",
        "politica": PoliticaFrescor.ler().hash,
        "vence_em": "2026-01-29T12:00:00+00:00",
    }
    assert padrao["evidencias"][1]["trecho"] is None
    codigo, out, err = _rodar(capsys, saida)
    assert (codigo, err) == (0, "")
    fixo = json.loads(out)
    assert fixo.pop("situacao") == {
        "estado": "observado",
        "valor_vigente": TEL_2,
        "prazo_dias": 3650,
    }
    padrao.pop("situacao")
    assert fixo == padrao
    assert _estado_do_banco(pasta) == antes


def test_cli_sem_apoio_nao_inventa_prazo(capsys, saida):
    assert cli.main(_consulta_pela_politica(saida, "claim-b", WS_B)) == 0
    situacao = json.loads(capsys.readouterr().out)["situacao"]
    assert situacao["estado"] == "desconhecido"
    assert situacao["prazo_dias"] is situacao["regra"] is situacao["vence_em"] is None
    assert situacao["versao"] == "f2"


def test_cli_recusa_fonte_nao_listada_sem_eco_nem_escrita(capsys, saida):
    from evidencias_sinteticas import POLITICA_LIVRE

    pasta = pasta_do_banco(saida)
    antes = _estado_do_banco(pasta)
    argv = _consulta_pela_politica(saida)
    assert cli.main(argv) == 1
    capturado = capsys.readouterr()
    resultado = subprocess.run(  # noqa: S603 — comando do projeto e base sintética.
        [sys.executable, "-m", "raio_x", *argv],
        capture_output=True,
        check=False,
        encoding="utf-8",
        timeout=120,
    )
    assert resultado.returncode == 1
    assert capturado.out == resultado.stdout == ""
    assert capturado.err == resultado.stderr
    assert "fonte_desconhecida" in capturado.err
    assert POLITICA_LIVRE not in capturado.err
    assert "Traceback" not in capturado.err
    assert _estado_do_banco(pasta) == antes
