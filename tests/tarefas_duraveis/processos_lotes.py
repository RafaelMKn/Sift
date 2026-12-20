"""Processo filho dos testes de `test_lotes_processos.py` (#195): uma instância de `Tarefas` num processo à parte.

O filho abre o MESMO banco do teste, roda a tarefa de um lote e para onde o teste mandar, com
`multiprocessing.Event` como barreira (nada de `sleep` para sincronizar). Cada ponto de parada existe
na `main` e neste PR, para a mesma prova poder ser rodada nos dois: o primeiro para antes da
transação que conclui a execução, o segundo antes de o `historico.json` ser gravado com o lote
novo como ativo.

Só dados sintéticos (domínios reservados), sem rede.
"""

import sys
import traceback
from pathlib import Path
from typing import Any

from apoio import TERMINAIS, Buscador, Relogio, esperar_estado, ligar, montar

ESTADOS_FINAIS = (*TERMINAIS, "pausada")
_GRAVACAO = "gravar_json_atomico"
_MODULOS_DO_HISTORICO = ("raio_x.lotes", "raio_x.web.lotes_duraveis")


def visao_dos_lotes(cliente: Any) -> dict[str, Any]:
    """O que a rota de lotes mostra: o ativo e o estado de cada lote."""
    corpo = cliente.get("/api/lotes").json()
    return {
        "ativo": corpo["ativo"],
        "lotes": {x["lote_id"]: [x["estado"], x["erro"]] for x in corpo["lotes"]},
    }


def agir(
    acao: str, tarefas: Any, cliente: Any, run_id: str, lote_id: str, antigo: str | None
) -> Any:
    """Uma ação que outro app (ou o próprio dono) faz com a tarefa parada. Devolve o que observou."""
    if acao == "cancelar":
        return tarefas.cancelar(run_id)["estado"]
    if acao == "pausar":
        return tarefas.pausar(run_id)["estado"]
    if acao == "ativar_o_lote_novo":
        return cliente.post(f"/api/lotes/{lote_id}/ativar").status_code
    if acao in ("adotar", "adotar_e_ativar_o_antigo"):
        retomadas = tarefas.na_subida().retomadas
        tarefas._exec.shutdown(wait=True)  # noqa: SLF001 — a adotante termina a execução
        if acao == "adotar":
            return run_id in retomadas
        return [
            run_id in retomadas,
            cliente.post(f"/api/lotes/{antigo}/ativar").status_code,
        ]
    raise AssertionError(f"ação desconhecida: {acao}")


def _parar_antes_de_concluir(contexto: dict[str, Any]) -> None:
    from raio_x.web import tarefas_duraveis

    original = tarefas_duraveis._Passada._concluir  # noqa: SLF001

    def parar(passada: Any, *args: Any, **kwargs: Any) -> Any:
        if not contexto["parou"]:  # só a primeira passada, a do dono original
            contexto["parou"] = True
            if contexto["ator"] == "dono":
                contexto["saida"].put(
                    (
                        "acao",
                        agir(
                            contexto["acao"],
                            contexto["tarefas"],
                            contexto["cliente"],
                            passada.run_id,
                            passada.plano.ref,
                            contexto["antigo"],
                        ),
                    )
                )
            contexto["chegou"].set()
            assert contexto["seguir"].wait(60), "o teste não liberou o dono original"
        return original(passada, *args, **kwargs)

    tarefas_duraveis._Passada._concluir = parar  # type: ignore[method-assign]  # noqa: SLF001


def _parar_na_gravacao_do_arquivo(contexto: dict[str, Any]) -> None:
    """Para a gravação do `historico.json` que move o ponteiro do lote ativo para o lote novo."""
    for nome in _MODULOS_DO_HISTORICO:
        modulo = sys.modules.get(nome)
        original = getattr(modulo, _GRAVACAO, None)
        if original is None:
            continue

        def parar(caminho: Any, dados: Any, *args: Any, _o: Any = original, **kw: Any):
            novo = dados.get("ativo") if isinstance(dados, dict) else None
            if novo not in (None, contexto["antigo"]) and not contexto["parou"]:
                contexto["parou"] = True
                contexto["chegou"].set()
                assert contexto["seguir"].wait(60), "o teste não liberou a gravação"
            return _o(caminho, dados, *args, **kw)

        setattr(modulo, _GRAVACAO, parar)


def _json_que_falha() -> None:
    def falha(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("disco cheio simulado")

    for nome in _MODULOS_DO_HISTORICO:
        modulo = sys.modules.get(nome)
        if getattr(modulo, _GRAVACAO, None) is not None:
            setattr(modulo, _GRAVACAO, falha)


def dono(
    pasta: str,
    csv: str,
    parada: str,
    acao: str,
    ator: str,
    antigo: str | None,
    chegou: Any,
    seguir: Any,
    saida: Any,
) -> None:
    """Roda a tarefa do lote neste processo e conta o que viu. Mensagens: `acao`, `fim` ou `erro`."""
    try:
        _dono(pasta, csv, parada, acao, ator, antigo, chegou, seguir, saida)
    except BaseException:  # noqa: BLE001 — o teste lê o erro em vez de esperar o prazo.
        saida.put(("erro", traceback.format_exc()))
        raise


def _dono(
    pasta: str,
    csv: str,
    parada: str,
    acao: str,
    ator: str,
    antigo: str | None,
    chegou: Any,
    seguir: Any,
    saida: Any,
) -> None:
    from fastapi.testclient import TestClient

    from raio_x.web.app import criar_app

    base = Path(pasta)
    tarefas = montar(base, ligar(base, Relogio()), Buscador())
    contexto: dict[str, Any] = {
        "parou": False,
        "ator": ator,
        "acao": acao,
        "antigo": antigo,
        "tarefas": tarefas,
        "chegou": chegou,
        "seguir": seguir,
        "saida": saida,
    }
    if parada == "antes_de_concluir":
        _parar_antes_de_concluir(contexto)
    elif parada == "gravacao_do_arquivo":
        _parar_na_gravacao_do_arquivo(contexto)
    elif parada == "arquivo_que_falha":
        _json_que_falha()
    app = criar_app(base / "saida", dist=base / "sem-dist", tarefas=tarefas)
    with TestClient(app) as cliente:
        contexto["cliente"] = cliente
        tarefa = tarefas.processar_planilha(Path(csv))
        saida.put(("tarefa", tarefa["id"], tarefa["lote_id"]))
        final = esperar_estado(tarefas, tarefa["id"], ESTADOS_FINAIS, prazo=60)
        tarefas._exec.shutdown(wait=True)  # noqa: SLF001 — inclui a regravação do arquivo
        saida.put(("fim", final["estado_execucao"], visao_dos_lotes(cliente)))
