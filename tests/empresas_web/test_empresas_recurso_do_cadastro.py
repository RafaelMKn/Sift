"""A página de onde vem o cadastro da RFB é a origem do dado, não um site da empresa (#355)."""

import pytest
from base_sintetica import AGORA, CNPJ_MATRIZ, CNPJ_RAIZ, company, unidade
from catalogo_sintetico import estabelecimento

from raio_x.catalogo import Estabelecimento, fonte_rfb
from raio_x.evidencias import ServicoEvidencias
from raio_x.execucao.cadastro import PAGINA_DA_FONTE, LinhaDoCadastro, registrar
from raio_x.web import empresas_leitura

pytestmark = pytest.mark.integracao
MES = f"{AGORA:%Y-%m}"
OUTROS_ENDERECOS = [
    PAGINA_DA_FONTE.rpartition("/")[0] + "/outro-conjunto",
    PAGINA_DA_FONTE + "/recurso",
]


@pytest.fixture
def empresa(base) -> str:
    """Uma empresa com o cadastro da matriz gravado pelo serviço de verdade."""
    id_ = base.empresa("Cadastro Exemplo", cnpj_raiz=CNPJ_RAIZ)
    local = base.unidade(id_, cnpj_completo=CNPJ_MATRIZ)
    linha = estabelecimento(1, cnpj=CNPJ_MATRIZ, situacao_cadastral="ativa")
    lida = LinhaDoCadastro(Estabelecimento(**linha), fonte_rfb(MES).fonte, MES)
    resultado = registrar(
        workspace_id=base.ws,
        alvo=unidade(local),
        execucao="exec-cadastro",
        ler_cadastro=lambda _cnpj: lida,
        empresas=base.empresas,
        observacoes=base.observacoes,
        evidencias=ServicoEvidencias(
            base._arm.evidencias,
            base._arm.observacoes,
            fonte_restrita=lambda _politica: False,
        ),
        fonte_restrita=lambda _politica: False,
        transacao=base._arm.execucao.transacao_atomica,
        agora=lambda: AGORA,
    )
    assert resultado.claims
    return id_


def _obter(cliente, id_):
    r = cliente.get(f"/api/empresas/{id_}")
    assert r.status_code == 200, r.text
    return r.json()


def _ler_de_endereco(base, id_: str, endereco: str) -> None:
    recurso = base.empresas.registrar_recurso(
        base.ws, "url_canonica", endereco
    ).entidade
    ocorrencia = base.observacoes.registrar_ocorrencia(
        base.ws,
        recurso,
        fonte="rfb",
        referencia_de_origem=endereco,
        execucao="exec-outro",
        politica_fonte="Dados abertos RFB/CNPJ",
    ).entidade
    snapshot = base.observacoes.registrar_snapshot(
        base.ws, ocorrencia, endereco.encode(), capturado_em=AGORA
    ).entidade
    base.observacoes.registrar_observacao(
        base.ws,
        snapshot=snapshot,
        ocorrencia=ocorrencia,
        recurso=recurso,
        campo="email",
        valor="contato@example.com",
        versao_extracao="1",
        lido_em=AGORA,
        alvo=company(id_),
    )


def test_so_a_pagina_do_cadastro_fica_fora_dos_recursos(base, cliente, empresa) -> None:
    assert _obter(cliente, empresa)["recursos"] == []
    base.ler(company(empresa), telefone="(11) 5555-0101", dominio="example.com")
    for endereco in OUTROS_ENDERECOS:
        _ler_de_endereco(base, empresa, endereco)
    assert [(r["tipo"], r["valor"]) for r in _obter(cliente, empresa)["recursos"]] == [
        ("dominio", "example.com"),
        *(("url_canonica", endereco) for endereco in OUTROS_ENDERECOS),
    ]


def test_o_resto_da_resposta_nao_muda(cliente, empresa, monkeypatch) -> None:
    com_a_regra = _obter(cliente, empresa)
    monkeypatch.setattr(empresas_leitura, "_PAGINA_DO_CADASTRO", "")
    sem_a_regra = _obter(cliente, empresa)

    (listado,) = sem_a_regra.pop("recursos")
    assert listado["valor"] == PAGINA_DA_FONTE
    assert com_a_regra.pop("recursos") == []
    assert com_a_regra == sem_a_regra
    (uf,) = com_a_regra["uf"]["leituras"]
    assert (uf["valor"], uf["fonte"], uf["lido_em"]) == (
        "RJ",
        "rfb",
        f"{MES}-01T00:00:00+00:00",
    )


def test_o_link_da_fonte_continua_na_evidencia(base, empresa) -> None:
    links = base._arm.tx.execute("SELECT DISTINCT url_origem FROM claim_evidence")
    assert [link for (link,) in links] == [PAGINA_DA_FONTE]


def test_o_endereco_ignorado_e_o_do_cadastro() -> None:
    """A `web` não importa o cadastro, que depende do catálogo; o endereço está nos dois lugares."""
    assert empresas_leitura._PAGINA_DO_CADASTRO == PAGINA_DA_FONTE
