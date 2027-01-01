"""Páginas do site além da inicial na execução durável (#586). Só dados sintéticos."""

import json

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
from test_issue_586_paginas_extras import CATEGORIAS, pagina, resposta

FRASE = "Trecho exclusivo da página de {} em {}."


class SitesComPaginas(Buscador):
    def _buscar(self, url):
        self.urls.append(url)
        base = url.rstrip("/")
        nome = base.removeprefix("https://")
        paginas = [
            pagina(f"/{c}", FRASE.format(c, nome), base=base) for c in CATEGORIAS
        ]
        return resposta(*paginas, base=base)


def test_issue_586_lote_de_tres_guarda_as_paginas_so_em_md(tmp_path):
    buscador = SitesComPaginas()
    tarefas = montar(tmp_path, buscador=buscador)
    tarefa = tarefas.processar_planilha(csv_de(tmp_path, [URL_A, URL_B, URL_C]))
    final = esperar_estado(tarefas, tarefa["id"])
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001 — nada mais grava depois daqui

    assert final["estado_execucao"] == "concluida"
    assert buscador.urls == [URL_A, URL_B, URL_C]
    saida = tmp_path / "saida"
    [arquivo] = saida.rglob("resultado.json")
    linhas = ler_json_resultado(arquivo)
    assert len(linhas) == 3
    for linha, url in zip(linhas, (URL_A, URL_B, URL_C), strict=True):
        paginas = linha.get("coleta", linha)["evidencia"]["paginas"]
        nome = url.removeprefix("https://").rstrip("/")
        assert [
            (arquivo.parent / p["arquivo"]).read_text(encoding="utf-8") for p in paginas
        ] == [FRASE.format(c, nome) for c in CATEGORIAS]

    # Nem o resultado, nem o banco, nem o resultado de cada item levam o texto das páginas.
    trecho = b"Trecho exclusivo"
    com_trecho = {
        p.relative_to(arquivo.parent).as_posix()
        for p in saida.rglob("*")
        if p.is_file() and trecho in p.read_bytes()
    }
    assert len(com_trecho) == 12
    assert all(nome.startswith("md/pagina-") for nome in com_trecho)
    itens = itens_do_banco(tmp_path, tarefa["id"])
    assert "Trecho exclusivo" not in json.dumps(itens, ensure_ascii=False, default=str)
