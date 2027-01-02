import { useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api, type FitProduto, type LinhaFit, type Oferta } from "../../api";
import {
  criterioSintetico,
  LINHAS_DO_CONTRATO,
  ROTULO_DA_SITUACAO,
  registroDoFit,
  situacoesDaLinha,
} from "../../test/notaPorCriterio";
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

describe("nota por critério no Fit com portfólio (issue 589)", () => {
  // O jsdom não tem o diálogo modal nativo: para o painel, basta abrir e fechar.
  beforeEach(() => {
    HTMLDialogElement.prototype.showModal = function (this: HTMLDialogElement) {
      this.open = true;
    };
    HTMLDialogElement.prototype.close = function (this: HTMLDialogElement) {
      this.open = false;
      this.dispatchEvent(new Event("close"));
    };
  });
  const comDez: Oferta = {
    ...oferta,
    criterios: Array.from(
      { length: 10 },
      (_, i) => `Critério sintético ${i + 1}`,
    ),
  };
  const comCelulas = (...celulas: FitProduto[]) => {
    vi.mocked(api.fit).mockResolvedValue({
      produtos: [comDez],
      linhas: celulas.map((celula, i) => ({
        ...(linhas[i] as LinhaFit),
        celulas: { Automação: celula },
      })),
      disponivel: true,
      motivo: null,
      produtos_desconhecidos: [],
    });
    vi.mocked(api.produtos).mockResolvedValue([comDez]);
  };
  const abrirMatriz = () =>
    renderComRota(<Fit />, { rota: "/fit", caminho: "/fit" });
  const cel = (lead: string, descricao: string) =>
    screen.findByRole("button", {
      name: `${lead} × Automação: ${descricao}`,
    });
  const painel = () =>
    within(screen.getByRole("dialog", { name: "Automação" }));
  const resultados = () =>
    within(
      painel().getByRole("list", { name: "Resultado por critério" }),
    ).getAllByRole("listitem");

  it.each(LINHAS_DO_CONTRATO)(
    "$caso: matriz, painel e ranking dizem a nota e a conta",
    async (linha) => {
      comCelulas(registroDoFit("Automação", linha));
      const user = userEvent.setup();
      abrirMatriz();

      const celula = await cel("clinica.example", linha.conta);
      expect(celula).toHaveTextContent(String(linha.nota ?? "—"));
      await user.click(celula);
      expect(painel().getByText(linha.conta)).toBeInTheDocument();
      const situacoes = situacoesDaLinha(linha);
      const itens = resultados();
      expect(itens).toHaveLength(situacoes.length);
      for (const [i, situacao] of situacoes.entries()) {
        const item = within(itens[i] as HTMLElement);
        expect(
          item.getByText(ROTULO_DA_SITUACAO[situacao]),
        ).toBeInTheDocument();
        expect(item.queryAllByRole("link")).toHaveLength(
          situacao === "sem_informacao" ? 0 : 1,
        );
      }
      await user.click(painel().getByRole("button", { name: "Fechar" }));

      await user.click(
        within(screen.getByRole("table")).getByRole("button", {
          name: "Automação",
        }),
      );
      const posicao = linha.estado === "pontuado" ? "1º " : "";
      const item = screen.getByRole("button", {
        name: `${posicao}clinica.example, ${linha.conta}. Ver justificativa`,
      });
      expect(within(item).getByText(linha.conta)).toBeInTheDocument();
    },
  );

  it("separa a nota 0 do proibido, lado a lado e sem depender da cor", async () => {
    const [, , , zero] = LINHAS_DO_CONTRATO;
    comCelulas(registroDoFit("Automação", zero), {
      produto: "Automação",
      estado: "proibido",
      nota: 0,
      criterios: [],
    });
    const user = userEvent.setup();
    abrirMatriz();

    expect(await cel("clinica.example", zero.conta)).toHaveTextContent("0");
    const proibido = await cel("contas.example", "proibido");
    expect(proibido).toHaveTextContent("proib");
    await user.click(proibido);
    expect(
      painel().getByText("Oferta proibida pela política de elegibilidade."),
    ).toBeInTheDocument();
    expect(painel().queryByText(/de 10 ·/)).not.toBeInTheDocument();
    expect(painel().queryByRole("list")).not.toBeInTheDocument();
    expect(painel().queryByText(/critérios antigos/)).not.toBeInTheDocument();
  });

  it("registro antigo abre com a frase dos critérios antigos", async () => {
    const user = userEvent.setup();
    abrirMatriz();
    await user.click(await cel("clinica.example", "nota 7"));
    expect(
      painel().getByText(
        "Nota calculada com os critérios antigos. Analise de novo para atualizar.",
      ),
    ).toBeInTheDocument();
    // Sem o texto guardado, a lista de hoje não o substitui: ela fica só embaixo.
    expect(painel().getByText("Critério não informado.")).toBeInTheDocument();
    expect(painel().getAllByText("Processo recorrente")).toHaveLength(1);
    expect(
      painel().queryByRole("list", { name: "Resultado por critério" }),
    ).not.toBeInTheDocument();
  });

  it("registro antigo com o critério guardado mostra o texto dele", async () => {
    comCelulas({
      produto: "Automação",
      estado: "pontuado",
      nota: 7,
      criterio_alcancado: "Critério guardado na análise",
    });
    const user = userEvent.setup();
    abrirMatriz();
    await user.click(await cel("clinica.example", "nota 7"));
    expect(
      painel().getByText("Critério guardado na análise"),
    ).toBeInTheDocument();
    expect(
      painel().queryByText("Critério não informado."),
    ).not.toBeInTheDocument();
  });

  it("mostra trecho e endereço do site como texto, sem HTML nem link montado", async () => {
    const trecho =
      'Pedidos <em>on-line</em> <a href="https://empresa.example/x">aqui</a>';
    comCelulas({
      produto: "Automação",
      estado: "pontuado",
      nota: 10,
      criterios: [
        {
          ...criterioSintetico(1, "atende"),
          trecho,
          fonte: "https://empresa.example/pedidos",
        },
        {
          ...criterioSintetico(2, "atende"),
          fonte: "empresa.example/<b>sem esquema</b>",
        },
      ],
    });
    const user = userEvent.setup();
    abrirMatriz();
    await user.click(
      await cel("clinica.example", "nota 10 de 10 · atende 2 de 2 critérios"),
    );

    const [primeiro, segundo] = resultados() as [HTMLElement, HTMLElement];
    expect(within(primeiro).getByText(`“${trecho}”`)).toBeInTheDocument();
    expect(primeiro.querySelector("em")).toBeNull();
    const links = within(primeiro).getAllByRole("link");
    expect(links.map((a) => a.getAttribute("href"))).toEqual([
      "https://empresa.example/pedidos",
    ]);
    expect(
      within(segundo).getByText("empresa.example/<b>sem esquema</b>"),
    ).toBeInTheDocument();
    expect(segundo.querySelector("b")).toBeNull();
    expect(within(segundo).queryByRole("link")).not.toBeInTheDocument();
  });

  it("a legenda diz as faixas da nota e o rótulo do proibido", async () => {
    abrirMatriz();
    const legenda = within(
      await screen.findByRole("list", { name: "Legenda das notas" }),
    );
    expect(
      legenda.getAllByRole("listitem").map((li) => li.textContent),
    ).toEqual([
      "9–10Atende quase todos os critérios",
      "6–8Atende a maioria dos critérios",
      "3–5Atende parte dos critérios",
      "0–2Atende poucos ou nenhum critério",
      "proibProibido pela política",
      "revRevisão humana",
      "—Sem dados para pontuar",
    ]);
  });
});
