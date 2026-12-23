import { afterEach, describe, expect, it, vi } from "vitest";
import {
  AUSENTE,
  detalhe,
  json,
  leitura,
  pagina,
  RESTRITO,
  recusa,
  resumo,
  servir,
} from "../test/empresas";
import { lerEmpresa, listarEmpresas, MSG_FORMATO, MSG_SEM_REDE } from "./fonte";
import { SEM_FILTROS } from "./tipos";

afterEach(() => vi.unstubAllGlobals());

const listar = () => listarEmpresas(SEM_FILTROS, null);

it("manda só os filtros preenchidos, o tamanho e o cursor", async () => {
  const pedidas = servir(() => json(pagina([])));
  await listarEmpresas({ ...SEM_FILTROS, q: "  são & cia ", uf: "SP" }, "id/1");
  await listar();
  expect(Object.fromEntries(pedidas[0].searchParams)).toEqual({
    q: "são & cia",
    uf: "SP",
    tamanho: "25",
    apos: "id/1",
  });
  expect(pedidas[1].search).toBe("?tamanho=25");
});

it("o id vai codificado no caminho", async () => {
  const pedidas = servir(() => json(detalhe("a/b?c", "Exemplo")));
  await lerEmpresa("a/b?c");
  expect(pedidas[0].pathname).toBe("/api/empresas/a%2Fb%3Fc");
});

it("404 de empresa vira nulo; 404 de uma rota que não existe é erro", async () => {
  servir(() => recusa(404, "empresa_inexistente", "Empresa não encontrada."));
  await expect(lerEmpresa("x")).resolves.toBeNull();
  servir(() => json({ detail: "Not Found" }, 404));
  await expect(lerEmpresa("x")).rejects.toThrow(
    "O servidor respondeu com erro (404).",
  );
});

it("mostra a mensagem do servidor e reconhece o cursor inválido", async () => {
  servir(() => recusa(422, "cursor_invalido", "O cursor não é desta base."));
  await expect(listar()).rejects.toMatchObject({
    message: "O cursor não é desta base.",
    codigo: "cursor_invalido",
  });
  servir(() => recusa(503, "banco_ocupado", "O banco está ocupado."));
  await expect(listar()).rejects.toMatchObject({
    message: "O banco está ocupado.",
    codigo: "falha",
  });
});

it("sem rede, sem JSON e corpo de erro que não é JSON têm mensagem própria", async () => {
  servir(() => Promise.reject(new TypeError("failed to fetch")));
  await expect(listar()).rejects.toThrow(MSG_SEM_REDE);
  servir(() => new Response("<html>"));
  await expect(listar()).rejects.toThrow(MSG_FORMATO);
  servir(() => new Response("<html>", { status: 502 }));
  await expect(listar()).rejects.toThrow(
    "O servidor respondeu com erro (502).",
  );
});

describe("resposta fora do contrato", () => {
  const base = resumo("1", "Exemplo");
  it.each([
    ["nulo", null],
    ["sem itens", { ...pagina([]), itens: undefined }],
    ["total negativo", { ...pagina([]), total: -1 }],
    ["nome nulo", pagina([{ ...base, nome: RESTRITO.leituras[0] as never }])],
    [
      "estado desconhecido",
      pagina([{ ...base, uf: { estado: "outro" as never, leituras: [] } }]),
    ],
    [
      "ausente com valor",
      pagina([{ ...base, uf: { ...AUSENTE, leituras: [leitura("SP")] } }]),
    ],
    [
      "presente sem valor",
      pagina([{ ...base, uf: { estado: "presente", leituras: [] } }]),
    ],
    [
      "presente com valor nulo",
      pagina([{ ...base, uf: { ...RESTRITO, estado: "presente" } }]),
    ],
  ])("%s é recusado", async (_, corpo) => {
    servir(() => json(corpo));
    await expect(listar()).rejects.toThrow(MSG_FORMATO);
  });

  it("restrito sem valor e campo a mais são aceitos", async () => {
    servir(() => json({ ...pagina([{ ...base, uf: RESTRITO }]), novo: 1 }));
    const lida = await listar();
    expect(lida.itens[0].uf).toEqual(RESTRITO);
    expect(lida).not.toHaveProperty("novo");
  });
});
