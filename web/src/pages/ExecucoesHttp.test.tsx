// O monitor sobre a fonte HTTP (as rotas reais de tarefas), com `fetch` falso e dados sintéticos.
import { act, fireEvent, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { criarFonteHttp } from "../execucoes/fonteHttp";
import { ESTADOS_EXECUCAO } from "../execucoes/tipos";
import { adiavel, renderMonitor } from "../test/execucoes";
import { screen, userEvent, within } from "../test/render";
import {
  criarServidorDeTarefas,
  resposta,
  tarefa,
} from "../test/servidorDeTarefas";

type Servidor = ReturnType<typeof criarServidorDeTarefas>;

const idDe = (estado: string) => `run-${estado}`;

function abrir(servidor: Servidor, rota = "/execucoes", intervaloPadraoMs = 0) {
  return renderMonitor(criarFonteHttp({ fetchImpl: servidor.fetch }), {
    rota,
    intervaloPadraoMs,
  });
}

const botoes = () =>
  screen
    .queryAllByRole("button")
    .filter((b) =>
      /^(Pausar|Retomar|Cancelar execução|Duplicar pesquisa)/.test(
        b.textContent ?? "",
      ),
    );

const botao = (nome: RegExp | string) =>
  screen.getByRole("button", { name: nome });

async function abrirDetalhe(servidor: Servidor, id: string) {
  abrir(servidor, `/execucoes/${id}`);
  await screen.findByRole("heading", { level: 2, name: "Funil" });
}

describe("lista sobre as rotas reais", () => {
  it("mostra uma linha por tarefa, com o rótulo do estado_execucao", async () => {
    const servidor = criarServidorDeTarefas(
      ESTADOS_EXECUCAO.map((e) => tarefa(idDe(e), e)),
    );
    abrir(servidor);
    const tabela = await screen.findByRole("table", { name: "Execuções" });
    expect(within(tabela).getAllByRole("row")).toHaveLength(9);
    // "pausada" aparece como Pausada, não como o `estado` legado (na_fila).
    const pausada = within(tabela).getByRole("row", { name: /run-pausada/ });
    expect(within(pausada).getByText("Pausada")).toBeInTheDocument();
    const cancelada = within(tabela).getByRole("row", {
      name: /run-cancelada/,
    });
    expect(within(cancelada).getByText("Cancelada")).toBeInTheDocument();
  });

  it("mostra o motivo de parada (motivo, ou erro quando só ele existe)", async () => {
    const servidor = criarServidorDeTarefas([
      tarefa("run-a", "falhou", { motivo: "orcamento_esgotado" }),
      tarefa("run-b", "cancelada", { erro: "Tarefa cancelada" }),
    ]);
    abrir(servidor);
    const tabela = await screen.findByRole("table", { name: "Execuções" });
    expect(within(tabela).getByText("orcamento_esgotado")).toBeVisible();
    expect(within(tabela).getByText("Tarefa cancelada")).toBeVisible();
  });

  it("estado vazio explica o que acontece", async () => {
    abrir(criarServidorDeTarefas([]));
    expect(await screen.findByText("Nenhuma execução ainda")).toBeVisible();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it.each([
    ["rede", () => Promise.reject(new TypeError("Failed to fetch"))],
    ["5xx", () => Promise.resolve(resposta(503, { detail: "x" }))],
  ])(
    "falha de %s mostra alerta com saída e se recupera",
    async (_nome, falha) => {
      const servidor = criarServidorDeTarefas([tarefa("run-a", "rodando")]);
      let falhou = false;
      servidor.interceptar(async () => {
        if (falhou) return undefined;
        falhou = true;
        return falha();
      });
      abrir(servidor);
      const alerta = await screen.findByRole("alert");
      expect(alerta).toHaveTextContent(
        "Não foi possível carregar as execuções.",
      );
      await userEvent.click(
        within(alerta).getByRole("button", { name: "Tentar de novo" }),
      );
      expect(
        await screen.findByRole("table", { name: "Execuções" }),
      ).toBeVisible();
    },
  );

  it("aviso neutro para um estado desconhecido, sem quebrar a lista", async () => {
    const servidor = criarServidorDeTarefas([
      tarefa("run-x", "arquivada"),
      tarefa("run-y", "rodando"),
    ]);
    abrir(servidor);
    const tabela = await screen.findByRole("table", { name: "Execuções" });
    expect(within(tabela).getByText("Estado desconhecido")).toBeVisible();
    expect(within(tabela).getByText("Rodando")).toBeVisible();
  });
});

describe("os 8 estados no detalhe", () => {
  // Tabela escrita à mão a partir de execucao.md; não vem do código sob teste.
  const ROTULOS: Record<string, string> = {
    na_fila: "Na fila",
    rodando: "Rodando",
    pausando: "Pausando",
    pausada: "Pausada",
    cancelando: "Cancelando",
    cancelada: "Cancelada",
    concluida: "Concluída",
    falhou: "Falhou",
  };
  const HABILITADOS: Record<string, string[]> = {
    na_fila: ["Pausar", "Cancelar execução", "Duplicar pesquisa"],
    rodando: ["Pausar", "Cancelar execução", "Duplicar pesquisa"],
    pausando: ["Cancelar execução", "Duplicar pesquisa"],
    pausada: ["Retomar", "Cancelar execução", "Duplicar pesquisa"],
    cancelando: ["Duplicar pesquisa"],
    cancelada: ["Duplicar pesquisa"],
    concluida: ["Duplicar pesquisa"],
    falhou: ["Duplicar pesquisa"],
  };

  it.each(ESTADOS_EXECUCAO)(
    "%s tem rótulo e só os botões coerentes",
    async (estado) => {
      const servidor = criarServidorDeTarefas([tarefa(idDe(estado), estado)]);
      await abrirDetalhe(servidor, idDe(estado));
      const cabecalho = screen.getByRole("banner");
      expect(within(cabecalho).getByText(ROTULOS[estado])).toBeVisible();
      expect(botoes().map((b) => b.textContent)).toEqual([
        "Pausar",
        "Retomar",
        "Cancelar execução",
        "Duplicar pesquisa",
      ]);
      const habilitados = botoes()
        .filter((b) => !(b as HTMLButtonElement).disabled)
        .map((b) => b.textContent);
      expect(habilitados).toEqual(HABILITADOS[estado]);
    },
  );

  it("estado desconhecido mostra um aviso neutro e nenhum botão de ação", async () => {
    const servidor = criarServidorDeTarefas([tarefa("run-x", "arquivada")]);
    await abrirDetalhe(servidor, "run-x");
    expect(
      screen.getByText(/Estado desconhecido \(“arquivada”\)/),
    ).toBeVisible();
    expect(botoes()).toHaveLength(0);
    expect(screen.queryByRole("group")).not.toBeInTheDocument();
    expect(
      screen.getByRole("region", { name: "Motivo de parada" }),
    ).toHaveTextContent("não dá para dizer se ela parou");
  });

  it("sem estado_execucao (execução durável desligada) também é desconhecido", async () => {
    const servidor = criarServidorDeTarefas([tarefa("run-x", undefined)]);
    await abrirDetalhe(servidor, "run-x");
    expect(screen.getByRole("status")).toHaveTextContent(
      /^Estado desconhecido\. Os controles/,
    );
    expect(botoes()).toHaveLength(0);
  });
});

describe("controles idempotentes", () => {
  it("duplo clique com resposta imediata faz um pedido só", async () => {
    const servidor = criarServidorDeTarefas([tarefa("run-a", "rodando")]);
    await abrirDetalhe(servidor, "run-a");
    await userEvent.dblClick(botao("Pausar"));
    await waitFor(() =>
      expect(screen.getByRole("banner")).toHaveTextContent("Pausando"),
    );
    expect(servidor.pedidos()).toBe(1);
    expect(servidor.pedidos("pausar")).toBe(1);
  });

  it("segundo clique com o POST pendente não dispara outro pedido", async () => {
    const servidor = criarServidorDeTarefas([tarefa("run-a", "rodando")]);
    await abrirDetalhe(servidor, "run-a");
    const espera = adiavel<void>();
    servidor.interceptar(async (metodo) => {
      if (metodo === "POST") await espera.promessa;
      return undefined;
    });
    const usuario = userEvent.setup();
    await usuario.click(botao("Pausar"));
    expect(botao(/Pausar/)).toBeDisabled();
    await usuario.click(botao(/Pausar/));
    await usuario.click(botao(/Retomar/));
    expect(servidor.pedidos()).toBe(1);
    await act(async () => espera.resolver());
    await waitFor(() =>
      expect(screen.getByRole("banner")).toHaveTextContent("Pausando"),
    );
    expect(servidor.pedidos()).toBe(1);
  });

  it("um 409 depois do clique mostra a mensagem do servidor e relê a tarefa", async () => {
    const servidor = criarServidorDeTarefas([tarefa("run-a", "pausada")]);
    await abrirDetalhe(servidor, "run-a");
    // Outro processo retomou e a tarefa já roda: o servidor recusa o pedido.
    servidor.mudar("run-a", { estado_execucao: "rodando" });
    const leituras = servidor.leituras("run-a");
    await userEvent.click(botao("Retomar"));
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(
      "Não foi possível retomar: Não é possível retomar a tarefa: ela está rodando.",
    );
    await waitFor(() =>
      expect(screen.getByRole("banner")).toHaveTextContent("Rodando"),
    );
    expect(servidor.leituras("run-a")).toBe(leituras + 1);
    expect(botao("Pausar")).toBeEnabled();
  });

  it("falha de rede no pedido avisa, mantém o estado anterior e deixa tentar de novo", async () => {
    const servidor = criarServidorDeTarefas([tarefa("run-a", "rodando")]);
    await abrirDetalhe(servidor, "run-a");
    let cair = true;
    servidor.interceptar(async (metodo) => {
      if (metodo === "POST" && cair) {
        cair = false;
        throw new TypeError("Failed to fetch");
      }
      return undefined;
    });
    await userEvent.click(botao("Pausar"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Não foi possível pausar: Não foi possível falar com o servidor.",
    );
    expect(screen.getByRole("banner")).toHaveTextContent("Rodando");
    await userEvent.click(botao("Pausar"));
    await waitFor(() =>
      expect(screen.getByRole("banner")).toHaveTextContent("Pausando"),
    );
  });

  it("cancelar uma tarefa na fila termina com a data de término na resposta e na releitura", async () => {
    const servidor = criarServidorDeTarefas([
      tarefa("run-a", "na_fila", { terminada_em: null }),
    ]);
    await abrirDetalhe(servidor, "run-a");
    await userEvent.click(botao("Cancelar execução"));
    await userEvent.click(
      await screen.findByRole("button", { name: "Confirmar cancelamento" }),
    );
    await waitFor(() =>
      expect(screen.getByRole("banner")).toHaveTextContent("Cancelada"),
    );
    await waitFor(() =>
      expect(
        screen.getByText("Terminada", { selector: "dt" }).parentElement,
      ).toHaveTextContent("10/01/2026, 11:00:00 UTC"),
    );
    // Terminada, a execução só aceita ser duplicada.
    expect(
      botoes()
        .filter((b) => !(b as HTMLButtonElement).disabled)
        .map((b) => b.textContent),
    ).toEqual(["Duplicar pesquisa"]);
  });

  it("a resposta de um pedido não muda outra execução aberta depois dele", async () => {
    const servidor = criarServidorDeTarefas([
      tarefa("run-a", "rodando"),
      tarefa("run-b", "pausada"),
    ]);
    abrir(servidor, "/execucoes/run-a");
    await screen.findByRole("heading", { level: 2, name: "Funil" });
    const espera = adiavel<void>();
    servidor.interceptar(async (metodo, caminho) => {
      if (metodo === "POST" && caminho.includes("run-a")) await espera.promessa;
      return undefined;
    });
    const usuario = userEvent.setup();
    await usuario.click(botao("Pausar"));
    await usuario.click(
      screen.getByRole("link", { name: /Todas as execuções/ }),
    );
    await usuario.click(await screen.findByRole("link", { name: "run-b" }));
    await screen.findByRole("heading", { level: 1, name: /Execução run-b/ });
    await waitFor(() =>
      expect(screen.getByRole("banner")).toHaveTextContent("Pausada"),
    );
    await act(async () => espera.resolver());
    // A resposta de run-a (pausando) chegou depois: run-b continua como estava.
    expect(screen.getByRole("banner")).toHaveTextContent("Pausada");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(servidor.pedidos("pausar")).toBe(1);
  });
});

// Só o cancelamento pede confirmação. A confirmação aberta vale para o estado em
// que foi aberta: se a releitura trouxer outro em que cancelar não vale mais, ela
// fecha com um aviso e nenhum POST sai (L-110). O servidor recusaria com 409.
describe("confirmação de cancelamento aberta enquanto o estado muda", () => {
  afterEach(() => vi.useRealTimers());

  async function abrirConfirmacao(servidor: Servidor) {
    await abrirDetalhe(servidor, "run-a");
    await userEvent.click(botao("Cancelar execução"));
    await screen.findByRole("button", { name: "Confirmar cancelamento" });
  }

  const confirmacao = () =>
    screen.queryByRole("button", { name: "Confirmar cancelamento" });

  it.each([
    ["concluida", "Concluída"],
    ["falhou", "Falhou"],
    ["cancelada", "Cancelada"],
    ["cancelando", "Cancelando"],
  ])(
    "se a releitura trouxer %s, a confirmação fecha com aviso e nenhum POST sai",
    async (novo, rotulo) => {
      const servidor = criarServidorDeTarefas([tarefa("run-a", "rodando")]);
      await abrirConfirmacao(servidor);
      servidor.mudar("run-a", { estado_execucao: novo });
      await userEvent.click(botao("Atualizar agora"));
      await waitFor(() =>
        expect(screen.getByRole("banner")).toHaveTextContent(rotulo),
      );
      expect(confirmacao()).toBeNull();
      expect(screen.getByRole("status")).toHaveTextContent(
        "O estado da execução mudou",
      );
      expect(botao("Cancelar execução")).toBeDisabled();
      expect(servidor.pedidos()).toBe(0);
    },
  );

  it("o polling também fecha a confirmação, e o foco não cai no corpo da página", async () => {
    const servidor = criarServidorDeTarefas([tarefa("run-a", "rodando")]);
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    abrir(servidor, "/execucoes/run-a", 1000);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    // O user-event espera um timer real; com relógio falso o clique vai direto.
    fireEvent.click(botao("Cancelar execução"));
    expect(confirmacao()).not.toBeNull();
    servidor.mudar("run-a", { estado_execucao: "concluida" });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(screen.getByRole("banner")).toHaveTextContent("Concluída");
    expect(confirmacao()).toBeNull();
    expect(botao("Duplicar pesquisa")).toHaveFocus();
    expect(servidor.pedidos()).toBe(0);
  });

  it("caso de controle: com o estado ainda compatível a confirmação segue e faz um POST só", async () => {
    const servidor = criarServidorDeTarefas([tarefa("run-a", "rodando")]);
    await abrirConfirmacao(servidor);
    // Outro processo pediu a pausa: cancelar ainda vale em pausando.
    servidor.mudar("run-a", { estado_execucao: "pausando" });
    await userEvent.click(botao("Atualizar agora"));
    await waitFor(() =>
      expect(screen.getByRole("banner")).toHaveTextContent("Pausando"),
    );
    expect(confirmacao()).not.toBeNull();
    expect(screen.queryByText(/O estado da execução mudou/)).toBeNull();
    await userEvent.dblClick(botao("Confirmar cancelamento"));
    await waitFor(() =>
      expect(screen.getByRole("banner")).toHaveTextContent("Cancelando"),
    );
    expect(servidor.pedidos()).toBe(1);
    expect(servidor.pedidos("cancelar")).toBe(1);
  });

  it("a confirmação segue enquanto cancelar vale e só fecha quando deixa de valer", async () => {
    const servidor = criarServidorDeTarefas([tarefa("run-a", "pausada")]);
    await abrirConfirmacao(servidor);
    servidor.mudar("run-a", { estado_execucao: "na_fila" });
    await userEvent.click(botao("Atualizar agora"));
    // Na fila cancelar ainda vale: a confirmação não fecha.
    await waitFor(() =>
      expect(screen.getByRole("banner")).toHaveTextContent("Na fila"),
    );
    expect(confirmacao()).not.toBeNull();
    servidor.mudar("run-a", { estado_execucao: "concluida" });
    await userEvent.click(botao("Atualizar agora"));
    await waitFor(() => expect(confirmacao()).toBeNull());
    expect(botao("Pausar")).toBeDisabled();
    expect(botao("Retomar")).toBeDisabled();
    expect(servidor.pedidos()).toBe(0);
  });
});

describe("polling", () => {
  afterEach(() => vi.useRealTimers());

  async function abrirComRelogio(servidor: Servidor, id: string) {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    abrir(servidor, `/execucoes/${id}`, 1000);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
  }

  async function passar(ms: number) {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ms);
    });
  }

  it.each(["cancelada", "concluida", "falhou"])(
    "em %s nenhuma leitura sai depois da primeira",
    async (estado) => {
      const servidor = criarServidorDeTarefas([tarefa("run-a", estado)]);
      await abrirComRelogio(servidor, "run-a");
      expect(screen.getByRole("banner")).toBeVisible();
      expect(servidor.leituras("run-a")).toBe(1);
      await passar(10_000);
      expect(servidor.leituras("run-a")).toBe(1);
    },
  );

  it.each(["na_fila", "rodando", "pausando", "pausada", "cancelando"])(
    "em %s o polling continua",
    async (estado) => {
      const servidor = criarServidorDeTarefas([tarefa("run-a", estado)]);
      await abrirComRelogio(servidor, "run-a");
      await passar(3000);
      expect(servidor.leituras("run-a")).toBe(4);
    },
  );

  it("um estado desconhecido não é tratado como terminal", async () => {
    const servidor = criarServidorDeTarefas([tarefa("run-a", "arquivada")]);
    await abrirComRelogio(servidor, "run-a");
    await passar(3000);
    expect(servidor.leituras("run-a")).toBe(4);
  });

  it("para na leitura que traz o estado terminal, nem uma a mais", async () => {
    const servidor = criarServidorDeTarefas([tarefa("run-a", "cancelando")]);
    await abrirComRelogio(servidor, "run-a");
    await passar(2000);
    expect(servidor.leituras("run-a")).toBe(3);
    servidor.mudar("run-a", { estado_execucao: "cancelada" });
    await passar(1000);
    expect(servidor.leituras("run-a")).toBe(4);
    expect(screen.getByRole("banner")).toHaveTextContent("Cancelada");
    await passar(10_000);
    expect(servidor.leituras("run-a")).toBe(4);
  });

  it("'Atualizar agora' ainda lê uma vez uma tarefa terminada", async () => {
    const servidor = criarServidorDeTarefas([tarefa("run-a", "concluida")]);
    await abrirComRelogio(servidor, "run-a");
    await act(async () => {
      screen.getByRole("button", { name: "Atualizar agora" }).click();
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(servidor.leituras("run-a")).toBe(2);
    await passar(10_000);
    expect(servidor.leituras("run-a")).toBe(2);
  });
});

describe("nada inventado", () => {
  it("sem o campo funil, só feitos e total; parciais e orçamento seguem indisponíveis", async () => {
    const servidor = criarServidorDeTarefas([
      tarefa("run-a", "rodando", { feitos: 3, total: 7 }),
    ]);
    await abrirDetalhe(servidor, "run-a");
    const funil = screen.getByRole("region", { name: "Funil" });
    const rotulos = within(funil)
      .getAllByRole("term")
      .map((t) => t.textContent);
    expect(rotulos).toEqual(["Feitos", "Total"]);
    expect(
      within(funil)
        .getAllByRole("definition")
        .map((d) => d.textContent),
    ).toEqual(["3", "7"]);
    expect(funil).toHaveTextContent("Funil por fonte: ainda não disponível.");
    for (const nome of ["Resultados parciais", "Meta e orçamento"])
      expect(screen.getByRole("region", { name: nome })).toHaveTextContent(
        "Ainda não disponível",
      );
    expect(document.body.textContent).not.toMatch(
      /Encontrados|Únicos|Investigados|Pendentes|Falharam|Sem fonte|estimativa|previs[ãa]o|restante|\beta\b/i,
    );
  });

  it("sem feitos e total válidos, o funil diz que ainda não há dado", async () => {
    const servidor = criarServidorDeTarefas([
      tarefa("run-a", "rodando", { feitos: 9, total: 3 }),
    ]);
    await abrirDetalhe(servidor, "run-a");
    const funil = screen.getByRole("region", { name: "Funil" });
    expect(funil).toHaveTextContent("Ainda não disponível");
    expect(within(funil).queryAllByRole("term")).toHaveLength(0);
  });

  it("total zero (ainda na fila) mostra 0 e 0 sem barra de progresso", async () => {
    const servidor = criarServidorDeTarefas([
      tarefa("run-a", "na_fila", { feitos: 0, total: 0, iniciada_em: null }),
    ]);
    await abrirDetalhe(servidor, "run-a");
    const funil = screen.getByRole("region", { name: "Funil" });
    expect(
      within(funil)
        .getAllByRole("definition")
        .map((d) => d.textContent),
    ).toEqual(["0", "0"]);
    expect(within(funil).queryByRole("progressbar")).not.toBeInTheDocument();
  });

  it("feitos igual a total no limite mostra a barra cheia", async () => {
    const servidor = criarServidorDeTarefas([
      tarefa("run-a", "concluida", { feitos: 5, total: 5 }),
    ]);
    await abrirDetalhe(servidor, "run-a");
    const barra = within(
      screen.getByRole("region", { name: "Funil" }),
    ).getByRole("progressbar");
    expect(barra).toHaveAttribute("max", "5");
    expect(barra).toHaveAttribute("value", "5");
  });

  it("o motivo de parada vem de motivo e de erro", async () => {
    const servidor = criarServidorDeTarefas([
      tarefa("run-a", "falhou", {
        motivo: "item_falhou",
        erro: "TimeoutError: sem resposta",
      }),
      tarefa("run-b", "cancelada", { erro: "Tarefa cancelada" }),
      tarefa("run-c", "concluida"),
    ]);
    await abrirDetalhe(servidor, "run-a");
    const bloco = screen.getByRole("region", { name: "Motivo de parada" });
    expect(bloco).toHaveTextContent("item_falhou");
    expect(bloco).toHaveTextContent("TimeoutError: sem resposta");
  });

  it("terminada sem motivo nem erro diz que não há motivo registrado", async () => {
    const servidor = criarServidorDeTarefas([tarefa("run-c", "concluida")]);
    await abrirDetalhe(servidor, "run-c");
    expect(
      screen.getByRole("region", { name: "Motivo de parada" }),
    ).toHaveTextContent("A execução parou sem motivo registrado.");
  });
});

describe("estados de erro e teclado no detalhe", () => {
  it("tarefa inexistente tem tela própria, sem alerta", async () => {
    abrir(criarServidorDeTarefas([]), "/execucoes/nao-existe");
    expect(await screen.findByText("Execução não encontrada")).toBeVisible();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("falha 5xx ao carregar oferece tentar de novo e se recupera", async () => {
    const servidor = criarServidorDeTarefas([tarefa("run-a", "rodando")]);
    let primeira = true;
    servidor.interceptar(async () => {
      if (!primeira) return undefined;
      primeira = false;
      return resposta(500, { detail: "x" });
    });
    abrir(servidor, "/execucoes/run-a");
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("Não foi possível carregar a execução.");
    await userEvent.click(
      within(alerta).getByRole("button", { name: "Tentar de novo" }),
    );
    expect(
      await screen.findByRole("heading", { level: 2, name: "Funil" }),
    ).toBeVisible();
  });

  it("só o teclado pausa: Tab até o botão e Enter", async () => {
    const servidor = criarServidorDeTarefas([tarefa("run-a", "rodando")]);
    await abrirDetalhe(servidor, "run-a");
    const usuario = userEvent.setup();
    const alvo = botao("Pausar");
    for (let i = 0; i < 12 && document.activeElement !== alvo; i++)
      await usuario.tab();
    expect(alvo).toHaveFocus();
    await usuario.keyboard("{Enter}");
    await waitFor(() =>
      expect(screen.getByRole("banner")).toHaveTextContent("Pausando"),
    );
    expect(servidor.pedidos("pausar")).toBe(1);
  });

  it("só o teclado cancela: Enter pede confirmação, foco vai à confirmação e Enter confirma", async () => {
    const servidor = criarServidorDeTarefas([tarefa("run-a", "pausada")]);
    await abrirDetalhe(servidor, "run-a");
    const usuario = userEvent.setup();
    const alvo = botao("Cancelar execução");
    for (let i = 0; i < 12 && document.activeElement !== alvo; i++)
      await usuario.tab();
    await usuario.keyboard("{Enter}");
    const confirmar = await screen.findByRole("button", {
      name: "Confirmar cancelamento",
    });
    await waitFor(() => expect(confirmar).toHaveFocus());
    expect(servidor.pedidos()).toBe(0);
    await usuario.keyboard("{Enter}");
    await waitFor(() =>
      expect(screen.getByRole("banner")).toHaveTextContent("Cancelada"),
    );
    expect(servidor.pedidos("cancelar")).toBe(1);
  });
});

// O servidor falso segue o contrato; sem isso os testes acima provariam pouco.
describe("servidor falso", () => {
  it("recusa como a API: 404 para id inexistente e 409 para transição inválida", async () => {
    const servidor = criarServidorDeTarefas([tarefa("run-a", "rodando")]);
    const fonte = criarFonteHttp({ fetchImpl: servidor.fetch });
    await expect(fonte.pausar("nao-existe")).rejects.toMatchObject({
      codigo: "nao_encontrada",
    });
    await expect(fonte.retomar("run-a")).rejects.toMatchObject({
      codigo: "transicao_invalida",
    });
  });
});
