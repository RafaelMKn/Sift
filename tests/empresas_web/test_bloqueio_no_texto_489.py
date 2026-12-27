"""#489: a regra de contato bloqueado em texto, fora do CSV da fila. Só dado sintético."""

import pytest
from test_dossie_431 import (
    BLOQUEADO,
    DOSSIE,
    FICHA,
    bloquear,
    cliente,
    ler,
    semear_contatos,
)

from raio_x.exportar import BloqueadosNoTexto
from raio_x.listas.bloqueio import TipoDeBloqueio
from raio_x.web import empresas_contatos


@pytest.fixture
def contatos(tmp_path):
    semear_contatos(tmp_path / "saida")
    bloquear(tmp_path / "saida", TipoDeBloqueio.TELEFONE, BLOQUEADO)
    return tmp_path / "saida"


@pytest.mark.parametrize("rota", [FICHA, DOSSIE])
def test_issue_489_regra_do_texto_montada_uma_vez_por_pedido(
    contatos, tmp_path, monkeypatch, rota
):
    montadas, textos = [], []

    class Contada(BloqueadosNoTexto):
        def __init__(self, *args):
            montadas.append(1)
            super().__init__(*args)

        def em(self, texto):
            textos.append(texto)
            return super().em(texto)

    monkeypatch.setattr(empresas_contatos, "BloqueadosNoTexto", Contada)
    with cliente(tmp_path, monkeypatch) as api:
        ler(api, rota)
        assert len(montadas) == 1 and len(textos) > 1
        ler(api, rota)
        assert len(montadas) == 2
