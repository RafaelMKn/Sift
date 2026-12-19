"""Critérios da #102: FieldObservation só se acrescenta; vínculo de origem obrigatório."""

import hashlib
import sqlite3
import zlib
from dataclasses import replace
from datetime import timedelta

import pytest

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.empresas import Alvo, IdentidadeInvalida
from raio_x.erros import (
    ConflitoDeIdentidade,
    ErroPersistencia,
    ReferenciaInexistente,
    RegistroImutavel,
)
from raio_x.observacoes import (
    ObservacaoInvalida,
    ServicoObservacoes,
    Snapshot,
    SourceOccurrence,
)
from sinteticos import (
    CNPJ_FILIAL,
    CNPJ_MATRIZ,
    CNPJ_RAIZ_NORTE_SUL,
    INICIO,
    WS_A,
    WS_B,
)

PAGINA = b"<html><body>Contato: (11) 5555-0101</body></html>"


def _preparar(servicos, ws=WS_A):
    """Uma empresa com duas unidades que compartilham o domínio, e uma leitura da página."""
    e, o = servicos.empresas, servicos.observacoes
    cid = e.registrar_company(
        ws, "Empresa Exemplo", cnpj_raiz=CNPJ_RAIZ_NORTE_SUL
    ).entidade.company_id
    matriz = e.registrar_estabelecimento(ws, cid, cnpj_completo=CNPJ_MATRIZ).entidade
    filial = e.registrar_estabelecimento(ws, cid, cnpj_completo=CNPJ_FILIAL).entidade
    recurso = e.registrar_recurso(ws, "dominio", "example.com").entidade
    ocorrencia = o.registrar_ocorrencia(
        ws,
        recurso,
        fonte="site",
        referencia_de_origem="https://example.com/contato",
        execucao="exec-1",
        politica_fonte="politica-v1",
    ).entidade
    snapshot = o.registrar_snapshot(
        ws, ocorrencia, PAGINA, capturado_em=INICIO
    ).entidade
    return cid, matriz, filial, recurso, ocorrencia, snapshot


def _observar(servicos, base, ws=WS_A, **extra):
    _, _, _, recurso, ocorrencia, snapshot = base
    argumentos = {
        "snapshot": snapshot,
        "ocorrencia": ocorrencia,
        "recurso": recurso,
        "campo": "telefone",
        "valor": "(11) 5555-0101",
        "versao_extracao": "1",
        "lido_em": INICIO,
    } | extra
    return servicos.observacoes.registrar_observacao(ws, **argumentos)


def test_duas_leituras_do_mesmo_campo_mantem_as_duas(servicos):
    base = _preparar(servicos)
    primeira = _observar(servicos, base, valor="(11) 5555-0101", lido_em=INICIO)
    segunda = _observar(
        servicos,
        base,
        valor="(11) 5555-0102",
        lido_em=INICIO + timedelta(days=1),
        versao_extracao="2",
    )
    assert primeira.criada and segunda.criada
    assert primeira.entidade.observation_id != segunda.entidade.observation_id
    lidas = servicos.observacoes.listar_observacoes(WS_A, campo="telefone")
    assert [o.valor for o in lidas] == ["(11) 5555-0101", "(11) 5555-0102"]
    # O vínculo de origem fica nas duas.
    for obs in lidas:
        assert (obs.snapshot_id, obs.occurrence_id) == (
            base[5].snapshot_id,
            base[4].occurrence_id,
        )
        assert (obs.recurso_tipo, obs.recurso_valor) == ("dominio", "example.com")
        assert obs.politica_fonte == "politica-v1"


def test_domínio_compartilhado_deixa_a_observacao_sem_alvo_sem_fundir_unidades(
    servicos,
):
    base = _preparar(servicos)
    sem_alvo = _observar(servicos, base).entidade
    assert sem_alvo.alvo is None
    para_filial = _observar(
        servicos, base, alvo=Alvo("establishment", base[2].establishment_id), valor="x"
    ).entidade
    para_empresa = _observar(
        servicos, base, alvo=Alvo("company", base[0]), valor="y"
    ).entidade
    assert para_filial.alvo == Alvo("establishment", base[2].establishment_id)
    assert para_empresa.alvo == Alvo("company", base[0])
    assert (
        servicos.empresas.obter_estabelecimento(WS_A, base[1].establishment_id)
        == base[1]
    )


def test_reenviar_a_mesma_observacao_e_idempotente(servicos):
    base = _preparar(servicos)
    tx = servicos.armazenamento.tx
    primeira = _observar(servicos, base, observation_id="obs-1")
    alteracoes = tx.total_changes
    segunda = _observar(servicos, base, observation_id="obs-1")
    assert primeira.criada and not segunda.criada
    assert segunda.entidade == primeira.entidade
    assert tx.total_changes == alteracoes


def test_observation_id_repetido_com_outro_valor_e_recusado_e_o_original_fica(servicos):
    base = _preparar(servicos)
    _observar(servicos, base, observation_id="obs-1", valor="original")
    with pytest.raises(RegistroImutavel):
        _observar(servicos, base, observation_id="obs-1", valor="outro")
    assert [o.valor for o in servicos.observacoes.listar_observacoes(WS_A)] == [
        "original"
    ]


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE field_observation SET valor = 'x'",
        "DELETE FROM field_observation",
        "UPDATE snapshot SET sha256 = 'x'",
        "DELETE FROM snapshot",
    ],
)
def test_o_proprio_banco_recusa_alterar_ou_apagar_observacao_e_snapshot(servicos, sql):
    _observar(servicos, _preparar(servicos))
    tx = servicos.armazenamento.tx
    with pytest.raises(sqlite3.IntegrityError, match="imutavel"):
        tx.execute(sql)
    assert tx.execute("SELECT count(*) FROM field_observation").fetchone()[0] == 1


def _com_snapshot_de_outra_ocorrencia(servicos, base):
    o = servicos.observacoes
    outra = o.registrar_ocorrencia(
        WS_A,
        base[3],
        fonte="site",
        referencia_de_origem="https://example.com/sobre",
        execucao="exec-1",
        politica_fonte="politica-v1",
    ).entidade
    return {"ocorrencia": outra}


@pytest.mark.parametrize(
    ("ajuste", "erro"),
    [
        (
            lambda s, b: {"snapshot": replace(b[5], snapshot_id="nao-existe")},
            ReferenciaInexistente,
        ),
        (
            lambda s, b: {"ocorrencia": replace(b[4], occurrence_id="nao-existe")},
            ReferenciaInexistente,
        ),
        (
            lambda s, b: {"recurso": replace(b[3], valor_canonico="outro.example.org")},
            ReferenciaInexistente,
        ),
        (_com_snapshot_de_outra_ocorrencia, ReferenciaInexistente),
        (lambda s, b: {"alvo": Alvo("company", "nao-existe")}, ReferenciaInexistente),
        (lambda s, b: {"alvo": Alvo("establishment", b[0])}, ReferenciaInexistente),
        (lambda s, b: {"snapshot": None}, ObservacaoInvalida),
        (lambda s, b: {"ocorrencia": None}, ObservacaoInvalida),
        (lambda s, b: {"recurso": None}, ObservacaoInvalida),
        (lambda s, b: {"campo": " "}, ObservacaoInvalida),
        (lambda s, b: {"valor": None}, ObservacaoInvalida),
        (lambda s, b: {"versao_extracao": ""}, ObservacaoInvalida),
        (lambda s, b: {"lido_em": INICIO.replace(tzinfo=None)}, ObservacaoInvalida),
        (lambda s, b: {"alvo": Alvo("outro", "x")}, IdentidadeInvalida),
    ],
)
def test_observacao_sem_origem_coerente_ou_invalida_falha_sem_gravar(
    servicos, ajuste, erro
):
    base = _preparar(servicos)
    with pytest.raises(erro):
        _observar(servicos, base, **ajuste(servicos, base))
    assert servicos.observacoes.listar_observacoes(WS_A) == []


def test_observacao_nao_atravessa_workspaces(servicos):
    base_a = _preparar(servicos, WS_A)
    _observar(servicos, base_a)
    # B não lê as observações de A, e não consegue gravar apontando para a origem de A.
    assert servicos.observacoes.listar_observacoes(WS_B) == []
    assert servicos.observacoes.ler_conteudo(WS_B, base_a[5].snapshot_id) is None
    with pytest.raises(ReferenciaInexistente):
        _observar(servicos, base_a, ws=WS_B)
    base_b = _preparar(servicos, WS_B)
    _observar(servicos, base_b, ws=WS_B, valor="só de B")
    assert [o.valor for o in servicos.observacoes.listar_observacoes(WS_A)] == [
        "(11) 5555-0101"
    ]
    assert [o.valor for o in servicos.observacoes.listar_observacoes(WS_B)] == [
        "só de B"
    ]
    with pytest.raises(ReferenciaInexistente):
        servicos.observacoes.registrar_ocorrencia(
            WS_B,
            replace(
                base_a[3],
                workspace_id=WS_B,
                valor_canonico="nao-registrado.example.org",
            ),
            fonte="site",
            referencia_de_origem="https://nao-registrado.example.org/",
            execucao="e",
            politica_fonte="p",
        )


def test_ocorrencia_idempotente_pela_chave_natural(servicos):
    base = _preparar(servicos)
    tx = servicos.armazenamento.tx
    alteracoes = tx.total_changes
    de_novo = servicos.observacoes.registrar_ocorrencia(
        WS_A,
        base[3],
        fonte="site",
        referencia_de_origem="https://example.com/contato",
        execucao="exec-1",
        politica_fonte="politica-v1",
    )
    assert not de_novo.criada and de_novo.entidade == base[4]
    assert tx.total_changes == alteracoes
    outra_execucao = servicos.observacoes.registrar_ocorrencia(
        WS_A,
        base[3],
        fonte="site",
        referencia_de_origem="https://example.com/contato",
        execucao="exec-2",
        politica_fonte="politica-v1",
    )
    assert outra_execucao.criada


def test_ocorrencia_com_a_chave_natural_e_outra_politica_e_conflito(servicos):
    base = _preparar(servicos)
    with pytest.raises(ConflitoDeIdentidade):
        servicos.observacoes.registrar_ocorrencia(
            WS_A,
            base[3],
            fonte="site",
            referencia_de_origem="https://example.com/contato",
            execucao="exec-1",
            politica_fonte="politica-v2",
        )


def test_snapshot_guarda_o_conteudo_em_arquivo_separado_e_e_idempotente(servicos):
    base = _preparar(servicos)
    o = servicos.observacoes
    assert o.ler_conteudo(WS_A, base[5].snapshot_id) == PAGINA
    assert base[5].sha256 == __import__("hashlib").sha256(PAGINA).hexdigest()
    assert base[5].tamanho == len(PAGINA)

    armazenamento = servicos.armazenamento
    alteracoes = (armazenamento.tx.total_changes, armazenamento.snap.total_changes)
    de_novo = o.registrar_snapshot(WS_A, base[4], PAGINA, capturado_em=INICIO)
    assert not de_novo.criada and de_novo.entidade == base[5]
    assert (
        armazenamento.tx.total_changes,
        armazenamento.snap.total_changes,
    ) == alteracoes
    # O conteúdo não está no arquivo transacional.
    tabelas_tx = {
        r[0]
        for r in armazenamento.tx.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    assert "conteudo" not in tabelas_tx
    assert (
        armazenamento.snap.execute("SELECT count(*) FROM conteudo").fetchone()[0] == 1
    )


def test_mesmo_conteudo_em_duas_ocorrencias_gera_dois_snapshots_e_um_conteudo(servicos):
    base = _preparar(servicos)
    o = servicos.observacoes
    outra = o.registrar_ocorrencia(
        WS_A,
        base[3],
        fonte="site",
        referencia_de_origem="https://example.com/contato",
        execucao="exec-2",
        politica_fonte="politica-v1",
    ).entidade
    segundo = o.registrar_snapshot(
        WS_A, outra, PAGINA, capturado_em=INICIO + timedelta(days=1)
    ).entidade
    assert (
        segundo.snapshot_id != base[5].snapshot_id and segundo.sha256 == base[5].sha256
    )
    assert (
        servicos.armazenamento.snap.execute("SELECT count(*) FROM conteudo").fetchone()[
            0
        ]
        == 1
    )
    assert o.ler_conteudo(WS_A, segundo.snapshot_id) == PAGINA


def test_conteudo_de_dois_workspaces_nao_e_compartilhado(servicos):
    base_a = _preparar(servicos, WS_A)
    base_b = _preparar(servicos, WS_B)
    assert base_a[5].sha256 == base_b[5].sha256
    assert (
        servicos.armazenamento.snap.execute("SELECT count(*) FROM conteudo").fetchone()[
            0
        ]
        == 2
    )


def test_snapshot_de_ocorrencia_inexistente_nao_deixa_conteudo_orfao(servicos):
    base = _preparar(servicos)
    inexistente = replace(base[4], occurrence_id="nao-existe")
    with pytest.raises(ReferenciaInexistente):
        servicos.observacoes.registrar_snapshot(
            WS_A, inexistente, b"outro conteudo", capturado_em=INICIO
        )
    snap = servicos.armazenamento.snap
    assert (
        snap.execute("SELECT count(*) FROM conteudo").fetchone()[0] == 1
    )  # só o da preparação


def test_falha_na_referencia_nao_apaga_o_conteudo_e_a_nova_tentativa_o_reaproveita(
    servicos, monkeypatch
):
    base = _preparar(servicos)
    repo = servicos.armazenamento.observacoes
    original = repo.inserir_snapshot

    def falha(*args, **kwargs):
        raise ErroPersistencia("falha simulada na referência")

    monkeypatch.setattr(repo, "inserir_snapshot", falha)
    novo = b"conteudo novo"
    with pytest.raises(ErroPersistencia):
        servicos.observacoes.registrar_snapshot(
            WS_A, base[4], novo, capturado_em=INICIO
        )
    snap = servicos.armazenamento.snap
    # O conteúdo fica: uma referência pendente de outra gravação pode depender dele.
    assert snap.execute("SELECT count(*) FROM conteudo").fetchone()[0] == 2
    monkeypatch.setattr(repo, "inserir_snapshot", original)
    refeito = servicos.observacoes.registrar_snapshot(
        WS_A, base[4], novo, capturado_em=INICIO
    )
    assert refeito.criada
    assert servicos.observacoes.ler_conteudo(WS_A, refeito.entidade.snapshot_id) == novo
    assert snap.execute("SELECT count(*) FROM conteudo").fetchone()[0] == 2
    assert servicos.observacoes.ler_conteudo(WS_A, base[5].snapshot_id) == PAGINA


def test_snapshot_confirmado_por_outra_gravacao_mantem_o_conteudo_quando_a_primeira_falha(
    servicos, tmp_path, monkeypatch
):
    """Duas conexões reais, ordem controlada: A grava o conteúdo, B o reaproveita, A falha e B confirma."""
    base = _preparar(servicos)
    novo = b"<html>conteudo gravado por duas conexoes</html>"
    sha = hashlib.sha256(novo).hexdigest()
    repo_a = servicos.armazenamento.observacoes

    with ArmazenamentoSqlite.abrir(tmp_path / "dados") as outra:
        servico_b = ServicoObservacoes(outra.observacoes)

        def falha_depois_de_b_reaproveitar_o_conteudo(*args, **kwargs):
            assert outra.observacoes.gravar_conteudo(WS_A, sha, novo, "agora") is False
            raise ErroPersistencia("falha simulada na referência de A")

        monkeypatch.setattr(
            repo_a, "inserir_snapshot", falha_depois_de_b_reaproveitar_o_conteudo
        )
        with pytest.raises(ErroPersistencia):
            servicos.observacoes.registrar_snapshot(
                WS_A, base[4], novo, capturado_em=INICIO
            )
        # B já reaproveitou o conteúdo; só publica a referência depois de A ter falhado.
        assert outra.observacoes.inserir_snapshot(
            WS_A,
            "snapshot-de-b",
            base[4].occurrence_id,
            sha,
            len(novo),
            INICIO.isoformat(),
            INICIO.isoformat(),
        )
        assert servico_b.ler_conteudo(WS_A, "snapshot-de-b") == novo
        assert servicos.observacoes.ler_conteudo(WS_A, "snapshot-de-b") == novo


def test_leitura_confere_o_sha256_e_recusa_conteudo_corrompido(servicos):
    base = _preparar(servicos)
    snap = servicos.armazenamento.snap
    snap.execute("DROP TRIGGER conteudo_imutavel")
    snap.execute("UPDATE conteudo SET dados = ?", (zlib.compress(b"adulterado"),))
    with pytest.raises(ErroPersistencia) as erro:
        servicos.observacoes.ler_conteudo(WS_A, base[5].snapshot_id)
    assert "integridade" in str(erro.value)
    assert "adulterado" not in str(erro.value)


def test_leitura_recusa_referencia_sem_conteudo(servicos):
    base = _preparar(servicos)
    snap = servicos.armazenamento.snap
    snap.execute("DELETE FROM conteudo")
    with pytest.raises(ErroPersistencia) as erro:
        servicos.observacoes.ler_conteudo(WS_A, base[5].snapshot_id)
    assert "conteúdo" in str(erro.value)


def test_snapshot_com_conteudo_nao_binario_ou_data_sem_fuso_e_recusado(servicos):
    base = _preparar(servicos)
    o = servicos.observacoes
    with pytest.raises(ObservacaoInvalida):
        o.registrar_snapshot(WS_A, base[4], "texto", capturado_em=INICIO)  # type: ignore[arg-type]
    with pytest.raises(ObservacaoInvalida):
        o.registrar_snapshot(
            WS_A, base[4], b"x", capturado_em=INICIO.replace(tzinfo=None)
        )
    with pytest.raises(ObservacaoInvalida):
        o.registrar_snapshot(WS_A, base[4], b"", capturado_em=INICIO)


@pytest.mark.parametrize(
    "ajuste",
    [
        {"fonte": ""},
        {"referencia_de_origem": " "},
        {"execucao": ""},
        {"politica_fonte": ""},
    ],
)
def test_ocorrencia_com_campo_obrigatorio_vazio_e_recusada(servicos, ajuste):
    base = _preparar(servicos)
    argumentos = {
        "fonte": "site",
        "referencia_de_origem": "r",
        "execucao": "e",
        "politica_fonte": "p",
    } | ajuste
    with pytest.raises(ObservacaoInvalida):
        servicos.observacoes.registrar_ocorrencia(WS_A, base[3], **argumentos)


def test_ocorrencia_e_snapshot_sem_o_objeto_de_origem_sao_recusados(servicos):
    base = _preparar(servicos)
    o = servicos.observacoes
    with pytest.raises(ObservacaoInvalida):
        o.registrar_ocorrencia(
            WS_A,
            None,
            fonte="site",
            referencia_de_origem="r",
            execucao="e",
            politica_fonte="p",
        )
    with pytest.raises(ObservacaoInvalida):
        o.registrar_snapshot(WS_A, None, PAGINA, capturado_em=INICIO)
    assert base


def test_obter_observacao_por_id_respeita_o_workspace(servicos):
    base = _preparar(servicos)
    gravada = _observar(servicos, base, observation_id="obs-1").entidade
    assert servicos.observacoes.obter_observacao(WS_A, "obs-1") == gravada
    assert servicos.observacoes.obter_observacao(WS_A, "nao-existe") is None
    assert servicos.observacoes.obter_observacao(WS_B, "obs-1") is None


def _workspace_b_com_as_mesmas_chaves_locais(servicos, base_a):
    """B tem ocorrência e Snapshot com as mesmas chaves locais de A, mas política e conteúdo próprios."""
    repo = servicos.armazenamento.observacoes
    ocorrencia_a, snapshot_a = base_a[4], base_a[5]
    recurso_b = servicos.empresas.registrar_recurso(
        WS_B, "dominio", "example.com"
    ).entidade
    agora = INICIO.isoformat()
    repo.inserir_ocorrencia(
        WS_B,
        ocorrencia_a.occurrence_id,
        recurso_b.tipo,
        recurso_b.valor_canonico,
        ocorrencia_a.fonte,
        ocorrencia_a.referencia_de_origem,
        ocorrencia_a.execucao,
        "politica-de-b",
        agora,
    )
    conteudo = b"<html>pagina de B</html>"
    sha = hashlib.sha256(conteudo).hexdigest()
    repo.gravar_conteudo(WS_B, sha, conteudo, agora)
    repo.inserir_snapshot(
        WS_B,
        snapshot_a.snapshot_id,
        ocorrencia_a.occurrence_id,
        sha,
        len(conteudo),
        agora,
        agora,
    )
    ocorrencia_b = SourceOccurrence(
        **repo.obter_ocorrencia_por_chave(
            WS_B,
            ocorrencia_a.fonte,
            ocorrencia_a.referencia_de_origem,
            ocorrencia_a.execucao,
        )
    )
    snapshot_b = Snapshot(**repo.obter_snapshot(WS_B, snapshot_a.snapshot_id))
    return recurso_b, ocorrencia_b, snapshot_b


def test_observacao_com_origem_de_outro_workspace_e_recusada_mesmo_com_chaves_locais_iguais(
    servicos,
):
    base_a = _preparar(servicos, WS_A)
    _workspace_b_com_as_mesmas_chaves_locais(servicos, base_a)
    # As chaves locais existem em B, mas as entidades recebidas são de A.
    assert base_a[4].workspace_id == WS_A and base_a[5].workspace_id == WS_A
    with pytest.raises(ReferenciaInexistente):
        _observar(servicos, base_a, ws=WS_B)
    assert servicos.observacoes.listar_observacoes(WS_B) == []
    assert servicos.observacoes.listar_observacoes(WS_A) == []


def test_snapshot_e_ocorrencia_com_origem_de_outro_workspace_sao_recusados_sem_gravar(
    servicos,
):
    base_a = _preparar(servicos, WS_A)
    _workspace_b_com_as_mesmas_chaves_locais(servicos, base_a)
    snap_b = servicos.armazenamento.snap
    antes = snap_b.execute("SELECT count(*) FROM conteudo").fetchone()[0]
    with pytest.raises(ReferenciaInexistente):
        servicos.observacoes.registrar_snapshot(
            WS_B, base_a[4], b"outro conteudo", capturado_em=INICIO
        )
    with pytest.raises(ReferenciaInexistente):
        servicos.observacoes.registrar_ocorrencia(
            WS_B,
            base_a[3],
            fonte="site",
            referencia_de_origem="https://example.com/novo",
            execucao="exec-9",
            politica_fonte="politica-de-b",
        )
    assert snap_b.execute("SELECT count(*) FROM conteudo").fetchone()[0] == antes


def test_politica_da_observacao_vem_da_ocorrencia_gravada_e_nao_do_objeto_recebido(
    servicos,
):
    base_a = _preparar(servicos, WS_A)
    recurso_b, ocorrencia_b, snapshot_b = _workspace_b_com_as_mesmas_chaves_locais(
        servicos, base_a
    )
    forjada = replace(ocorrencia_b, politica_fonte="politica-forjada")
    gravada = servicos.observacoes.registrar_observacao(
        WS_B,
        snapshot=snapshot_b,
        ocorrencia=forjada,
        recurso=recurso_b,
        campo="telefone",
        valor="(11) 5555-0101",
        versao_extracao="1",
        lido_em=INICIO,
    ).entidade
    assert gravada.politica_fonte == "politica-de-b"
    assert gravada.workspace_id == WS_B
