// A lista em páginas (issue 357, critério 4): o que se repete entre as páginas e o que falta nelas.
import { act, renderHook, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import {
  criarServidorDaInvestigacao,
  empresas,
  PROSPECCAO,
} from "../../test/servidorDaInvestigacao";
import { resposta } from "../../test/servidorDeTarefas";
import { criarFonteDaInvestigacao } from "./http";
import { useInvestigacoes } from "./useInvestigacoes";

/** A lista de três empresas, com `primeira` e `segunda` como páginas. */
function comPaginas(primeira: number[], segunda: number[]) {
  const servidor = criarServidorDaInvestigacao(empresas(3));
  const buscar = vi.fn(async (caminho: string, init?: RequestInit) => {
    const original = await servidor.fetch(caminho.split("&depois=")[0], init);
    if (!caminho.includes("/investigacoes?")) return original;
    const { itens } = await original.json();
    const segundaPagina = caminho.includes("depois=");
    const posicoes = segundaPagina ? segunda : primeira;
    return resposta(200, {
      itens: posicoes.map((n) => itens[n - 1]),
      proximo: segundaPagina ? null : "c1",
      total: 3,
    });
  });
  const fonte = criarFonteDaInvestigacao(buscar);
  return renderHook(() => useInvestigacoes(fonte, PROSPECCAO, 0));
}

it.each([
  ["repetida na página seguinte aparece uma vez", [1, 2], [2, 3]],
  ["que só está na página seguinte entra no fim", [1, 2], [3]],
])("empresa %s", async (_, primeira, segunda) => {
  const { result } = comPaginas(primeira, segunda);
  const ids = () =>
    result.current.dados?.itens.map((i) => i.investigation_run_id);
  await waitFor(() => expect(ids()).toEqual(["inv-01", "inv-02"]));
  act(() => result.current.carregarMais());
  await waitFor(() => expect(ids()).toEqual(["inv-01", "inv-02", "inv-03"]));
});
