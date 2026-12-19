"""A ligação das portas ao adaptador SQLite é feita pela cli, por injeção (#102)."""

import pytest

from raio_x import cli
from raio_x.erros import ErroPersistencia
from sinteticos import CNPJ_MATRIZ, CNPJ_RAIZ_NORTE_SUL, INICIO, WS_A


def test_ligar_persistencia_injeta_o_adaptador_nos_servicos(tmp_path):
    persistencia = cli.ligar_persistencia(tmp_path / "dados")
    try:
        empresa = persistencia.empresas.registrar_company(
            WS_A, "Empresa Exemplo", cnpj_raiz=CNPJ_RAIZ_NORTE_SUL
        )
        unidade = persistencia.empresas.registrar_estabelecimento(
            WS_A, empresa.entidade.company_id, cnpj_completo=CNPJ_MATRIZ
        )
        recurso = persistencia.empresas.registrar_recurso(
            WS_A, "dominio", "example.com"
        ).entidade
        ocorrencia = persistencia.observacoes.registrar_ocorrencia(
            WS_A,
            recurso,
            fonte="site",
            referencia_de_origem="https://example.com/",
            execucao="exec-1",
            politica_fonte="politica-v1",
        ).entidade
        snapshot = persistencia.observacoes.registrar_snapshot(
            WS_A, ocorrencia, b"conteudo", capturado_em=INICIO
        ).entidade
        assert (
            persistencia.observacoes.ler_conteudo(WS_A, snapshot.snapshot_id)
            == b"conteudo"
        )
        assert unidade.criada
    finally:
        persistencia.fechar()
    # Fechado, o acesso é recusado com motivo, e reabrir reencontra os dados.
    with pytest.raises(ErroPersistencia):
        persistencia.empresas.obter_company(WS_A, empresa.entidade.company_id)
    reaberta = cli.ligar_persistencia(tmp_path / "dados")
    try:
        assert (
            reaberta.empresas.obter_company(WS_A, empresa.entidade.company_id)
            == empresa.entidade
        )
    finally:
        reaberta.fechar()


def test_persistencia_como_gerenciador_de_contexto_fecha_ao_sair(tmp_path):
    with cli.ligar_persistencia(tmp_path / "dados") as persistencia:
        persistencia.empresas.registrar_company(WS_A, "Empresa Exemplo")
    with pytest.raises(ErroPersistencia):
        persistencia.empresas.registrar_company(WS_A, "Outra")
