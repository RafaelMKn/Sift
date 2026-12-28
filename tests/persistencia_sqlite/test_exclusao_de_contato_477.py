"""Exclusão do contato de um alvo (#477): o que sai dos bancos e o que fica. Só dados sintéticos."""

import gzip
import io
import json
import logging
import shutil
import sqlite3
import zipfile
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import pytest
from exclusao_suporte import (
    EMAIL,
    ESPERADO,
    IMPRESSOES,
    MARCAS,
    OFERTA,
    TEL,
    UNIDADE,
    WS_A,
    Banco,
    BancoLido,
    do_alvo,
    linhas,
    montar,
    onde_esta,
    resumos,
    retrato,
    tem_contato,
)
from exclusao_suporte import palpites as calcular_palpites
from exportacao_suporte import WS_B
from saida_sintetica import construir_saida, sufixos_da_saida_sintetica

from raio_x import cli, empresas
from raio_x.db import sqlite_exclusao as banco
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.db.sqlite_chaves import ChavesDeMarcaSqlite
from raio_x.db.sqlite_observacoes import ObservacoesSqlite
from raio_x.empresas import Alvo
from raio_x.erros import BancoOcupado, ErroPersistencia, ExclusaoRecusada
from raio_x.evidencias import EstadoClaim
from raio_x.execucao.exclusao_contato import apagar_contato, desfazer_exclusao
from raio_x.listas.bloqueio import MotivoDoBloqueio, TipoDeBloqueio
from raio_x.migracao_beta import WORKSPACE_BETA, migrar

# Formas dos contatos como apareceriam nos bytes dos arquivos (comparação sem caixa ASCII).
_BYTES = (
    b"5555-0199",
    b"55550199",
    b"5555-0177",
    b"55550177",
    "５５５５－０１９９".encode(),
    EMAIL.encode(),
    b"atendimento%40loja",
    b"atendimento arroba loja",
)
_UNIDADE = Alvo("establishment", UNIDADE)  # também tinha o telefone, no endereço


@pytest.fixture(scope="module")
def modelo(tmp_path_factory):
    saida = tmp_path_factory.mktemp("modelo")
    return saida, montar(saida)


@pytest.fixture
def saida(modelo, tmp_path):
    destino = tmp_path / "saida"
    shutil.copytree(modelo[0], destino)
    return destino


@pytest.fixture
def alvo(modelo):
    return modelo[1]


def apagar(saida, alvo, **trocas):
    return apagar_contato(
        saida, WS_A, alvo, **{"autor": "Pessoa", "confirmar": True, **trocas}
    )


def _consulta(saida, sql, *parametros):
    with closing(sqlite3.connect(saida / "banco" / "sift.sqlite3")) as con:
        con.row_factory = sqlite3.Row
        return [dict(x) for x in con.execute(sql, parametros).fetchall()]


def _registros(saida):
    return _consulta(saida, "SELECT * FROM exclusao_de_contato ORDER BY alvo_id")


def _chave(saida, alvo, ws=WS_A):
    achadas = _consulta(
        saida,
        "SELECT chave FROM chave_de_marca WHERE workspace_id = ? AND alvo_id = ?",
        ws,
        alvo.id,
    )
    return achadas[0]["chave"] if achadas else None


def _nos_bytes(pasta: Path) -> set[bytes]:
    return {
        agulha
        for caminho in pasta.iterdir()
        for agulha in _BYTES
        if agulha in caminho.read_bytes().lower()
    }


def _conjunto(saida) -> set[str]:
    return {
        json.dumps([banco, tabela, linha], sort_keys=True, default=repr)
        for banco, tabela, linha in linhas(saida / "banco")
    }


# ---------------------------------------------------------------------- critérios


def test_varredura_apaga_o_contato_de_todas_as_tabelas(saida, alvo):
    assert onde_esta(saida / "banco") == ESPERADO

    feito = apagar(saida, alvo)

    assert onde_esta(saida / "banco") == set()
    assert (feito.confirmado, feito.bloqueios) == (True, 0)
    assert feito.outros_alvos == (_UNIDADE,)
    assert feito.registros > 0 and feito.paginas >= 2
    registros = _registros(saida)
    assert [(r["alvo_id"], r["autor"]) for r in registros] == [
        (alvo.id, "Pessoa"),
        (UNIDADE, "Pessoa"),
    ]
    assert all(r["concluida_em"] and r["desfeita_em"] is None for r in registros)


def test_nenhum_resto_nos_bytes_dos_arquivos(saida, alvo):
    assert _nos_bytes(saida / "banco") >= {b"5555-0199", EMAIL.encode()}

    apagar(saida, alvo)

    assert _nos_bytes(saida / "banco") == set()


def test_nenhum_resumo_permite_conferir_um_palpite(saida, alvo):
    palpites = calcular_palpites(saida / "banco")
    antes = {(t, c) for t, c, h in resumos(saida / "banco") if h in palpites}
    assert antes >= {
        ("claim_evidence", "trecho_sha256"),
        ("claim_evidence_ref", "valor_sha256"),
        ("grafo_descarte", "recurso_sha256"),
        ("run_event", "carga"),
    }
    compostos = do_alvo(saida / "banco", alvo.id, MARCAS + IMPRESSOES)
    assert {nome for nome, _ in compostos} == {
        "marca_claim",
        "marca_evidencia",
        "chave_da_entrada",
        "qualificacao",
        "chave_de_entrada",
        "oportunidade",
        "fit",
        "briefing",
    }

    apagar(saida, alvo)

    assert [x for x in resumos(saida / "banco") if x[2] in palpites] == []
    assert compostos & do_alvo(saida / "banco", alvo.id, MARCAS + IMPRESSOES) == set()
    assert _chave(saida, alvo) is None


def test_sem_confirmar_so_conta_e_nada_muda(saida, alvo):
    antes = retrato(saida / "banco")

    previa = apagar(saida, alvo, confirmar=False)

    assert retrato(saida / "banco") == antes
    assert (previa.confirmado, previa.ja_excluido) == (False, False)
    feito = apagar(saida, alvo)
    assert (previa.registros, previa.paginas) == (feito.registros, feito.paginas)


@pytest.mark.parametrize("confirmar", [False, True])
def test_com_outra_conexao_o_comando_recusa_e_nada_muda(saida, alvo, confirmar):
    outra = ArmazenamentoSqlite.abrir(saida / "banco")
    try:
        antes = retrato(saida / "banco")
        with pytest.raises(BancoOcupado, match="Pare a aplicação"):
            apagar(saida, alvo, confirmar=confirmar)
        assert retrato(saida / "banco") == antes
    finally:
        outra.fechar()
    assert onde_esta(saida / "banco") == ESPERADO


def test_falha_antes_do_fim_deixa_valores_e_chave(saida, alvo, monkeypatch):
    chave = _chave(saida, alvo)
    original = ChavesDeMarcaSqlite.apagar

    def apaga_e_falha(self, *args):
        original(self, *args)
        raise OSError("falha injetada")

    monkeypatch.setattr(ChavesDeMarcaSqlite, "apagar", apaga_e_falha)
    with pytest.raises(ErroPersistencia, match="OSError"):
        apagar(saida, alvo)

    assert onde_esta(saida / "banco") == ESPERADO
    assert chave is not None and _chave(saida, alvo) == chave
    assert _registros(saida) == []


def test_queda_entre_os_bancos_e_repetir_conclui(saida, alvo, monkeypatch):
    def cai(*_args, **_kwargs):
        raise OSError("queda")

    monkeypatch.setattr(ObservacoesSqlite, "descartar_por_exclusao", cai)
    with pytest.raises(ErroPersistencia, match="OSError"):
        apagar(saida, alvo)
    monkeypatch.undo()

    assert [r["concluida_em"] for r in _registros(saida)] == [None, None]
    assert onde_esta(saida / "banco") == {("snapshots", "conteudo", "dados")}
    arm = ArmazenamentoSqlite.abrir(saida / "banco")
    assert (alvo.tipo, alvo.id) in arm.evidencias.listar_alvos_apagados(WS_A)
    arm.fechar()

    feito = apagar(saida, alvo)

    assert onde_esta(saida / "banco") == set()
    assert all(r["concluida_em"] for r in _registros(saida)) and feito.confirmado


@pytest.mark.parametrize(
    "queda", ["entre-os-bancos", "antes-das-snapshots", "antes-do-transacional"]
)
def test_477_repetir_depois_de_queda_nao_deixa_o_contato_nos_bytes(
    saida, alvo, monkeypatch, queda
):
    compactar = banco.compactar
    interrompido = {
        "antes-das-snapshots": "snapshots.sqlite3",
        "antes-do-transacional": "sift.sqlite3",
    }.get(queda)

    def cai(*_args, **_kwargs):
        raise OSError("queda")

    def cai_neste_arquivo(conexao):
        if conexao.execute("PRAGMA database_list").fetchone()[2].endswith(interrompido):
            cai()
        compactar(conexao)

    if interrompido is None:
        monkeypatch.setattr(ObservacoesSqlite, "descartar_por_exclusao", cai)
    else:
        monkeypatch.setattr(banco, "compactar", cai_neste_arquivo)
    with pytest.raises(ErroPersistencia, match="OSError"):
        apagar(saida, alvo)
    monkeypatch.undo()

    apagar(saida, alvo)

    # Lidos antes de qualquer outra conexão, que mexeria nos arquivos.
    assert _nos_bytes(saida / "banco") == set()


def test_repetir_depois_de_concluido_nao_muda_nada(saida, alvo):
    apagar(saida, alvo)
    antes = _conjunto(saida)

    repetido = apagar(saida, alvo)

    assert repetido.ja_excluido and _conjunto(saida) == antes


def test_par_oposto_fica_identico_com_a_chave(saida, alvo):
    b = Banco(saida / "banco", "b")
    b.semear(WS_B, valores={"telefone": TEL, "email": EMAIL})
    b.arm.chaves_de_marca.obter_ou_criar(WS_B, "company", b.alvo(WS_B).id)
    outro = b.alvo(nome="outra")

    def lidas(banco):
        return (
            banco.qualificacoes.vigente(WS_A, outro, OFERTA),
            banco.oportunidades.vigente(WS_A, outro, OFERTA),
        )

    antes_outro = lidas(b)
    b.arm.fechar()
    antes = _conjunto(saida)

    apagar(saida, alvo)

    mudadas = antes - _conjunto(saida)
    assert mudadas
    assert [m for m in mudadas if '"ws-b"' in m or "outra-ws-a" in m] == []
    assert _chave(saida, b.alvo(WS_B), WS_B) and _chave(saida, outro)
    b = BancoLido(saida / "banco", "c")
    assert lidas(b) == antes_outro
    b.arm.fechar()


def test_o_resto_continua_legivel(saida, alvo):
    apagar(saida, alvo)

    b = BancoLido(saida / "banco", "c")
    empresa = b.arm.empresas.obter_company(WS_A, alvo.id)
    assert empresa["nome"] == "Padaria Sintética, fone [contato apagado]"
    qualificacoes = b.qualificacoes.historico(WS_A, alvo, OFERTA)
    analises = b.oportunidades.historico(WS_A, alvo, OFERTA)
    assert qualificacoes and analises
    assert b.oportunidades.vigente(WS_A, alvo, OFERTA).briefing.versao == 2
    assert b.qualificacoes.vigente(WS_A, alvo, OFERTA)
    assert b.rankings.vigente(WS_A, OFERTA)
    resumos, _ = b.exportacoes.historico(WS_A, limite=10)
    assert resumos and b.exportacoes.obter(WS_A, resumos[0].export_id)
    for campo in ("telefone", "email", "cadastro", "cnae_principal"):
        situacao = b.evidencias.situacao(
            WS_A, f"{alvo.id}-{campo}", prazo=timedelta(days=10)
        )
        esperado = "[contato apagado]" if campo in ("telefone", "email") else None
        assert situacao.valor_vigente == (esperado or situacao.claim.valor)
        assert situacao.estado is not EstadoClaim.CONFLITANTE
    b.arm.fechar()


def test_bloqueio_existente_continua_valendo(saida, alvo):
    b = Banco(saida / "banco", "b")
    b.listas.bloquear(
        WS_A,
        TipoDeBloqueio.TELEFONE,
        TEL,
        MotivoDoBloqueio.PEDIDO_DO_CONTATO,
        autor="Pessoa",
    )
    antes = b.bloqueios(WS_A)
    b.arm.fechar()

    feito = apagar(saida, alvo)

    b = Banco(saida / "banco", "c")
    assert feito.bloqueios == 1 and b.bloqueios(WS_A) == antes
    b.arm.fechar()


def test_contato_e_chave_nao_aparecem_em_saida_log_nem_erro(
    saida, alvo, monkeypatch, capsys, caplog
):
    caplog.set_level(logging.DEBUG)
    chave = _chave(saida, alvo)
    registrado = io.StringIO()
    original = ChavesDeMarcaSqlite.apagar

    def falha(self, *args):
        original(self, *args)
        raise ValueError(f"invalid literal: {TEL!r}")

    monkeypatch.setattr(ChavesDeMarcaSqlite, "apagar", falha)
    with pytest.raises(ErroPersistencia, match="ValueError") as erro:
        apagar(saida, alvo)
    registrado.write(repr(erro.value) + str(erro.value))
    monkeypatch.undo()
    registrado.write(repr(apagar(saida, alvo, confirmar=False)))
    registrado.write(repr(apagar(saida, alvo)))
    saidas = capsys.readouterr()
    texto = registrado.getvalue() + saidas.out + saidas.err + caplog.text

    assert not tem_contato(texto)
    assert chave.hex() not in texto and repr(chave) not in texto


def test_autor_ou_alvo_invalido_recusa_antes_de_qualquer_escrita(saida, alvo):
    antes = retrato(saida / "banco")
    for trocas in ({"autor": "  "}, {"autor": "x" * 201}):
        with pytest.raises(ExclusaoRecusada, match="autor"):
            apagar(saida, alvo, **trocas)
    for invalido in (
        type(alvo)("company", "nao-existe"),
        type(alvo)("pessoa", alvo.id),
    ):
        with pytest.raises(ExclusaoRecusada, match="Alvo"):
            apagar(saida, invalido)
    with pytest.raises(ExclusaoRecusada, match="não tem exclusão"):
        desfazer_exclusao(saida, WS_A, alvo, autor="Pessoa")
    assert retrato(saida / "banco") == antes


def test_banco_com_migracao_pendente_recusa_sem_migrar(saida, alvo):
    with closing(sqlite3.connect(saida / "banco" / "sift.sqlite3")) as con:
        con.execute("DELETE FROM schema_migracao WHERE versao LIKE '0020%'")
        con.commit()
    antes = retrato(saida / "banco")

    with pytest.raises(ExclusaoRecusada, match="migraç"):
        apagar(saida, alvo)

    assert retrato(saida / "banco") == antes


def test_desfazer_libera_e_nova_chave_nasce(saida, alvo):
    antiga = _chave(saida, alvo)
    apagar(saida, alvo)

    desfazer_exclusao(saida, WS_A, alvo, autor="Outra Pessoa")

    liberado, outro = _registros(saida)
    assert (liberado["desfeita_por"], bool(liberado["desfeita_em"])) == (
        "Outra Pessoa",
        True,
    )
    assert outro["desfeita_em"] is None  # liberar um não libera o outro
    arm = ArmazenamentoSqlite.abrir(saida / "banco")
    assert arm.evidencias.listar_alvos_apagados(WS_A) == {("establishment", UNIDADE)}
    nova = arm.chaves_de_marca.obter_ou_criar(WS_A, alvo.tipo, alvo.id)
    arm.fechar()
    assert nova != antiga
    assert onde_esta(saida / "banco") == set()


def test_runbook_restaurar_backup_antigo_exige_apagar_de_novo(saida, alvo, tmp_path):
    antigo = tmp_path / "backup-antigo"
    shutil.copytree(saida / "banco", antigo)
    apagar(saida, alvo)

    shutil.rmtree(saida / "banco")
    shutil.copytree(antigo, saida / "banco")
    assert onde_esta(saida / "banco") == ESPERADO
    apagar(saida, alvo)

    assert onde_esta(saida / "banco") == set()


# ---------------------------------------------------------------------- saída migrada

# Contatos do lead 1 do lote A da saída sintética, e os das outras lojas.
_DO_LEGADO = ("91234-5678", "912345678", "contato@loja-a", "contato%40loja-a")
_DE_OUTRAS = ("3456-7890", "loja@loja.example", "3222-1111", "vendas@loja-e")


def _valores_com(pasta: Path, agulhas: tuple[str, ...]) -> list[tuple[str, str, str]]:
    return sorted(
        (tabela, coluna, valor)
        for _, tabela, linha in linhas(pasta)
        for coluna, valor in linha.items()
        if isinstance(valor, str) and any(a in valor.casefold() for a in agulhas)
    )


def test_477_na_saida_migrada_o_contato_sai_e_o_das_outras_lojas_fica(
    tmp_path, monkeypatch
):
    """A migração grava o contato em observação sem alvo (ADR 0010, regra 3)."""
    monkeypatch.setattr(empresas, "_sufixos_publicos", sufixos_da_saida_sintetica)
    sintetica = construir_saida(tmp_path)
    migrar(sintetica.pasta, backup=tmp_path / "backup.tar.gz")
    pasta = pasta_do_banco(sintetica.pasta)
    with closing(sqlite3.connect(pasta / "sift.sqlite3")) as con:
        [(company,)] = con.execute(
            "SELECT company_id FROM migracao_lead WHERE origem = ? AND id_legado = '1'",
            (sintetica.lote_a,),
        ).fetchall()
        assert con.execute(
            "SELECT count(*) FROM field_observation"
            " WHERE campo IN ('telefone', 'email') AND alvo_tipo IS NOT NULL"
        ).fetchone() == (0,)
    das_outras = _valores_com(pasta, _DE_OUTRAS)
    assert _valores_com(pasta, _DO_LEGADO) and das_outras

    feito = apagar_contato(
        sintetica.pasta,
        WORKSPACE_BETA,
        Alvo("company", company),
        autor="Pessoa",
        confirmar=True,
    )

    assert _valores_com(pasta, _DO_LEGADO) == []
    assert _valores_com(pasta, _DE_OUTRAS) == das_outras
    assert (feito.confirmado, feito.outros_alvos) == (True, ())
    assert feito.paginas == 1


# ---------------------------------------------------------------------- pela CLI


def _cli(saida, alvo, *extras, comando="apagar-contato", trocas=()):
    opcoes = {
        "--saida": str(saida),
        "--workspace": WS_A,
        "--alvo-tipo": alvo.tipo,
        "--alvo-id": alvo.id,
        "--autor": "Pessoa",
        **dict(trocas),
    }
    argumentos = [x for par in opcoes.items() for x in par]
    return cli.main([comando, *argumentos, *extras])


def test_477_cli_simula_apaga_repete_e_desfaz(saida, alvo, capsys, caplog):
    caplog.set_level(logging.DEBUG)
    antes = retrato(saida / "banco")
    lido = []

    def rodar(*extras, codigo=0, comando="apagar-contato"):
        assert _cli(saida, alvo, *extras, comando=comando) == codigo
        saidas = capsys.readouterr()
        lido.append(saidas.out + saidas.err)
        return lido[-1]

    simulado = rodar()
    assert retrato(saida / "banco") == antes
    assert "Simulação: nada mudou" in simulado and "outros_alvos=1" in simulado
    assert f"outro alvo com o mesmo contato: establishment {UNIDADE}\n" in simulado
    assert "Exclusão concluída." in rodar("--confirmar")
    assert onde_esta(saida / "banco") == set()
    assert "O alvo já está excluído" in rodar("--confirmar")
    assert "Exclusão desfeita" in rodar(comando="desfazer-exclusao")
    assert "não tem exclusão para desfazer" in rodar(
        codigo=1, comando="desfazer-exclusao"
    )
    assert not tem_contato("".join(lido) + caplog.text)


def test_477_cli_lista_os_arquivos_com_o_contato_sem_apagar(saida, alvo, capsys):
    (saida / "exportacoes").mkdir()
    (saida / "resultado.json").write_text(json.dumps({"fone": TEL}), "utf-8")
    (saida / "exportacoes" / "leads.csv.gz").write_bytes(gzip.compress(EMAIL.encode()))
    with zipfile.ZipFile(saida / "exportacoes" / "leads.xlsx", "w") as pacote:
        pacote.writestr("xl/sharedStrings.xml", f"<t>{TEL}</t>")
    (saida / "exportacoes" / f"{EMAIL}.txt").write_text("sem nada", "utf-8")
    (saida / "outro.txt").write_text("sem contato", "utf-8")
    b = Banco(saida / "banco", "b")
    b.listas.bloquear(
        WS_A,
        TipoDeBloqueio.TELEFONE,
        TEL,
        MotivoDoBloqueio.PEDIDO_DO_CONTATO,
        autor="Pessoa",
    )
    b.arm.fechar()
    inventario = sorted(p for p in saida.rglob("*") if "banco" not in p.parts)

    assert _cli(saida, alvo) == 0

    texto = capsys.readouterr().out
    listados = [x for x in texto.splitlines() if x.startswith("arquivo com o contato")]
    assert [x.rsplit(": ", 1)[1] for x in listados] == [
        "exportacoes/[contato apagado].txt",
        "exportacoes/leads.csv.gz",
        "exportacoes/leads.xlsx",
        "resultado.json",
    ]
    assert "O bloqueio desse contato continua valendo" in texto
    assert not tem_contato(texto)
    assert sorted(p for p in saida.rglob("*") if "banco" not in p.parts) == inventario


@pytest.mark.parametrize(
    "trocas, motivo",
    [
        ({"--alvo-tipo": TEL}, "o tipo é company ou establishment"),
        ({"--alvo-id": TEL}, "Alvo não encontrado neste Workspace"),
        ({"--workspace": f"ws {TEL}"}, "workspace_id inválido"),
        ({"--autor": "  "}, "Informe o autor"),
        ({"--autor": f"Pessoa {TEL}"}, "O autor não pode conter o contato"),
        ({"--saida": "pasta-sem-banco"}, "O banco não existe nessa pasta"),
    ],
)
def test_477_cli_recusa_com_motivo_e_sem_repetir_a_entrada(
    saida, alvo, capsys, trocas, motivo
):
    antes = retrato(saida / "banco")

    assert _cli(saida, alvo, "--confirmar", trocas=trocas) == 1

    erro = capsys.readouterr().err
    assert erro.startswith("Exclusão recusada: ") and motivo in erro
    assert not tem_contato(erro)
    assert retrato(saida / "banco") == antes


@pytest.mark.parametrize(
    "extras", [[TEL], [f"--confirmar={TEL}"], ["--conf"], ["--telefone", TEL]]
)
def test_477_cli_argumento_inesperado_nao_e_repetido(saida, alvo, capsys, extras):
    antes = retrato(saida / "banco")

    with pytest.raises(SystemExit) as saiu:
        _cli(saida, alvo, *extras)

    erro = capsys.readouterr().err
    assert saiu.value.code == 2 and "argumentos inválidos" in erro
    assert not tem_contato(erro)
    assert retrato(saida / "banco") == antes


def test_477_cli_recusa_com_a_aplicacao_aberta(saida, alvo, capsys):
    outra = ArmazenamentoSqlite.abrir(saida / "banco")
    try:
        assert _cli(saida, alvo, "--confirmar") == 1
    finally:
        outra.fechar()
    assert "Pare a aplicação e repita; nada mudou" in capsys.readouterr().err


def test_477_cli_queda_no_meio_orienta_repetir(saida, alvo, monkeypatch, capsys):
    def cai(*_args, **_kwargs):
        raise OSError(f"disco cheio perto de {TEL}")

    monkeypatch.setattr(ObservacoesSqlite, "descartar_por_exclusao", cai)
    assert _cli(saida, alvo, "--confirmar") == 1
    erro = capsys.readouterr().err
    assert "A exclusão falhou (OSError). Repita o comando." in erro
    assert not tem_contato(erro)
    monkeypatch.undo()
    assert _cli(saida, alvo, comando="desfazer-exclusao") == 1
    assert "A exclusão do alvo está incompleta" in capsys.readouterr().err
    assert _cli(saida, alvo, "--confirmar") == 0


def test_477_cli_ajuda_lista_os_dois_comandos(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    ajuda = capsys.readouterr().out
    assert "apagar-contato" in ajuda and "desfazer-exclusao" in ajuda
    with pytest.raises(SystemExit):
        cli.main(["apagar-contato", "--help"])
    assert "--confirmar" in capsys.readouterr().out
