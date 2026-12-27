import { act, renderHook } from "@testing-library/react";
import { expect, it } from "vitest";
import type { ErroDeListas } from "./fonte";
import { juntarItens, usePaginado } from "./usePaginado";

interface Pagina {
  itens: string[];
  proxima: string | null;
}

function pendente() {
  let resolver!: (p: Pagina) => void;
  let recusar!: (e: Error) => void;
  const promessa = new Promise<Pagina>((ok, falha) => {
    resolver = ok;
    recusar = falha;
  });
  return { promessa, resolver, recusar };
}

it("erro atrasado de um pedido anterior não apaga a leitura mais nova", async () => {
  const pedidos: ReturnType<typeof pendente>[] = [];
  const { result } = renderHook(() =>
    usePaginado<Pagina>(() => {
      const p = pendente();
      pedidos.push(p);
      return p.promessa;
    }, juntarItens),
  );
  act(() => result.current.recarregar());

  await act(async () =>
    pedidos.at(-1)?.resolver({ itens: ["nova"], proxima: null }),
  );
  await act(async () =>
    pedidos[0]?.recusar(new Error("atrasado") as ErroDeListas),
  );

  expect(result.current.erro).toBeNull();
  expect(result.current.dados?.itens).toEqual(["nova"]);
});
