import pytest
from claims_site_sinteticos import abrir


@pytest.fixture(params=["memoria", "sqlite"])
def banco(request, tmp_path):
    montado = abrir(request.param, tmp_path)
    yield montado
    montado.sqlite.fechar()
