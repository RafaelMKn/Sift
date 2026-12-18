import { Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { api, type Fila as DadosFila, type Loja } from "../../api";
import { renderComRota, screen, userEvent, within } from "../../test/render";
import Fila from "../Fila";

vi.mock("../../api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../../api")>();
  return {
    ...real,
    api: {
      ...real.api,
      fila: vi.fn(),
      status: vi.fn(),
      tarefas: vi.fn(),
      lotes: vi.fn(),
      previaLote: vi.fn(),
      ativarLote: vi.fn(),
    },
  };
});

const vazia: DadosFila = {
  lojas: [],
  resumo: {
    total: 0,
    com_alerta: 0,
    rodada: null,
    criterio_fila: "",
    por_status: {
      liberada: 0,
      parcial: 0,
      falhou: 0,
      duplicada: 0,
      revisao_humana: 0,
      aguardando_verificacao: 0,
    },
  },
};

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.fila).mockResolvedValue(vazia);
  vi.mocked(api.status).mockResolvedValue({
    saida: "",
    tem_dados: false,
    planilha_padrao: "leads.csv",
    ia: {
      provedor_ativo: "openai",
      modelo: "",
      modelo_verificacao: "",
      modelo_analise: "",
      configurado: true,
      motivo_indisponivel: null,
      modos_disponiveis: [],
      cli_local_disponivel: false,
    },
  });
  vi.mocked(api.tarefas).mockResolvedValue([]);
  vi.mocked(api.lotes).mockResolvedValue({ ativo: null, lotes: [] });
});

function ConsultaSonda() {
  return <output aria-label="Consulta">{useLocation().search}</output>;
}

function abrirFila() {
  const user = userEvent.setup();
  renderComRota(
    <Routes>
      <Route path="/" element={<Fila />} />
      <Route path="/consulta" element={<ConsultaSonda />} />
    </Routes>,
  );
  return user;
}

it("mostra Entrada na fila vazia e alterna as abas por teclado", async () => {
  const user = abrirFila();
  await screen.findByRole("heading", {
    name: "Ainda não há resultado para mostrar",
  });
  const entrada = screen.getByRole("region", { name: "Entrada" });
  const abas = within(entrada).getByRole("tablist");
  const url = within(abas).getByRole("tab", {
    name: "URL avulsa",
    selected: true,
  });
  const csv = within(abas).getByRole("tab", {
    name: "Planilha CSV",
    selected: false,
  });
  expect(within(entrada).getByRole("tabpanel", { name: "URL avulsa" }).id).toBe(
    url.getAttribute("aria-controls"),
  );

  await user.tab();
  expect(url).toHaveFocus();
  await user.keyboard("{ArrowRight}");
  expect(csv).toHaveFocus();
  expect(csv).toHaveAttribute("aria-selected", "true");
  expect(
    within(entrada).getByRole("tabpanel", { name: "Planilha CSV" }).id,
  ).toBe(csv.getAttribute("aria-controls"));
  await user.keyboard("{ArrowLeft}");
  expect(url).toHaveFocus();
  expect(url).toHaveAttribute("aria-selected", "true");
});

it("não navega com URL em branco e vincula o erro ao campo", async () => {
  const user = abrirFila();
  await screen.findByRole("heading", {
    name: "Ainda não há resultado para mostrar",
  });
  const painel = within(screen.getByRole("tabpanel", { name: "URL avulsa" }));
  const campo = painel.getByRole("textbox", { name: "URL do lead" });
  await user.type(campo, "   ");
  await user.click(painel.getByRole("button", { name: "Gerar Raio-X" }));

  expect(painel.getByRole("alert")).toHaveTextContent("Informe a URL do lead.");
  expect(campo).toHaveAccessibleDescription("Informe a URL do lead.");
  expect(campo).toHaveAttribute("aria-invalid", "true");
  expect(screen.queryByLabelText("Consulta")).not.toBeInTheDocument();
});

it("abre a consulta com a URL aparada e codificada", async () => {
  const user = abrirFila();
  const campo = await screen.findByRole("textbox", { name: "URL do lead" });
  await user.type(
    campo,
    "  https://exemplo.test/a?q=x+y&cor=azul#topo  {Enter}",
  );

  expect(screen.getByRole("status", { name: "Consulta" })).toHaveTextContent(
    "?url=https%3A%2F%2Fexemplo.test%2Fa%3Fq%3Dx%2By%26cor%3Dazul%23topo",
  );
});

const dimensoes: Loja["dimensoes"] = {
  comercial: {
    estado: "liberada",
    motivo: null,
    evidencias: [{ trecho: "Frete grátis", tipo: "observado" }],
  },
  cs: { estado: "pendente", motivo: "sem página de contato", evidencias: [] },
  suporte: { estado: "nao_avaliada", motivo: null, evidencias: [] },
  risco: { estado: "nao_avaliada", motivo: null, evidencias: [] },
};

function criarLoja(extra: Partial<Loja>): Loja {
  return {
    id: "1",
    url_bruta: "https://alfa.test",
    url_limpa: "https://alfa.test",
    url_final: null,
    dominio: "alfa.test",
    status: "liberada",
    motivo_status: null,
    status_coleta: null,
    decisao_guardrail: null,
    coletado_em: null,
    fonte: null,
    tem_markdown: false,
    contatos: null,
    dimensoes,
    dimensoes_liberadas: 1,
    alertas: [],
    pendencias: [],
    hil: false,
    tipo_negocio: null,
    potencial: null,
    potencial_justificativa: null,
    segmento: null,
    porte: null,
    segmento_porte_justificativa: null,
    segmento_porte_trecho: null,
    fit: null,
    rodada: null,
    posicao: null,
    ...extra,
  };
}

const lote = {
  lote_id: "lote-7",
  arquivo_original: "leads-julho.csv",
  criado_em: "2026-12-01T10:00:00Z",
  terminado_em: null,
  total_urls: 2,
  ignoradas: 0,
  coluna_url: "url",
  estado: "concluido" as const,
  erro: null,
  tarefa_id: null,
  pasta: "lotes/lote-7",
  ativo: true,
};

const comDados: DadosFila = {
  lojas: [
    criarLoja({
      id: "1",
      dominio: "alfa.test",
      url_bruta: "https://alfa.test",
      posicao: 1,
      potencial: 80,
      segmento: "Moda feminina",
      porte: "pequeno",
      tipo_negocio: "ecommerce",
    }),
    criarLoja({
      id: "2",
      dominio: "beta.test",
      url_bruta: "https://beta.test",
      posicao: 2,
      potencial: 60,
      segmento: "Odontologia",
      porte: "medio",
      tipo_negocio: "clinica",
    }),
  ],
  resumo: {
    total: 2,
    com_alerta: 0,
    rodada: null,
    criterio_fila: "",
    lote,
    por_status: {
      liberada: 2,
      parcial: 0,
      falhou: 0,
      duplicada: 0,
      revisao_humana: 0,
      aguardando_verificacao: 0,
    },
  },
};

it("mostra os cinco cards de métricas do lote mesmo com verificações pendentes", async () => {
  vi.mocked(api.fila).mockResolvedValue({
    ...comDados,
    lojas: [
      ...comDados.lojas,
      criarLoja({ id: "3", status: "aguardando_verificacao" }),
    ],
    resumo: {
      ...comDados.resumo,
      total: 3,
      por_status: { ...comDados.resumo.por_status, aguardando_verificacao: 1 },
    },
  });
  abrirFila();
  const indicadores = await screen.findByLabelText("Indicadores do lote");
  const cards = within(indicadores);

  expect(cards.getAllByRole("term")).toHaveLength(5);
  expect(cards.getByText("Entradas").nextElementSibling).toHaveTextContent(
    /^3/,
  );
  expect(
    cards.getByText("Raio-X liberado").nextElementSibling,
  ).toHaveTextContent(/^2/);
});

it("mantém o card Entrada no topo quando a fila tem dados", async () => {
  vi.mocked(api.fila).mockResolvedValue(comDados);
  abrirFila();
  await screen.findByRole("region", { name: "Leads da fila" });
  const entrada = screen.getByRole("region", { name: "Entrada" });
  expect(
    within(entrada).getByRole("tab", { name: "URL avulsa", selected: true }),
  ).toBeInTheDocument();
  expect(
    entrada.compareDocumentPosition(
      screen.getByRole("region", { name: "Leads da fila" }),
    ),
  ).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
});

it("na aba Planilha CSV mostra prévia, coluna de URL e histórico de lotes", async () => {
  vi.mocked(api.lotes).mockResolvedValue({
    ativo: "lote-7",
    lotes: [
      lote,
      {
        ...lote,
        lote_id: "lote-6",
        arquivo_original: "leads-junho.csv",
        ativo: false,
      },
    ],
  });
  vi.mocked(api.previaLote).mockResolvedValue({
    arquivo: "novos.csv",
    encoding: "utf-8",
    delimitador: ",",
    colunas: ["id", "site", "url"],
    coluna_url: "url",
    previa: [{ id: "1", site: "https://a.test", url: "https://b.test" }],
    total_urls: 1,
    ignoradas: 0,
    ids_gerados: false,
  });
  vi.mocked(api.ativarLote).mockResolvedValue({
    ...lote,
    lote_id: "lote-6",
    ativo: true,
  });
  const user = abrirFila();
  await user.click(await screen.findByRole("tab", { name: "Planilha CSV" }));
  const painel = within(screen.getByRole("tabpanel", { name: "Planilha CSV" }));

  expect(painel.getByText("Nenhum arquivo escolhido")).toBeVisible();
  const seletor = painel.getByLabelText("Escolher arquivo");
  await user.tab();
  expect(seletor).toHaveFocus();

  const arquivo = new File(
    ["id,site,url\n1,https://a.test,https://b.test\n"],
    "novos.csv",
    { type: "text/csv" },
  );
  await user.upload(seletor, arquivo);
  expect(painel.getByText(arquivo.name)).toBeVisible();
  expect(
    painel.queryByText("Nenhum arquivo escolhido"),
  ).not.toBeInTheDocument();
  expect(await painel.findByText("https://b.test")).toBeInTheDocument();
  expect(api.previaLote).toHaveBeenCalledWith(arquivo, undefined);
  const coluna = painel.getByRole("combobox", { name: "Coluna de URL" });
  expect(coluna).toHaveValue("url");

  await user.selectOptions(coluna, "site");
  expect(api.previaLote).toHaveBeenLastCalledWith(arquivo, "site");

  expect(await painel.findByText("leads-junho.csv")).toBeInTheDocument();
  await user.click(painel.getByRole("button", { name: "Usar este lote" }));
  expect(api.ativarLote).toHaveBeenCalledWith("lote-6");
});

it("marca a pílula do filtro atual e transfere o estado ao escolher outro filtro", async () => {
  vi.mocked(api.fila).mockResolvedValue(comDados);
  const user = abrirFila();
  const filtros = within(
    await screen.findByRole("group", { name: "Filtrar por status" }),
  );
  const todos = filtros.getByRole("button", { pressed: true });
  expect(todos).toHaveClass("pill");
  expect(todos).toHaveAccessibleName("Todos 2");

  const liberadas = filtros.getByRole("button", {
    name: "Liberadas 2",
    pressed: false,
  });
  expect(liberadas).toHaveClass("pill");
  await user.click(liberadas);
  expect(liberadas).toHaveAttribute("aria-pressed", "true");
  expect(todos).toHaveAttribute("aria-pressed", "false");
});

it("organiza a fila como tabela de leads com painel lateral e atalho para o selecionado", async () => {
  vi.mocked(api.fila).mockResolvedValue(comDados);
  abrirFila();
  expect(
    await screen.findByRole("heading", { level: 1, name: "Fila de leads" }),
  ).toBeInTheDocument();
  const tabela = within(screen.getByRole("region", { name: "Leads da fila" }));
  expect(
    tabela.getByRole("columnheader", { name: "Lead" }),
  ).toBeInTheDocument();
  expect(
    document.body.querySelector(".queue-grid table.queue-table"),
  ).not.toBeNull();
  expect(
    tabela.getByRole("table", { name: "Leads da fila" }),
  ).toBeInTheDocument();
  const painel = screen.getByRole("complementary", {
    name: "Lead selecionado: alfa.test",
  });
  expect(tabela.getByRole("link", { name: "Ver selecionado" })).toHaveAttribute(
    "href",
    `#${painel.id}`,
  );
  expect(painel).toHaveAttribute("tabindex", "-1");
});

it("baixa o CSV com filtro, busca e lote ativos", async () => {
  vi.mocked(api.fila).mockResolvedValue(comDados);
  const user = abrirFila();
  const tabela = within(
    await screen.findByRole("region", { name: "Leads da fila" }),
  );
  expect(tabela.getByRole("link", { name: "Baixar CSV" })).toHaveAttribute(
    "href",
    "/api/fila/exportar.csv?lote_id=lote-7",
  );

  await user.click(tabela.getByRole("button", { name: /^Liberadas/ }));
  await user.type(tabela.getByRole("searchbox"), "beta");
  expect(tabela.getByRole("link", { name: "Baixar CSV" })).toHaveAttribute(
    "href",
    "/api/fila/exportar.csv?filtro=liberadas&q=beta&lote_id=lote-7",
  );
});

it("seta para baixo move a seleção e o painel mostra Segmento, Porte e Tipo de negócio", async () => {
  vi.mocked(api.fila).mockResolvedValue(comDados);
  const user = abrirFila();
  const tabela = within(
    await screen.findByRole("region", { name: "Leads da fila" }),
  );
  const primeira = tabela.getByRole("row", { name: /alfa\.test/ });
  const segunda = tabela.getByRole("row", { name: /beta\.test/ });
  expect(primeira).toHaveAttribute("aria-selected", "true");
  const painel = within(
    screen.getByRole("complementary", { name: "Lead selecionado: alfa.test" }),
  );
  expect(painel.getByText("Moda feminina")).toBeInTheDocument();
  expect(painel.getByText("Pequeno")).toBeInTheDocument();
  expect(painel.getByText("E-commerce")).toBeInTheDocument();

  primeira.focus();
  await user.keyboard("{ArrowDown}");
  expect(segunda).toHaveAttribute("aria-selected", "true");
  expect(segunda).toHaveFocus();
  const painel2 = within(
    screen.getByRole("complementary", { name: "Lead selecionado: beta.test" }),
  );
  expect(painel2.getByText("Odontologia")).toBeInTheDocument();
  expect(painel2.getByText("Médio")).toBeInTheDocument();
  expect(painel2.getByText("Clínica")).toBeInTheDocument();
});
