"""A decisão de pedir página nova só nasce de um descarte comprovado."""

import pytest
from analise_sintetica import criar, pagina
from raio_x.erros import (
    ConteudoAlterado,
    ConteudoVencido,
    ConteudoAusente,
    ConteudoIlegivel,
)


@pytest.mark.parametrize(
    "erro", [ConteudoVencido, ConteudoAlterado, ConteudoAusente, ConteudoIlegivel]
)
def test_reanalise_sem_bytes_nao_inventa_evidencia(monkeypatch, erro):
    p = criar(pagina())

    def indisponivel(*_):
        raise erro("texto que não deve sair")

    with monkeypatch.context() as mp:
        mp.setattr(p.arm, "ler_conteudo", indisponivel)
        item = p.preparar_analise()
    if erro is ConteudoVencido:
        assert item.resultado.codigo == "conteudo_vencido"
        assert item.resultado.estado == "precisa_nova_leitura"
    else:
        assert item.resultado.estado == "falhou"
        assert item.resultado.codigo == erro.codigo
    assert item.resultado.encerra
    assert not p.arm.itens and not p.arm.observacoes and item.conteudo is None
    assert p.preparar_analise().resultado.estado == "concluido"
