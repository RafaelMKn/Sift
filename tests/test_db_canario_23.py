"""Canário 23: skip de teste de banco deve virar falha no CI."""

import pytest


@pytest.mark.db
def test_canario_23_skip_de_banco():
    pytest.skip("canário 23: um skip de banco reprova o CI")
