"""A marca de `Referencia` é o valor vigente do dado: não sai no `repr` (#471)."""

from raio_x.qualificacao.tipos import Referencia, TipoDeReferencia


def test_issue_471_a_marca_da_referencia_nao_sai_no_repr():
    referencia = Referencia(TipoDeReferencia.CLAIM, "claim-1", "marca-sintetica")
    assert "marca-sintetica" not in repr(referencia)
    assert "claim-1" in repr(referencia)
    assert referencia != Referencia(TipoDeReferencia.CLAIM, "claim-1", "outra")
