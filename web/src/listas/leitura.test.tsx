import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { json } from "../test/empresas";
import { adiavel } from "../test/execucoes";
import { lead, paginaDe } from "../test/listas";
import { api } from "./fonte";
import { usePaginado } from "./usePaginado";

afterEach(() => vi.unstubAllGlobals());

type Pagina = { itens: string[]; proxima: string | null };

it("resposta atrasada de um pedido anterior é descartada", async () => {
  const pedidos = [adiavel<Pagina>(), adiavel<Pagina>()] as const;
  let vez = 0;
  const { result } = renderHook(() =>
    usePaginado<Pagina>(
      () => pedidos[vez++ === 0 ? 0 : 1].promessa,
      (antes) => antes,
    ),
  );
  act(() => result.current.recarregar());
  await act(async () =>
    pedidos[1].resolver({ itens: ["novo"], proxima: null }),
  );
  await act(async () =>
    pedidos[0].resolver({ itens: ["velho"], proxima: null }),
  );

  await waitFor(() => expect(result.current.dados?.itens).toEqual(["novo"]));
});

it("as leituras das listas não usam o cache do navegador", async () => {
  const chamada = vi.fn(async () => json({ itens: [], proxima: null }));
  vi.stubGlobal("fetch", chamada);
  await api.listas(null);

  expect(chamada).toHaveBeenCalledWith(
    "/api/listas",
    expect.objectContaining({ cache: "no-store" }),
  );
});

const LEAD_RECUSADO = {
  alvo_tipo: "company",
  alvo_id: "c1",
  escopo: "padrao",
  motivo_do_bloqueio: "bloqueio_ativo",
};

it.each([
  ["válido", [LEAD_RECUSADO], 1],
  ["vazio", [], 0],
  ["ausente", undefined, 0],
  ["que não é lista", "c1", 0],
  ["com item parcial", [LEAD_RECUSADO, { alvo_id: "c2" }], 0],
  [
    "com motivo desconhecido",
    [{ ...LEAD_RECUSADO, motivo_do_bloqueio: "x" }],
    0,
  ],
])("recusa com `leads` %s", async (_, leads, quantos) => {
  vi.stubGlobal("fetch", async () =>
    json(
      { detail: { codigo: "lead_bloqueado", mensagem: "Há bloqueio.", leads } },
      409,
    ),
  );

  await expect(api.entregar("l1", [])).rejects.toMatchObject({
    message: "Há bloqueio.",
    bloqueados: { length: quantos },
  });
});

const DA_PESQUISA = lead("c1", "Aurora Sintética");

it.each([
  ["sem `bloqueado`", { bloqueado: undefined }],
  ["com `bloqueado` que não é sim ou não", { bloqueado: "não" }],
  ["sem o motivo", { motivo_do_bloqueio: undefined }],
  ["com motivo desconhecido", { motivo_do_bloqueio: "x" }],
])("lista de pesquisa %s é resposta inválida", async (_, troca) => {
  vi.stubGlobal("fetch", async () =>
    json(paginaDe([{ ...DA_PESQUISA, ...troca }])),
  );

  await expect(api.pesquisa("l1", null)).rejects.toThrow();
});
