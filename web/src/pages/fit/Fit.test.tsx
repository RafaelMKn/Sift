import { useLocation } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { api, type LinhaFit, type Oferta } from "../../api";
import { renderComRota, screen, userEvent, within } from "../../test/render";
import Fit from "../Fit";

vi.mock("../../api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api")>()),
  api: { fit: vi.fn(), produtos: vi.fn(), listarPortfolio: vi.fn() },
}));

const oferta: Oferta = {
  id: "automacao",
  ativo: true,
  ordem: 1,
  nome: "Automação",
  categoria: "Operações",
  descricao: "Automação de processos",
  criterio_3: "Processo manual",
  criterio_7: "Processo recorrente",
  criterios: ["Processo manual", "Processo recorrente"],
  versao_matriz: "1",
};
const linhas: LinhaFit[] = [
  {
    id: "1",
    dominio: "clinica.example",
    url_bruta: "https://clinica.example",
    status: "liberada",
    tipo_negocio: "clinica",
    segmento: "Saúde",
    porte: "medio",
    celulas: {
      Automação: { produto: "Automação", estado: "pontuado", nota: 7 },
    },
  },
  {
    id: "2",
    dominio: "contas.example",
    url_bruta: "https://contas.example",
    status: "liberada",
    tipo_negocio: "saas",
    segmento: "Finanças",
    porte: "micro",
    celulas: {},
  },
  {
    id: "3",
    dominio: "loja.example",
    url_bruta: "https://loja.example",
    status: "liberada",
    tipo_negocio: "ecommerce",
    segmento: "Varejo",
    porte: "grande",
    celulas: {},
  },
];

beforeEach(() => {
  vi.mocked(api.fit).mockResolvedValue({
    produtos: [oferta],
    linhas,
    disponivel: true,
    motivo: null,
    produtos_desconhecidos: [],
  });
  vi.mocked(api.produtos).mockResolvedValue([oferta]);
  vi.mocked(api.listarPortfolio).mockResolvedValue([oferta]);
});

function Localizacao() {
  return <output aria-label="Querystring">{useLocation().search}</output>;
}

it("restaura filtros da URL, combina os três filtros e persiste as mudanças", async () => {
  const user = userEvent.setup();
  renderComRota(
    <>
      <Fit />
      <Localizacao />
    </>,
    { rota: "/fit?segmento=Finan%C3%A7as&tipo=saas", caminho: "/fit" },
  );
  const matriz = within(await screen.findByRole("table"));
  const segmento = screen.getByRole("combobox", { name: "Segmento" });
  const porte = screen.getByRole("combobox", { name: "Porte" });
  const tipo = screen.getByRole("combobox", { name: "Tipo de negócio" });
  const query = () =>
    new URLSearchParams(screen.getByLabelText("Querystring").textContent ?? "");

  expect(
    within(segmento)
      .getAllByRole("option")
      .map((o) => o.textContent),
  ).toEqual(["Todos", "Finanças", "Saúde", "Varejo"]);
  expect(
    within(tipo)
      .getAllByRole("option")
      .map((o) => o.textContent),
  ).toEqual([
    "Todos",
    "E-commerce",
    "B2B Serviços",
    "Clínica",
    "SaaS",
    "Outro",
  ]);
  expect(segmento).toHaveValue("Finanças");
  expect(tipo).toHaveValue("saas");
  expect(matriz.getAllByRole("rowheader")).toHaveLength(1);
  expect(
    matriz.getByRole("rowheader", { name: /contas\.example/ }),
  ).toBeVisible();

  await user.selectOptions(segmento, "Saúde");
  expect(query().get("segmento")).toBe("Saúde");
  expect(screen.queryByRole("table")).not.toBeInTheDocument();

  await user.selectOptions(tipo, "clinica");
  expect(query().get("tipo")).toBe("clinica");
  await user.selectOptions(porte, "grande");
  expect(query().get("porte")).toBe("grande");
  expect(screen.queryByRole("table")).not.toBeInTheDocument();

  await user.selectOptions(porte, "medio");
  expect(
    within(screen.getByRole("table")).getByRole("rowheader", {
      name: /clinica\.example/,
    }),
  ).toBeVisible();
  await user.selectOptions(tipo, "");
  await user.selectOptions(segmento, "");
  expect([...query()]).toEqual([["porte", "medio"]]);
});

it("mostra Tipo de negócio, Segmento e Porte em colunas da Matriz", async () => {
  renderComRota(<Fit />, {
    rota: "/fit?segmento=Sa%C3%BAde&tipo=clinica",
    caminho: "/fit",
  });
  const matriz = within(await screen.findByRole("table"));
  expect(matriz.getAllByRole("columnheader").map((c) => c.textContent)).toEqual(
    ["Lead", "Tipo de negócio", "Segmento", "Porte", "Automação"],
  );
  const linha = within(matriz.getByRole("row", { name: /clinica\.example/ }));
  expect(linha.getByRole("cell", { name: "Clínica" })).toBeVisible();
  expect(linha.getByRole("cell", { name: "Saúde" })).toBeVisible();
  expect(linha.getByRole("cell", { name: "Médio" })).toBeVisible();
});

it("mostra cards de métrica do fit e usa o vocabulário Lead", async () => {
  renderComRota(<Fit />, { rota: "/fit", caminho: "/fit" });
  await screen.findByRole("table");
  const indicadores = within(
    screen.getByRole("group", { name: "Indicadores do fit" }),
  );
  const valor = (rotulo: string) =>
    indicadores.getByText(rotulo).closest("div")?.querySelector("dd")
      ?.textContent;
  expect(valor("Leads")).toContain("3");
  expect(valor("Ofertas ativas")).toContain("1");
  expect(valor("Pares pontuados")).toContain("1");
  expect(indicadores.queryByText(/Fit alto/)).not.toBeInTheDocument();
  expect(indicadores.getAllByRole("term").map((t) => t.textContent)).toEqual([
    "Leads",
    "Ofertas ativas",
    "Pares pontuados",
  ]);
  expect(screen.getByRole("searchbox", { name: "Buscar lead" })).toBeVisible();
  expect(screen.getByText(/3 leads · 1 de 3 pares pontuados/)).toBeVisible();
  expect(
    screen.queryByText(/\blojas?\b(?!\.example)/i),
  ).not.toBeInTheDocument();
});

it("filtra os cards de métrica junto com a busca", async () => {
  const user = userEvent.setup();
  renderComRota(<Fit />, { rota: "/fit", caminho: "/fit" });
  await screen.findByRole("table");
  await user.type(
    screen.getByRole("searchbox", { name: "Buscar lead" }),
    "contas",
  );
  const indicadores = within(
    screen.getByRole("group", { name: "Indicadores do fit" }),
  );
  expect(
    indicadores.getByText("Leads").closest("div")?.querySelector("dd"),
  ).toHaveTextContent("1");
  expect(
    indicadores
      .getByText("Pares pontuados")
      .closest("div")
      ?.querySelector("dd"),
  ).toHaveTextContent("0");
});
