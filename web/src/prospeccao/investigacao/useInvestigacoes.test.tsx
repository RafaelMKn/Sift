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

it.each([
  [["a", "a"], [null, "a"], true],
  [["a", "b", "a"], [null, "a", "b"], true],
  [["a", "b", null], [null, "a", "b"], false],
] as const)(
  "percorre %j sem consultar a mesma página duas vezes",
  async (cursores, esperados, ciclo) => {
    const servidor = criarServidorDaInvestigacao(empresas(3));
    const fonte = criarFonteDaInvestigacao(servidor.fetch);
    const pagina = await fonte.listar(PROSPECCAO, null);
    const pedidos: (string | null)[] = [];
    fonte.listar = async (_, depois) => {
      const n = pedidos.length;
      pedidos.push(depois);
      if (n >= cursores.length) throw new Error("Página repetida");
      return {
        ...pagina,
        itens: pagina.itens.slice(0, n + 1),
        proximo: cursores[n],
      };
    };
    const { result } = renderHook(() => useInvestigacoes(fonte, PROSPECCAO, 0));
    await waitFor(() => expect(result.current.dados?.paginas).toBe(1));
    pedidos.length = 0;
    await act(async () => result.current.recarregarTudo());
    expect(pedidos).toEqual(esperados);
    if (ciclo) expect(result.current.erro).toMatch(/página repetida/i);
    else expect(result.current.erro).toBeNull();
    expect(
      result.current.dados?.itens.map((i) => i.investigation_run_id),
    ).toEqual(ciclo ? ["inv-01"] : ["inv-01", "inv-02", "inv-03"]);
  },
);
