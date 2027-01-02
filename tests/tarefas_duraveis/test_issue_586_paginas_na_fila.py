"""Páginas do site além da inicial nas duas filas (#586). Só dados sintéticos."""

import json

import pytest

from apoio import (
    URL_A,
    URL_B,
    URL_C,
    Buscador,
    csv_de,
    esperar_estado,
    itens_do_banco,
    montar,
)
from raio_x.arquivos import ler_json_resultado
from raio_x.web import tarefas_duraveis
from raio_x.web.tarefas import Tarefas
from test_issue_586_paginas_extras import CATEGORIAS, pagina, resposta
from test_pipeline import VerificadorFalso

FRASE = "Trecho exclusivo da página de {} em {}."
# Um pedaço do texto da página inicial: só o arquivo dela, em `md/`, pode trazê-lo.
TRECHO_DA_INICIAL = "com frete de R$ 59,90 na compra"


class SitesComPaginas(Buscador):
    def _buscar(self, url):
        self.urls.append(url)
        base = url.rstrip("/")
        nome = base.removeprefix("https://")
        paginas = [
            pagina(f"/{c}", FRASE.format(c, nome), base=base) for c in CATEGORIAS
        ]
        return resposta(*paginas, base=base)


def arquivos_com(saida, trecho):
    return {
        p.relative_to(saida).as_posix()
        for p in saida.rglob("*")
        if p.is_file() and trecho.encode() in p.read_bytes()
    }


def conferir_texto_so_em_md(saida):
    """Cada registro cita as próprias páginas, e nenhum outro arquivo traz o texto delas."""
    [arquivo] = saida.rglob("resultado.json")
    linhas = ler_json_resultado(arquivo)
    assert len(linhas) == 3
    for linha, url in zip(linhas, (URL_A, URL_B, URL_C), strict=True):
        paginas = linha.get("coleta", linha)["evidencia"]["paginas"]
        nome = url.removeprefix("https://").rstrip("/")
        assert [
            (arquivo.parent / p["arquivo"]).read_text(encoding="utf-8") for p in paginas
        ] == [FRASE.format(c, nome) for c in CATEGORIAS]

    pasta = arquivo.parent.relative_to(saida).as_posix()
    inicio = "" if pasta == "." else pasta + "/"
    com_extra = arquivos_com(saida, "Trecho exclusivo")
    assert len(com_extra) == 12
    assert all(nome.startswith(inicio + "md/pagina-") for nome in com_extra)
    com_inicial = arquivos_com(saida, TRECHO_DA_INICIAL)
    assert len(com_inicial) == 3
    assert all(nome.startswith(inicio + "md/") for nome in com_inicial)


@pytest.mark.parametrize("modo", ["duravel", "em_memoria"])
def test_issue_586_lote_de_tres_guarda_as_paginas_so_em_md(tmp_path, modo):
    buscador = SitesComPaginas()
    saida = tmp_path / "saida"
    if modo == "duravel":
        tarefas = montar(tmp_path, buscador=buscador)
    else:
        tarefas = Tarefas(
            saida, fabrica_buscador=buscador, verificar_fn=VerificadorFalso()
        )
    tarefa = tarefas.processar_planilha(csv_de(tmp_path, [URL_A, URL_B, URL_C]))
    if modo == "duravel":
        esperar_estado(tarefas, tarefa["id"])
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001 — nada mais grava depois daqui

    final = tarefas.obter(tarefa["id"])
    chave = "estado_execucao" if modo == "duravel" else "estado"
    assert final[chave] == "concluida"
    assert buscador.urls == [URL_A, URL_B, URL_C]
    conferir_texto_so_em_md(saida)

    # Nem a tarefa guardada na fila, nem o resultado de cada item levam o texto das páginas.
    guardado = [tarefas.listar()]
    if modo == "duravel":
        guardado.append(itens_do_banco(tmp_path, tarefa["id"]))
    texto = json.dumps(guardado, ensure_ascii=False, default=str)
    assert "Trecho exclusivo" not in texto and TRECHO_DA_INICIAL not in texto


def test_issue_586_linha_sem_coleta_nao_deixa_paginas_na_pasta(tmp_path, monkeypatch):
    """A linha B cai sempre depois de gravar as páginas e antes de guardar o resultado dela."""
    gravar = tarefas_duraveis.salvar_coleta

    def gravar_e_cair(registros, pasta):
        gravar(registros, pasta)
        if registros[0]["url_bruta"] == URL_B:
            assert arquivos_com(pasta, "em example-b")
            raise tarefas_duraveis._FalhaDaLinha from OSError("queda sintética")  # noqa: SLF001

    monkeypatch.setattr(tarefas_duraveis, "salvar_coleta", gravar_e_cair)
    tarefas = montar(tmp_path, buscador=SitesComPaginas())
    tarefa = tarefas.processar_planilha(csv_de(tmp_path, [URL_A, URL_B, URL_C]))
    esperar_estado(tarefas, tarefa["id"])
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001 — nada mais grava depois daqui

    saida = tmp_path / "saida"
    [arquivo] = saida.rglob("resultado.json")
    citadas = {
        (arquivo.parent / p["arquivo"]).relative_to(saida).as_posix()
        for linha in ler_json_resultado(arquivo)
        for p in (linha.get("coleta", linha)["evidencia"] or {}).get("paginas", [])
    }
    assert len(citadas) == 8
    assert arquivos_com(saida, "Trecho exclusivo") == citadas
