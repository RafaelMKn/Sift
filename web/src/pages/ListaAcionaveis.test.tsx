// Leads acionáveis em /listas/:id: filtros, total, cursor vencido e briefing (issue 330).
import { waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { json, recusa } from "../test/empresas";
import { adiavel } from "../test/execucoes";
import { acionaveis, lead, paginaDe, servirListas } from "../test/listas";
import { renderComRota, screen, userEvent, within } from "../test/render";
import Lista from "./Lista";

afterEach(() => vi.unstubAllGlobals());

const ROTA = "GET /api/listas/l1/acionaveis";
const AURORA = lead("c1", "Padaria Sintética Aurora");
const BRISA = lead("c2", "Mercado Sintético Brisa");
const comTotal = (
  itens: unknown[],
  total: number,
  proxima = null as string | null,
) => json({ ...acionaveis(itens, [], proxima), total });

async function abrir() {
  renderComRota(<Lista />, { rota: "/listas/l1", caminho: "/listas/:id" });
  const secao = await screen.findByRole("region", { name: "Leads acionáveis" });
  return { secao, dentro: within(secao), user: userEvent.setup() };
}
const nomes = (secao: HTMLElement) =>
  within(secao)
    .queryAllByRole("link")
    .map((a) => a.textContent);

describe("filtros e total", () => {
  it.each([
    ["Nome da empresa", "brisa", "q", "brisa"],
    ["UF", "SP", "uf", "SP"],
    ["Entrega", "false", "ja_entregue", "false"],
    ["Entrega", "true", "ja_entregue", "true"],
  ])(
    "%s = %s vai ao servidor e mostra a ordem e o total dele",
    async (rotulo, valor, parametro, esperado) => {
      let resposta = () => comTotal([AURORA, BRISA], 7);
      const pedidos = servirListas({ [ROTA]: () => resposta() });
      const { secao, dentro, user } = await abrir();
      await dentro.findByText("7 Leads acionáveis.");
      resposta = () => comTotal([BRISA, AURORA], 2);

      const campo = dentro.getByLabelText(rotulo);
      if (rotulo === "Nome da empresa") await user.type(campo, valor);
      else await user.selectOptions(campo, valor);
      await user.click(dentro.getByRole("button", { name: "Filtrar" }));

      await dentro.findByText("2 Leads acionáveis com estes filtros.");
      expect(nomes(secao)).toEqual([
        "Mercado Sintético Brisa",
        "Padaria Sintética Aurora",
      ]);
      const ultimo = pedidos.filter((p) =>
        p.url.pathname.endsWith("acionaveis"),
      );
      expect(ultimo.at(-1)?.url.search).toBe(`?${parametro}=${esperado}`);
    },
  );

  it("filtrar recomeça da primeira página e o total vem da última lida", async () => {
    const respostas = [
      () => comTotal([AURORA], 2, "c-1"),
      () => comTotal([BRISA], 3),
      () => comTotal([BRISA], 1),
    ];
    const pedidos = servirListas({
      [ROTA]: () => (respostas.shift() as () => Response)(),
    });
    const { secao, dentro, user } = await abrir();
    await user.click(
      await dentro.findByRole("button", { name: "Carregar mais" }),
    );
    await dentro.findByText("3 Leads acionáveis.");
    expect(nomes(secao)).toHaveLength(2);

    await user.selectOptions(dentro.getByLabelText("UF"), "SP");
    await user.click(dentro.getByRole("button", { name: "Filtrar" }));

    await dentro.findByText("1 Lead acionável com estes filtros.");
    expect(nomes(secao)).toEqual(["Mercado Sintético Brisa"]);
    expect(pedidos.at(-1)?.url.search).toBe("?uf=SP");
  });

  it("filtro sem resultado tem estado próprio, e limpar volta tudo", async () => {
    let resposta = () => comTotal([], 0);
    servirListas({ [ROTA]: () => resposta() });
    const { dentro, user } = await abrir();
    await dentro.findByText("Esta lista ainda não tem Leads acionáveis.");

    await user.selectOptions(dentro.getByLabelText("UF"), "AC");
    await user.click(dentro.getByRole("button", { name: "Filtrar" }));

    await dentro.findByText("Nenhum Lead acionável com estes filtros.");
    expect(
      dentro.queryByText("Esta lista ainda não tem Leads acionáveis."),
    ).toBeNull();

    resposta = () => comTotal([AURORA], 1);
    await user.click(dentro.getByRole("button", { name: "Limpar filtros" }));
    await dentro.findByText("1 Lead acionável.");
    expect(dentro.getByLabelText("UF")).toHaveValue("");
  });

  it("o resultado do filtro anterior sai da tela enquanto o novo não chega", async () => {
    let resposta: () => Response | Promise<Response> = () =>
      comTotal([AURORA], 1);
    servirListas({ [ROTA]: () => resposta() });
    const { secao, dentro, user } = await abrir();
    await dentro.findByText("1 Lead acionável.");
    resposta = () => adiavel<Response>().promessa;

    await user.selectOptions(dentro.getByLabelText("UF"), "SP");
    await user.click(dentro.getByRole("button", { name: "Filtrar" }));

    expect(nomes(secao)).toEqual([]);
    expect(dentro.queryByText(/acionável/)).toBeNull();
  });

  it("resposta atrasada do filtro antigo não troca a tela", async () => {
    const antiga = adiavel<Response>();
    const respostas = [
      () => comTotal([], 0),
      () => antiga.promessa,
      () => comTotal([BRISA], 1),
    ];
    servirListas({
      [ROTA]: () => (respostas.shift() as () => Response | Promise<Response>)(),
    });
    const { secao, dentro, user } = await abrir();
    await dentro.findByText("Esta lista ainda não tem Leads acionáveis.");
    const filtrar = dentro.getByRole("button", { name: "Filtrar" });

    await user.selectOptions(dentro.getByLabelText("UF"), "AC");
    await user.click(filtrar);
    await user.selectOptions(dentro.getByLabelText("UF"), "SP");
    await user.click(filtrar);
    await dentro.findByText("1 Lead acionável com estes filtros.");
    antiga.resolver(comTotal([AURORA], 9));
    await antiga.promessa;

    await waitFor(() =>
      expect(nomes(secao)).toEqual(["Mercado Sintético Brisa"]),
    );
    expect(dentro.queryByText(/9 Leads/)).toBeNull();
  });
});

it("bloquear tira o Lead e corrige o total sem recarregar a página", async () => {
  let resposta = () => comTotal([AURORA, BRISA], 2);
  servirListas({
    [ROTA]: () => resposta(),
    "POST /api/bloqueios": () => {
      resposta = () => comTotal([BRISA], 1);
      return json({
        bloqueio_id: "b-1",
        tipo: "company",
        valor: "c1",
        motivo: "pedido_do_contato",
        criado_em: "2026-12-19T12:00:00+00:00",
        criado_por: "sift-web",
        desfeito_em: null,
        desfeito_por: null,
        ativo: true,
      });
    },
  });
  const { secao, dentro, user } = await abrir();
  await user.click(
    await dentro.findByRole("button", {
      name: "Bloquear: Padaria Sintética Aurora",
    }),
  );
  const dialogo = screen.getByRole("dialog", { name: "Bloquear contato" });
  await user.click(within(dialogo).getByRole("button", { name: /Bloquear/ }));

  await dentro.findByText("1 Lead acionável.");
  expect(nomes(secao)).toEqual(["Mercado Sintético Brisa"]);
});

it.each(["Leads acionáveis", "Lista de pesquisa"])(
  "cursor vencido em %s: tentar de novo recomeça do começo",
  async (nome) => {
    const rota =
      nome === "Leads acionáveis" ? ROTA : "GET /api/listas/l1/pesquisa";
    const pagina = (itens: unknown[], proxima: string | null = null) =>
      json(
        nome === "Leads acionáveis"
          ? acionaveis(itens, [], proxima)
          : paginaDe(itens, proxima),
      );
    const respostas = [
      () => pagina([AURORA], "c-1"),
      () => recusa(409, "cursor_desatualizado", "A lista mudou."),
      () => pagina([BRISA]),
    ];
    const pedidos = servirListas({
      [rota]: () => (respostas.shift() as () => Response)(),
    });
    renderComRota(<Lista />, { rota: "/listas/l1", caminho: "/listas/:id" });
    const user = userEvent.setup();
    const secao = await screen.findByRole("region", { name: nome });
    const dentro = within(secao);
    await user.click(
      await dentro.findByRole("button", { name: "Carregar mais" }),
    );

    await user.click(
      await dentro.findByRole("button", { name: "Tentar de novo" }),
    );

    await dentro.findByRole("link", { name: "Mercado Sintético Brisa" });
    expect(nomes(secao)).toEqual(["Mercado Sintético Brisa"]);
    const caminho = rota.replace("GET ", "");
    expect(
      pedidos.filter((p) => p.url.pathname === caminho).at(-1)?.url.search,
    ).toBe("");
  },
);

it("bloqueio recusado deixa o Lead e relê o que o servidor tem", async () => {
  const pedidos = servirListas({
    [ROTA]: () => comTotal([AURORA], 1),
    "POST /api/bloqueios": () =>
      recusa(409, "banco_ocupado", "A base está ocupada."),
  });
  const { secao, dentro, user } = await abrir();
  await user.click(
    await dentro.findByRole("button", {
      name: "Bloquear: Padaria Sintética Aurora",
    }),
  );
  const leituras = () =>
    pedidos.filter((p) => p.url.pathname.endsWith("acionaveis")).length;
  const antes = leituras();
  const dialogo = screen.getByRole("dialog", { name: "Bloquear contato" });
  await user.click(within(dialogo).getByRole("button", { name: /Bloquear/ }));

  await waitFor(() => expect(leituras()).toBeGreaterThan(antes));
  expect(nomes(secao)).toEqual(["Padaria Sintética Aurora"]);
});
