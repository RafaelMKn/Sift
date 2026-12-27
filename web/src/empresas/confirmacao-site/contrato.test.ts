import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, it, vi } from "vitest";
import { confirmarSite, desfazerConfirmacao, lerConfirmacao } from "./fonte";

const modelos = JSON.parse(
  readFileSync(resolve("..", "docs", "api", "openapi.json"), "utf8"),
).components.schemas;
const campos = (modelo: string) =>
  Object.keys(modelos[modelo].properties).sort();

it("a tela confere todos os campos da resposta, e só eles", () => {
  expect([...lerConfirmacao.campos].sort()).toEqual(
    campos("ConfirmacaoDeSite"),
  );
});

it("os pedidos levam os campos do contrato e a resposta torta não passa", async () => {
  const rede = vi.fn<typeof fetch>().mockImplementation(async () => {
    return new Response("{}");
  });
  vi.stubGlobal("fetch", rede);
  try {
    const pessoa = { nome: "Equipe teste", motivo: "Conferência local" };
    for (const pedido of [
      () => confirmarSite({ alvo_id: "a", evidence_id: "b", ...pessoa }),
      () => desfazerConfirmacao("c", pessoa),
    ])
      await expect(pedido()).rejects.toThrow(/formato inesperado/);
    expect(
      rede.mock.calls.map(([, envio]) =>
        Object.keys(JSON.parse(String(envio?.body))).sort(),
      ),
    ).toEqual([campos("PedidoDeConfirmacao"), campos("PedidoDeAnulacao")]);
  } finally {
    vi.unstubAllGlobals();
  }
});
