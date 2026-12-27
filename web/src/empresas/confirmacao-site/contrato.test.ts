import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, it, vi } from "vitest";
import {
  CAMPOS_DA_SITUACAO,
  confirmarSite,
  consultarSite,
  desfazerConfirmacao,
  lerConfirmacao,
  type SituacaoDoSite,
} from "./fonte";
import { impedimento } from "./identidade";

const api = JSON.parse(
  readFileSync(resolve("..", "docs", "api", "openapi.json"), "utf8"),
);
const modelos = api.components.schemas;
const campos = (modelo: string) =>
  Object.keys(modelos[modelo].properties).sort();

it("a tela confere todos os campos da resposta, e só eles", () => {
  expect([...lerConfirmacao.campos].sort()).toEqual(
    campos("ConfirmacaoDeSite"),
  );
});

it.each(Object.entries(CAMPOS_DA_SITUACAO))(
  "a leitura da situação confere todos os campos de %s, e só eles",
  (modelo, conferidos) => {
    expect([...conferidos].sort()).toEqual(campos(modelo));
  },
);

it("cada impedimento do contrato tem um texto próprio", () => {
  const texto = (codigo: string) =>
    impedimento({
      pode_confirmar: false,
      impedimento: codigo,
    } as SituacaoDoSite);
  const codigos: string[] =
    modelos.SituacaoParaConfirmar.properties.impedimento.anyOf[0].enum;
  const textos = codigos.map(texto);
  expect(codigos).toContain("site_nao_lido");
  expect(new Set(textos).size).toBe(codigos.length);
  expect(textos).not.toContain(texto("codigo_fora_do_contrato"));
});

it("a consulta usa o parâmetro do contrato", async () => {
  const rede = vi.fn<typeof fetch>().mockResolvedValue(new Response("{}"));
  vi.stubGlobal("fetch", rede);
  try {
    await expect(consultarSite("unidade-a")).rejects.toThrow(
      /formato inesperado/,
    );
    const [parametro] = api.paths["/api/confirmacoes-de-site"].get.parameters;
    expect(rede.mock.calls[0][0]).toBe(
      `/api/confirmacoes-de-site?${parametro.name}=unidade-a`,
    );
  } finally {
    vi.unstubAllGlobals();
  }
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
