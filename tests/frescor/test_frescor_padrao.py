"""Configuração versionada que acompanha o pacote (#269)."""

import json
import tomllib
from pathlib import Path

from raio_x.frescor import CAMINHO_PADRAO, PoliticaFrescor

RAIZ = Path(__file__).resolve().parents[2]
PACOTE = RAIZ / "src" / "raio_x"


def test_configuracao_padrao_aplica_os_prazos_de_f2() -> None:
    politica = PoliticaFrescor.ler()
    assert politica.padrao == 7
    assert politica.versao == "f2"
    assert politica.prazo("cnpj", "rfb").dias == 45
    assert {*politica.campos.values(), *politica.fontes.values()} == {14, 30, 45}
    for campo, dias in (("cnpj", 30), ("telefone", 14), ("horario", 7)):
        assert politica.prazo(campo, "site").dias == dias
    assert json.loads(CAMINHO_PADRAO.read_text(encoding="utf-8"))["versao"] == (
        politica.versao
    )


def test_frescor_json_entra_no_package_data() -> None:
    pyproject = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))
    padroes = pyproject["tool"]["setuptools"]["package-data"]["raio_x"]
    cobertos = {a.resolve() for padrao in padroes for a in PACOTE.glob(padrao)}
    assert CAMINHO_PADRAO.resolve() in cobertos


def test_f2_vincula_nomes_e_prazos_a_rubricas_e_candidato() -> None:
    from dataclasses import fields

    from raio_x.discovery.candidato import Candidato
    from raio_x.execucao.cadastro import CAMPOS
    from raio_x.rubricas import rubrica_padrao

    rubrica = {
        campo
        for grupo in rubrica_padrao().grupos
        for eixo in grupo.eixos
        for campo in eixo.campos
    }
    cadastro = {"cnpj", "cnae_principal", "municipio_codigo", "municipio_nome", "uf"}
    assert cadastro <= {campo.name for campo in fields(Candidato)}
    assert cadastro | {"razao_social", "situacao_cadastral"} == set(CAMPOS)
    comerciais = {
        "email",
        "telefone",
        "perfil_social",
        "canal_de_atendimento",
        "descricao_institucional",
    }
    assert (
        comerciais
        | {"razao_social", "cnpj", "situacao_cadastral", "porte_rfb", "endereco"}
        <= rubrica
    )

    politica = PoliticaFrescor.ler()
    assert politica.versao == "f2"
    assert politica.campos == {
        **dict.fromkeys((*CAMPOS, "porte_rfb", "endereco"), 45),
        **dict.fromkeys((*comerciais, "evidencia_de_fit"), 14),
    }
    assert politica.fontes == {"site": 30}
    assert politica.prazo("endereco", "site").dias == 30


def test_padrao_maior_que_o_menor_campo_sem_fontes() -> None:
    import pytest

    from raio_x.frescor import ConfiguracaoDeFrescorInvalida

    dados = {"versao": "t", "campos": {"um": 5, "dois": 20}, "padrao": 6}
    with pytest.raises(ConfiguracaoDeFrescorInvalida, match="padrao"):
        PoliticaFrescor.carregar(dados)
    assert PoliticaFrescor.carregar({**dados, "padrao": 5}).fontes == {}


def test_fuso_que_nao_informa_deslocamento() -> None:
    from datetime import UTC, datetime, tzinfo

    import pytest

    from raio_x.frescor import FrescorRecusado

    class SemDeslocamento(tzinfo):
        def utcoffset(self, dt: datetime | None) -> None:
            return None

    agora = datetime(2026, 1, 1, tzinfo=UTC)
    invalido = agora.replace(tzinfo=SemDeslocamento())
    for coleta, atual in [(agora, invalido), (invalido, agora)]:
        with pytest.raises(FrescorRecusado) as erro:
            PoliticaFrescor.ler().avaliar("uf", "rfb", coletado_em=coleta, agora=atual)
        assert erro.value.codigo == "instante_sem_fuso"


def test_identidade_e_o_hash_sem_copia_profunda_ou_pickle() -> None:
    import copy
    import pickle

    import pytest

    politica = PoliticaFrescor.ler()
    assert politica.hash == PoliticaFrescor.ler().hash
    for operacao in (copy.deepcopy, pickle.dumps, hash):
        with pytest.raises(TypeError):
            operacao(politica)
