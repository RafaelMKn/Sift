"""Retenção do conteúdo de Snapshot sem referência (#118). Dados sintéticos, relógio injetado, sem sleep."""

import hashlib
import zlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.empresas import IdentidadeInvalida, ServicoEmpresas
from raio_x.erros import BancoOcupado, ErroPersistencia
from raio_x.observacoes import (
    PRAZO_MINIMO_PADRAO,
    ObservacaoInvalida,
    ResultadoRetencao,
    ServicoObservacoes,
    SourceOccurrence,
)
from sinteticos import INICIO, WS_A, WS_B

HORA = timedelta(hours=1)
VINTE_E_QUATRO = timedelta(hours=24)
VELHO = b"<html>conteudo sem referencia, gravado ha muito tempo</html>"
NOVO = b"<html>conteudo sem referencia, gravado ha pouco</html>"
COM_REFERENCIA = b"<html>conteudo com referencia</html>"


class Relogio:
    """Relógio manual: o teste decide o instante; nada espera de verdade."""

    def __init__(self, inicio: datetime = INICIO) -> None:
        self.agora = inicio

    def __call__(self) -> datetime:
        return self.agora

    def avancar(self, intervalo: timedelta) -> None:
        self.agora += intervalo


@dataclass
class Ambiente:
    pasta: Path
    relogio: Relogio
    armazenamento: ArmazenamentoSqlite
    observacoes: ServicoObservacoes
    ocorrencia: SourceOccurrence


def _abrir(pasta: Path, relogio: Relogio, busy_timeout_ms: int = 50):
    armazenamento = ArmazenamentoSqlite.abrir(pasta, busy_timeout_ms=busy_timeout_ms)
    servico = ServicoObservacoes(armazenamento.observacoes, agora=relogio)
    return armazenamento, servico


@pytest.fixture
def ambiente(tmp_path):
    relogio = Relogio()
    pasta = tmp_path / "dados"
    armazenamento, observacoes = _abrir(pasta, relogio)
    empresas = ServicoEmpresas(armazenamento.empresas, agora=relogio)
    ocorrencia = _ocorrencia(empresas, observacoes, WS_A)
    yield Ambiente(pasta, relogio, armazenamento, observacoes, ocorrencia)
    armazenamento.fechar()


def _ocorrencia(empresas, observacoes, ws, execucao="exec-1"):
    recurso = empresas.registrar_recurso(ws, "dominio", "example.com").entidade
    return observacoes.registrar_ocorrencia(
        ws,
        recurso,
        fonte="site",
        referencia_de_origem="https://example.com/contato",
        execucao=execucao,
        politica_fonte="politica-v1",
    ).entidade


def _falha(*args, **kwargs):
    raise ErroPersistencia("falha simulada na referência")


def _deixar_orfao(
    ambiente: Ambiente, conteudo: bytes, ocorrencia: SourceOccurrence | None = None
) -> None:
    """Grava o conteúdo e falha na referência, como numa queda entre os dois commits."""
    repo = ambiente.armazenamento.observacoes
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(repo, "inserir_snapshot", _falha)
        with pytest.raises(ErroPersistencia, match="falha simulada"):
            ambiente.observacoes.registrar_snapshot(
                ocorrencia.workspace_id if ocorrencia else WS_A,
                ocorrencia or ambiente.ocorrencia,
                conteudo,
                capturado_em=INICIO,
            )


def _guardados(armazenamento: ArmazenamentoSqlite, ws: str = WS_A) -> set[str]:
    linhas = armazenamento.snap.execute(
        "SELECT sha256 FROM conteudo WHERE workspace_id = ?", (ws,)
    )
    return {linha[0] for linha in linhas}


def _sha(conteudo: bytes) -> str:
    return hashlib.sha256(conteudo).hexdigest()


# ---------------------------------------------------------------- critérios 2 e 4
def test_conteudo_sem_referencia_antigo_sai_e_o_novo_fica_com_a_metrica(ambiente):
    o = ambiente.observacoes
    o.registrar_snapshot(WS_A, ambiente.ocorrencia, COM_REFERENCIA, capturado_em=INICIO)
    _deixar_orfao(ambiente, VELHO)
    ambiente.relogio.avancar(VINTE_E_QUATRO - HORA)
    _deixar_orfao(ambiente, NOVO)
    ambiente.relogio.avancar(2 * HORA)  # VELHO tem 25 h; NOVO tem 2 h

    resultado = o.coletar_conteudo_sem_referencia(WS_A)

    assert resultado == ResultadoRetencao(
        conteudos_removidos=1,
        bytes_removidos=len(VELHO),
        bytes_armazenados_liberados=len(zlib.compress(VELHO)),
    )
    assert _guardados(ambiente.armazenamento) == {_sha(COM_REFERENCIA), _sha(NOVO)}


def test_a_metrica_soma_todos_os_removidos_e_a_segunda_execucao_nao_remove_nada(
    ambiente,
):
    _deixar_orfao(ambiente, VELHO)
    _deixar_orfao(ambiente, NOVO)
    ambiente.relogio.avancar(2 * VINTE_E_QUATRO)

    resultado = ambiente.observacoes.coletar_conteudo_sem_referencia(WS_A)

    assert resultado.conteudos_removidos == 2
    assert resultado.bytes_removidos == len(VELHO) + len(NOVO)
    assert resultado.bytes_armazenados_liberados == len(zlib.compress(VELHO)) + len(
        zlib.compress(NOVO)
    )
    assert _guardados(ambiente.armazenamento) == set()
    vazio = ambiente.observacoes.coletar_conteudo_sem_referencia(WS_A)
    assert vazio == ResultadoRetencao(0, 0, 0)


@pytest.mark.parametrize(
    ("idade", "removido"),
    [
        (VINTE_E_QUATRO - timedelta(microseconds=1), False),
        (VINTE_E_QUATRO, False),  # exatamente no prazo: ainda não é "mais antigo"
        (VINTE_E_QUATRO + timedelta(microseconds=1), True),
    ],
)
def test_o_limite_do_prazo_so_remove_o_que_e_mais_antigo_que_ele(
    ambiente, idade, removido
):
    _deixar_orfao(ambiente, VELHO)
    ambiente.relogio.avancar(idade)
    resultado = ambiente.observacoes.coletar_conteudo_sem_referencia(
        WS_A, prazo_minimo=VINTE_E_QUATRO
    )
    assert (resultado.conteudos_removidos == 1) is removido
    assert (_sha(VELHO) in _guardados(ambiente.armazenamento)) is not removido


def test_o_prazo_padrao_e_de_24_horas(ambiente):
    assert PRAZO_MINIMO_PADRAO == VINTE_E_QUATRO
    _deixar_orfao(ambiente, VELHO)
    ambiente.relogio.avancar(VINTE_E_QUATRO - HORA)
    assert (
        ambiente.observacoes.coletar_conteudo_sem_referencia(WS_A).conteudos_removidos
        == 0
    )
    ambiente.relogio.avancar(2 * HORA)
    assert (
        ambiente.observacoes.coletar_conteudo_sem_referencia(WS_A).conteudos_removidos
        == 1
    )


def test_prazo_zero_e_aceito_e_remove_o_conteudo_sem_referencia_criado_antes_do_instante(
    ambiente,
):
    _deixar_orfao(ambiente, NOVO)
    ambiente.relogio.avancar(timedelta(microseconds=1))
    resultado = ambiente.observacoes.coletar_conteudo_sem_referencia(
        WS_A, prazo_minimo=timedelta(0)
    )
    assert resultado.conteudos_removidos == 1


# ---------------------------------------------------------------- critério 1
def test_conteudo_com_referencia_nunca_sai_por_mais_antigo_que_seja(ambiente):
    o = ambiente.observacoes
    primeiro = o.registrar_snapshot(
        WS_A, ambiente.ocorrencia, COM_REFERENCIA, capturado_em=INICIO
    ).entidade
    ambiente.relogio.avancar(100 * VINTE_E_QUATRO)

    resultado = o.coletar_conteudo_sem_referencia(WS_A, prazo_minimo=timedelta(0))

    assert resultado.conteudos_removidos == 0
    assert o.ler_conteudo(WS_A, primeiro.snapshot_id) == COM_REFERENCIA


def test_o_mesmo_conteudo_em_dois_snapshots_fica_enquanto_houver_um(ambiente):
    o = ambiente.observacoes
    segunda = _ocorrencia(
        ServicoEmpresas(ambiente.armazenamento.empresas, agora=ambiente.relogio),
        o,
        WS_A,
        execucao="exec-2",
    )
    for ocorrencia in (ambiente.ocorrencia, segunda):
        o.registrar_snapshot(WS_A, ocorrencia, COM_REFERENCIA, capturado_em=INICIO)
    ambiente.relogio.avancar(5 * VINTE_E_QUATRO)
    assert o.coletar_conteudo_sem_referencia(WS_A).conteudos_removidos == 0
    assert _guardados(ambiente.armazenamento) == {_sha(COM_REFERENCIA)}


def test_gravacao_concorrente_que_reaproveita_o_conteudo_antigo_nao_o_perde(
    ambiente, monkeypatch
):
    """B reaproveita um conteúdo sem referência já vencido e está no meio da gravação quando A tenta coletar."""
    _deixar_orfao(ambiente, VELHO)
    ambiente.relogio.avancar(10 * VINTE_E_QUATRO)
    outra, servico_b = _abrir(ambiente.pasta, ambiente.relogio)
    repo_b = outra.observacoes
    original = repo_b.inserir_snapshot
    tentativas: list[str] = []

    def referencia_de_b(*args, **kwargs):
        # O conteúdo de B já foi reaproveitado e a referência ainda não foi publicada.
        with pytest.raises(BancoOcupado):
            ambiente.observacoes.coletar_conteudo_sem_referencia(WS_A)
        tentativas.append("coleta recusada durante a gravação")
        return original(*args, **kwargs)

    monkeypatch.setattr(repo_b, "inserir_snapshot", referencia_de_b)
    try:
        gravado = servico_b.registrar_snapshot(
            WS_A, ambiente.ocorrencia, VELHO, capturado_em=INICIO
        )
        assert gravado.criada
        assert tentativas == ["coleta recusada durante a gravação"]
        assert _guardados(ambiente.armazenamento) == {_sha(VELHO)}

        resultado = ambiente.observacoes.coletar_conteudo_sem_referencia(WS_A)

        assert resultado.conteudos_removidos == 0
        snapshot_id = gravado.entidade.snapshot_id
        assert servico_b.ler_conteudo(WS_A, snapshot_id) == VELHO
        assert ambiente.observacoes.ler_conteudo(WS_A, snapshot_id) == VELHO
    finally:
        outra.fechar()


def test_gravacao_que_chega_durante_a_coleta_espera_e_nunca_fica_sem_conteudo(
    ambiente, monkeypatch
):
    """A coleta já leu as referências e vai remover; a gravação de B é recusada e, refeita, regrava o conteúdo."""
    _deixar_orfao(ambiente, VELHO)
    ambiente.relogio.avancar(10 * VINTE_E_QUATRO)
    outra, servico_b = _abrir(ambiente.pasta, ambiente.relogio)
    ocorridos: list[str] = []

    def gravacao_de_b_no_meio_da_coleta() -> None:
        with pytest.raises(BancoOcupado):
            servico_b.registrar_snapshot(
                WS_A, ambiente.ocorrencia, VELHO, capturado_em=INICIO
            )
        ocorridos.append("gravação recusada durante a coleta")

    monkeypatch.setattr(
        ambiente.armazenamento,
        "_snap",
        _Espia(ambiente.armazenamento.snap, gravacao_de_b_no_meio_da_coleta),
    )
    try:
        resultado = ambiente.observacoes.coletar_conteudo_sem_referencia(WS_A)
        assert ocorridos == ["gravação recusada durante a coleta"]
        assert resultado.conteudos_removidos == 1
        assert _guardados(outra) == set()

        refeito = servico_b.registrar_snapshot(
            WS_A, ambiente.ocorrencia, VELHO, capturado_em=INICIO
        )

        assert refeito.criada
        assert servico_b.ler_conteudo(WS_A, refeito.entidade.snapshot_id) == VELHO
    finally:
        outra.fechar()


class _Espia:
    """Delega à conexão real e roda `ao_remover` antes da primeira remoção em lote."""

    def __init__(self, real, ao_remover) -> None:
        self._real = real
        self._ao_remover = ao_remover

    def executemany(self, sql, parametros):
        if sql.lstrip().startswith("DELETE") and self._ao_remover:
            ao_remover, self._ao_remover = self._ao_remover, None
            ao_remover()
        return self._real.executemany(sql, parametros)

    def __getattr__(self, nome):
        return getattr(self._real, nome)


def test_falha_na_referencia_desfaz_a_trava_e_o_armazenamento_segue_utilizavel(
    ambiente,
):
    _deixar_orfao(ambiente, VELHO)
    assert not ambiente.armazenamento.tx.in_transaction
    assert not ambiente.armazenamento.snap.in_transaction
    gravado = ambiente.observacoes.registrar_snapshot(
        WS_A, ambiente.ocorrencia, VELHO, capturado_em=INICIO
    )
    assert gravado.criada
    assert (
        ambiente.observacoes.ler_conteudo(WS_A, gravado.entidade.snapshot_id) == VELHO
    )


def test_falha_ao_remover_nao_remove_nada_e_libera_as_travas(ambiente, monkeypatch):
    _deixar_orfao(ambiente, VELHO)
    ambiente.relogio.avancar(10 * VINTE_E_QUATRO)

    def falha() -> None:
        raise ErroPersistencia("falha simulada na remoção")

    monkeypatch.setattr(
        ambiente.armazenamento, "_snap", _Espia(ambiente.armazenamento.snap, falha)
    )
    with pytest.raises(ErroPersistencia, match="falha simulada"):
        ambiente.observacoes.coletar_conteudo_sem_referencia(WS_A)
    assert _guardados(ambiente.armazenamento) == {_sha(VELHO)}
    assert not ambiente.armazenamento.tx.in_transaction
    assert not ambiente.armazenamento.snap.in_transaction
    assert (
        ambiente.observacoes.coletar_conteudo_sem_referencia(WS_A).conteudos_removidos
        == 1
    )


# ---------------------------------------------------------------- Workspace e dado ilegível
def test_a_coleta_de_um_workspace_nao_toca_o_conteudo_de_outro(ambiente):
    empresas = ServicoEmpresas(ambiente.armazenamento.empresas, agora=ambiente.relogio)
    de_b = _ocorrencia(empresas, ambiente.observacoes, WS_B)
    _deixar_orfao(ambiente, VELHO)
    _deixar_orfao(ambiente, VELHO, ocorrencia=de_b)
    ambiente.relogio.avancar(10 * VINTE_E_QUATRO)

    resultado = ambiente.observacoes.coletar_conteudo_sem_referencia(WS_A)

    assert resultado.conteudos_removidos == 1
    assert _guardados(ambiente.armazenamento, WS_A) == set()
    assert _guardados(ambiente.armazenamento, WS_B) == {_sha(VELHO)}


def test_conteudo_com_referencia_em_outro_workspace_nao_protege_o_orfao_deste(
    ambiente,
):
    empresas = ServicoEmpresas(ambiente.armazenamento.empresas, agora=ambiente.relogio)
    de_b = _ocorrencia(empresas, ambiente.observacoes, WS_B)
    ambiente.observacoes.registrar_snapshot(WS_B, de_b, VELHO, capturado_em=INICIO)
    _deixar_orfao(ambiente, VELHO)
    ambiente.relogio.avancar(10 * VINTE_E_QUATRO)

    resultado = ambiente.observacoes.coletar_conteudo_sem_referencia(WS_A)

    assert resultado.conteudos_removidos == 1
    assert _guardados(ambiente.armazenamento, WS_B) == {_sha(VELHO)}


@pytest.mark.parametrize("criado_em", ["ontem", "2026-12-01T12:00:00"])
def test_conteudo_com_data_ilegivel_ou_sem_fuso_nunca_e_removido(ambiente, criado_em):
    conteudo = b"<html>data ilegivel</html>"
    ambiente.armazenamento.snap.execute(
        "INSERT INTO conteudo (workspace_id, sha256, tamanho, dados, criado_em) VALUES (?, ?, ?, ?, ?)",
        (WS_A, _sha(conteudo), len(conteudo), zlib.compress(conteudo), criado_em),
    )
    ambiente.relogio.avancar(100 * VINTE_E_QUATRO)

    resultado = ambiente.observacoes.coletar_conteudo_sem_referencia(
        WS_A, prazo_minimo=timedelta(0)
    )

    assert resultado.conteudos_removidos == 0
    assert _guardados(ambiente.armazenamento) == {_sha(conteudo)}


# ---------------------------------------------------------------- critério 3
@pytest.mark.parametrize(
    ("prazo", "motivo"),
    [
        (None, "obrigatório"),
        (timedelta(seconds=-1), "negativo"),
        (timedelta(microseconds=-1), "negativo"),
        (timedelta.max, "grande demais"),
        ("24h", "timedelta"),
        (24, "timedelta"),
        (86400.0, "timedelta"),
        (True, "timedelta"),
        (b"24", "timedelta"),
    ],
)
def test_prazo_ausente_negativo_ou_invalido_e_recusado_e_nada_e_apagado(
    ambiente, prazo, motivo
):
    _deixar_orfao(ambiente, VELHO)
    ambiente.relogio.avancar(1000 * VINTE_E_QUATRO)
    antes = _guardados(ambiente.armazenamento)

    with pytest.raises(ObservacaoInvalida, match=f"prazo mínimo.*{motivo}"):
        ambiente.observacoes.coletar_conteudo_sem_referencia(WS_A, prazo_minimo=prazo)

    assert antes == {_sha(VELHO)}
    assert _guardados(ambiente.armazenamento) == antes


@pytest.mark.parametrize("workspace", ["", "com espaço", None])
def test_workspace_invalido_e_recusado_sem_apagar(ambiente, workspace):
    _deixar_orfao(ambiente, VELHO)
    ambiente.relogio.avancar(1000 * VINTE_E_QUATRO)
    with pytest.raises(IdentidadeInvalida, match="workspace_id"):
        ambiente.observacoes.coletar_conteudo_sem_referencia(workspace)
    assert _guardados(ambiente.armazenamento) == {_sha(VELHO)}


def test_relogio_sem_fuso_e_recusado_sem_apagar(ambiente):
    _deixar_orfao(ambiente, VELHO)
    servico = ServicoObservacoes(
        ambiente.armazenamento.observacoes, agora=lambda: datetime(2030, 1, 1)
    )
    with pytest.raises(ObservacaoInvalida, match="fuso horário"):
        servico.coletar_conteudo_sem_referencia(WS_A, prazo_minimo=timedelta(0))
    assert _guardados(ambiente.armazenamento) == {_sha(VELHO)}


def test_o_instante_da_coleta_e_convertido_para_utc_antes_de_comparar(ambiente):
    _deixar_orfao(ambiente, VELHO)  # criado às 12:00 UTC
    # 30 h depois, escrito em -03:00 (09:00 do dia seguinte no relógio local).
    agora = (INICIO + timedelta(hours=30)).astimezone(timezone(timedelta(hours=-3)))
    servico = ServicoObservacoes(
        ambiente.armazenamento.observacoes, agora=lambda: agora
    )
    assert servico.coletar_conteudo_sem_referencia(WS_A).conteudos_removidos == 1
