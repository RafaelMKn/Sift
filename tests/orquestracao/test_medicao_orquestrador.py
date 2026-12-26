"""Provas da bancada de medição do orquestrador (#51), com processos e dados sintéticos."""

from dataclasses import replace
from pathlib import Path

import pytest
from orquestrador import antes_depois, medir
from orquestrador.bancada import (
    Fase,
    ProcessoFalhou,
    _executar_contando,
    _servico,
    cada_execucao_uma_vez,
    contar,
    disputar_tokens,
    dominios_ficticios,
    preparar,
    rodar,
    teto_respeitado,
)
from orquestrador.sintetico import Servidor, gerar

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.orquestracao import OrquestracaoInvalida

pytestmark = pytest.mark.serie  # abre vários processos

SEMENTE = 51
MIB_10 = 10 * 1024 * 1024
VOLATEIS = ("pico_comprometido",)


def _fase(pasta: Path, **campos) -> Fase:
    pasta.mkdir(exist_ok=True)
    return Fase(str(pasta), SEMENTE, 1, **campos)


def _medir(fase: Fase) -> dict:
    preparar(fase)
    rodar(fase)
    return contar(fase)


def _estaveis(contagens: dict) -> dict:
    return {k: v for k, v in contagens.items() if k not in VOLATEIS}


def test_amostra_sai_da_semente_e_recusa_tamanho_zero():
    assert gerar(SEMENTE, 1) == gerar(SEMENTE, 1)
    assert gerar(SEMENTE, 1) != gerar(SEMENTE + 1, 1)
    with pytest.raises(ValueError, match="por_perfil"):
        gerar(SEMENTE, 0)


def test_orcamento_folgado_conclui_tudo_com_as_mesmas_contagens_em_1_e_4_processos(
    tmp_path,
):
    um = _medir(_fase(tmp_path / "um"))
    quatro = _medir(_fase(tmp_path / "quatro", workers=4))

    assert _estaveis(um) == _estaveis(quatro)
    assert um["candidatos"] == 20
    assert cada_execucao_uma_vez(um)
    assert teto_respeitado(um)
    assert teto_respeitado(quatro)
    assert "sem_parada" not in um["paradas"]
    assert not [codigo for codigo in um["paradas"] if "orcamento" in codigo]


@pytest.mark.parametrize(
    ("workers", "limite"), [(2, {"acoes": 3}), (4, {"bytes": 2 * MIB_10})]
)
def test_teto_apertado_disputado_nao_e_ultrapassado(tmp_path, workers, limite):
    contagens = _medir(_fase(tmp_path, workers=workers, **limite))

    assert teto_respeitado(contagens), contagens
    assert cada_execucao_uma_vez(contagens), contagens


@pytest.mark.parametrize("sem_reserva", [False, True])
def test_canario_sem_a_reserva_o_teto_de_acoes_estoura(tmp_path, sem_reserva):
    contagens = _medir(
        _fase(
            tmp_path,
            workers=2,
            acoes=1,
            sem_reserva=sem_reserva,
            encontro_na_leitura=True,
        )
    )

    assert teto_respeitado(contagens) is not sem_reserva, contagens


def test_sem_a_conferencia_no_codigo_o_gatilho_do_banco_ainda_segura_o_teto(tmp_path):
    fase = _fase(
        tmp_path,
        workers=2,
        acoes=1,
        sem_reserva=True,
        manter_gatilho=True,
        encontro_na_leitura=True,
    )
    preparar(fase)
    with pytest.raises(ProcessoFalhou):
        rodar(fase)

    assert teto_respeitado(contar(fase))


def test_queda_no_meio_e_retomada_com_4_processos_respeitam_o_teto(tmp_path):
    fase = _fase(tmp_path, acoes=5, morrer_na_leitura=2)
    preparar(fase)
    rodar(fase)
    antes = contar(fase)
    retomada = replace(fase, workers=4, morrer_na_leitura=None, adiantar_s=421)
    rodar(retomada)
    depois = contar(retomada)

    assert antes["paradas"].get("sem_parada") == 19
    assert teto_respeitado(depois), depois
    assert depois["confirmado"]["acoes"] == 5
    assert cada_execucao_uma_vez(depois), depois


@pytest.mark.parametrize("sem_reserva", [False, True])
def test_tokens_simulados_disputados_param_no_teto(tmp_path, sem_reserva):
    saldo = disputar_tokens(
        _fase(
            tmp_path,
            workers=4,
            tokens_por_reserva=1_000,
            limite_de_tokens=1_000 if sem_reserva else 10_000,
            sem_reserva=sem_reserva,
            encontro_na_leitura=sem_reserva,
        )
    )

    assert teto_respeitado(saldo) is not sem_reserva, saldo
    assert saldo["reservas"] >= 1


@pytest.mark.parametrize("intercalada", [False, True])
def test_disputa_perdida_e_contada_so_quando_o_outro_conclui_no_meio(
    tmp_path, intercalada
):
    fase = _fase(tmp_path)
    preparar(fase)
    servidor = Servidor(gerar(SEMENTE, 1))
    with (
        dominios_ficticios(),
        ArmazenamentoSqlite.abrir(tmp_path) as arm,
        ArmazenamentoSqlite.abrir(tmp_path) as outro_arm,
    ):
        servico = _servico(arm, fase, servidor)
        outro = _servico(outro_arm, fase, servidor)
        run = servico.proxima()
        montar = servico._orquestrador

        def depois_da_checagem(*args, **kwargs):
            outro.executar(run)
            return montar(*args, **kwargs)

        if intercalada:
            servico._orquestrador = depois_da_checagem
        else:
            outro.executar(run)

        assert _executar_contando(servico, arm, run) == int(intercalada)


def test_outra_recusa_do_orquestrador_continua_reprovando(tmp_path):
    class Recusa:
        def executar(self, _run):
            raise OrquestracaoInvalida("outra recusa")

    preparar(_fase(tmp_path))
    with (
        ArmazenamentoSqlite.abrir(tmp_path) as arm,
        pytest.raises(OrquestracaoInvalida, match="outra recusa"),
    ):
        _executar_contando(Recusa(), arm, "inexistente")


def test_politicas_na_mesma_amostra_mostram_ganho_e_perda(tmp_path):
    resultados = {
        politica: _medir(_fase(tmp_path / politica, politica=politica))
        for politica in ("minima", "adaptativa", "completa")
    }
    vereditos = {p: r["vereditos"] for p, r in resultados.items()}
    acoes = {p: r["confirmado"]["acoes"] for p, r in resultados.items()}

    assert acoes["minima"] < acoes["adaptativa"] < acoes["completa"]
    assert vereditos["minima"]["correto"] < vereditos["adaptativa"]["correto"]
    assert vereditos["adaptativa"]["errado_aceito"] > 0
    assert vereditos["completa"].get("errado_aceito", 0) == 0
    assert vereditos["completa"]["conflito"] > 0


def test_comando_recusa_pasta_com_conteudo_sem_escrever_nela(tmp_path, capsys):
    antigo = tmp_path / "resultado.json"
    antigo.write_text("anterior", encoding="utf-8")

    assert medir.principal(["--saida", str(tmp_path)]) == medir.SAIDA_RECUSADA
    assert antigo.read_text(encoding="utf-8") == "anterior"
    assert list(tmp_path.iterdir()) == [antigo]
    assert "já tem conteúdo" in capsys.readouterr().err


@pytest.mark.parametrize(
    "argumentos",
    [
        ["--por-perfil", "0"],
        ["--repeticoes", "0"],
        ["--workers", "0"],
        ["--latencia-ms", "-1"],
    ],
)
def test_comando_recusa_parametro_fora_do_minimo(tmp_path, argumentos):
    saida = tmp_path / "nova"

    with pytest.raises(SystemExit) as erro:
        medir.principal(["--saida", str(saida), *argumentos])

    assert erro.value.code == 2
    assert not saida.exists()


def test_comparacao_conta_fases_e_recusa_zero_repeticoes():
    linha = antes_depois.contar_quedas(2, 1, SEMENTE)

    assert linha["repeticoes"] == 1
    assert linha["fases_com_banco_ocupado"] == 0
    with pytest.raises(SystemExit):
        antes_depois.principal(["--repeticoes", "0"])


def test_percentil_sem_amostra_fica_sem_numero():
    assert medir._percentil([], 95) is None
    assert medir._percentil([1.0, 2.0, 3.0, 4.0], 50) == 2.0
    assert medir._celula(None) == "não medido"
