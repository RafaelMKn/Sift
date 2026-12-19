"""Canário 23: arquivo neutro; o canário está no corpo do PR (sem `Closes #N`)."""


def test_canario_23_pr_neutro():
    assert 1 + 1 == 2
