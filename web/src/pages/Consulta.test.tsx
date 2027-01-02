import { act } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api, type Loja, type StatusServidor, type Tarefa } from "../api";
import { definirTema, lerTema, useTema } from "../tema";
import { renderComRota, screen, within } from "../test/render";
import Consulta from "./Consulta";

vi.mock("../api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api")>();
  return {
    ...real,
    api: {
      ...real.api,
      consultar: vi.fn(),
      tarefa: vi.fn(),
      loja: vi.fn(),
      status: vi.fn(),
      tarefas: vi.fn(),
    },
  };
});

const status: StatusServidor = {
  saida: "",
  tem_dados: false,
  planilha_padrao: "",
  ia: {
    provedor_ativo: "openai",
    configurado: true,
    motivo_indisponivel: null,
    modelo: "",
    modelo_verificacao: "",
    modelo_analise: "",
    modos_disponiveis: ["openai"],
    cli_local_disponivel: false,
  },
};
const tarefa: Tarefa = {
  id: "t-1",
  tipo: "consulta",
  estado: "concluida",
  etapa: "Concluída",
  feitos: 1,
  total: 1,
  criada_em: "2026-01-01T10:00:00Z",
  terminada_em: "2026-01-01T10:00:08Z",
  erro: null,
  url: "https://exemplo.test/catalogo",
  resultado_id: "C1",
};

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.status).mockResolvedValue(status);
  vi.mocked(api.tarefas).mockResolvedValue([]);
});

it("sem URL, orienta a ir para a Entrada e mostra consultas recentes", async () => {
  vi.mocked(api.tarefas).mockResolvedValue([
    tarefa,
    { ...tarefa, id: "lote-1", tipo: "lote", url: undefined },
  ]);
  const { container } = renderComRota(<Consulta />, { rota: "/consulta" });

  const entrada = screen.getByRole("link", { name: "Ir para a Entrada" });
  expect(entrada).toHaveAttribute("href", "/");
  const vazio = entrada.closest<HTMLElement>(".empty-state");
  expect(vazio).not.toBeNull();
  // biome-ignore lint/style/noNonNullAssertion: asserção de teste: valor nulo falha o teste
  expect(within(vazio!).getByRole("heading")).toBeVisible();
  const historico = screen.getByRole("region", {
    name: "Consultas desta sessão",
  });
  expect(
    await within(historico).findByText("exemplo.test/catalogo"),
  ).toBeVisible();
  expect(within(historico).getAllByRole("listitem")).toHaveLength(1);
  expect(container.querySelector("form")).not.toBeInTheDocument();
  expect(api.consultar).not.toHaveBeenCalled();
});

it("acompanha a URL com um único disparo no StrictMode e exibe o Raio-X ao concluir", async () => {
  const rodando: Tarefa = {
    ...tarefa,
    estado: "rodando",
    etapa: "Coletando a página",
    terminada_em: null,
  };
  const naoAvaliada = {
    estado: "nao_avaliada",
    motivo: null,
    evidencias: [],
  } as const;
  const dimensao = { ...naoAvaliada, evidencias: [] };
  const loja: Loja = {
    id: "C1",
    // biome-ignore lint/style/noNonNullAssertion: asserção de teste: valor nulo falha o teste
    url_bruta: rodando.url!,
    url_limpa: null,
    url_final: null,
    dominio: "exemplo.test",
    status: "parcial",
    motivo_status: null,
    status_coleta: null,
    decisao_guardrail: null,
    coletado_em: null,
    fonte: null,
    tem_markdown: false,
    contatos: null,
    dimensoes: {
      comercial: dimensao,
      cs: dimensao,
      suporte: dimensao,
      risco: dimensao,
    },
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
  };
  // biome-ignore lint/correctness/noComponentHookFactories: componente local do teste usa valores do caso e não é reutilizado
  function ConsultaComTema() {
    const { tema } = useTema();
    return (
      <div data-tema={tema}>
        <Consulta />
      </div>
    );
  }

  vi.useFakeTimers();
  const temaOriginal = lerTema();
  vi.mocked(api.consultar).mockResolvedValue(rodando);
  vi.mocked(api.tarefa)
    .mockResolvedValueOnce(rodando)
    .mockResolvedValue(tarefa);
  vi.mocked(api.loja).mockResolvedValue(loja);
  const { container } = renderComRota(<ConsultaComTema />, {
    rota: "/consulta?url=https%3A%2F%2Fexemplo.test%2Fcatalogo",
    strict: true,
  });

  try {
    await act(async () => {
      definirTema(temaOriginal === "claro" ? "preto" : "claro");
    });
    expect(container.querySelector("form")).not.toBeInTheDocument();
    expect(api.consultar).toHaveBeenCalledExactlyOnceWith(
      "https://exemplo.test/catalogo",
    );
    // biome-ignore lint/style/noNonNullAssertion: asserção de teste: valor nulo falha o teste
    const etapa = screen
      .getByText("Coleta das páginas")
      .closest<HTMLElement>("li")!;
    expect(within(etapa).getByText("Em andamento")).toBeVisible();
    expect(etapa).toHaveAttribute("aria-current", "step");
    expect(api.loja).not.toHaveBeenCalled();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1500);
    });
    expect(api.loja).toHaveBeenCalledExactlyOnceWith("C1");
    expect(screen.getByRole("heading", { name: "exemplo.test" })).toBeVisible();
    expect(screen.getByLabelText("Tempo decorrido")).toHaveTextContent("8 s");
    expect(
      screen.getByRole("link", { name: "Abrir em página própria" }),
    ).toHaveAttribute("href", "/lojas/C1");
    expect(api.consultar).toHaveBeenCalledTimes(1);
  } finally {
    await act(async () => {
      definirTema(temaOriginal);
    });
  }
});

it("mostra a frase legível quando a tarefa falha", async () => {
  const falhou: Tarefa = {
    ...tarefa,
    estado: "falhou",
    etapa: "Coletando a página",
    resultado_id: null,
    erro: "getaddrinfo ENOTFOUND exemplo.test",
  };
  vi.mocked(api.consultar).mockResolvedValue({
    ...falhou,
    estado: "rodando",
    erro: null,
  });
  vi.mocked(api.tarefa).mockResolvedValue(falhou);
  renderComRota(<Consulta />, {
    rota: "/consulta?url=https%3A%2F%2Fexemplo.test",
  });

  const alerta = await screen.findByRole("alert");
  expect(alerta).toHaveClass("empty-state");
  expect(
    within(alerta).getByRole("heading", {
      name: "O endereço não existe ou o domínio não responde (falha de DNS).",
    }),
  ).toBeVisible();
  expect(
    within(alerta).getByText("getaddrinfo ENOTFOUND exemplo.test"),
  ).toBeVisible();
  expect(
    within(alerta).getByText("getaddrinfo ENOTFOUND exemplo.test"),
  ).toHaveClass("mono");
  expect(
    within(alerta).getByRole("button", { name: "Tentar de novo" }),
  ).toBeVisible();
  expect(api.loja).not.toHaveBeenCalled();
});

it("mostra no padrão empty-state quando a consulta termina mas o Raio-X não pôde ser lido", async () => {
  vi.mocked(api.consultar).mockResolvedValue({
    ...tarefa,
    estado: "rodando",
    terminada_em: null,
  });
  vi.mocked(api.tarefa).mockResolvedValue(tarefa);
  vi.mocked(api.loja).mockRejectedValue(new Error("HTTP 500"));
  renderComRota(<Consulta />, {
    rota: "/consulta?url=https%3A%2F%2Fexemplo.test",
  });

  const alerta = await screen.findByRole("alert");
  expect(alerta).toHaveClass("empty-state");
  expect(
    within(alerta).getByRole("heading", {
      name: "A consulta terminou, mas o Raio-X não pôde ser lido.",
    }),
  ).toBeVisible();
  expect(within(alerta).getByText("HTTP 500")).toHaveClass("mono");
});

it("avisa com link para /config quando a IA não está configurada", async () => {
  vi.mocked(api.status).mockResolvedValue({
    ...status,
    ia: {
      ...status.ia,
      configurado: false,
      motivo_indisponivel: "Sem chave de API.",
    },
  });
  renderComRota(<Consulta />, { rota: "/consulta" });

  const aviso = await screen.findByRole("note");
  expect(within(aviso).getByText(/Sem chave de API\./)).toBeVisible();
  expect(
    within(aviso).getByRole("link", { name: "Configurar provedor" }),
  ).toHaveAttribute("href", "/config");
});

it("abre com migalha Sift › Consulta por URL e título da página", async () => {
  renderComRota(<Consulta />, { rota: "/consulta" });

  const migalha = screen.getByRole("navigation", { name: "Localização" });
  expect(within(migalha).getByRole("link", { name: "Sift" })).toHaveAttribute(
    "href",
    "/",
  );
  expect(within(migalha).getByText("Consulta por URL")).toHaveAttribute(
    "aria-current",
    "page",
  );
  expect(
    screen.getByRole("heading", { level: 1, name: "Consulta por URL" }),
  ).toBeVisible();
  expect(
    await screen.findByText("Nenhuma consulta feita ainda."),
  ).toBeVisible();
});

it("mostra o erro de envio no padrão empty-state com ação para tentar de novo", async () => {
  vi.mocked(api.consultar).mockRejectedValue(new Error("Failed to fetch"));
  renderComRota(<Consulta />, {
    rota: "/consulta?url=https%3A%2F%2Fexemplo.test",
  });

  const alerta = await screen.findByRole("alert");
  expect(alerta).toHaveClass("empty-state");
  expect(
    within(alerta).getByRole("heading", { name: "A consulta não começou" }),
  ).toBeVisible();
  expect(
    within(alerta).getByText(
      "O servidor do Sift não respondeu. Confira se ele está rodando.",
    ),
  ).toBeVisible();
  expect(
    within(alerta).getByRole("button", { name: "Tentar de novo" }),
  ).toBeVisible();
});

it("histórico: carregando, vazio e erro no padrão empty-state", async () => {
  let resolver: (t: Tarefa[]) => void = () => {};
  vi.mocked(api.tarefas).mockReturnValueOnce(
    new Promise<Tarefa[]>((r) => {
      resolver = r;
    }),
  );
  const { unmount } = renderComRota(<Consulta />, { rota: "/consulta" });
  let historico = screen.getByRole("region", {
    name: "Consultas desta sessão",
  });
  expect(
    within(historico)
      .getByText("Carregando consultas…")
      .closest(".empty-state"),
  ).not.toBeNull();
  expect(
    within(historico).queryByText("Nenhuma consulta feita ainda."),
  ).not.toBeInTheDocument();
  await act(async () => {
    resolver([]);
  });
  expect(
    within(historico)
      .getByText("Nenhuma consulta feita ainda.")
      .closest(".empty-state"),
  ).not.toBeNull();
  unmount();

  vi.mocked(api.tarefas).mockRejectedValue(new Error("boom"));
  renderComRota(<Consulta />, { rota: "/consulta" });
  historico = screen.getByRole("region", { name: "Consultas desta sessão" });
  const erro = await within(historico).findByText(
    /Não foi possível carregar o histórico: boom/,
  );
  expect(erro.closest(".empty-state")).not.toBeNull();
});

afterEach(() => vi.useRealTimers());
