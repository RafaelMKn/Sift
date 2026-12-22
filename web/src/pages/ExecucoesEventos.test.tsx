// Eventos, funil, duplicar e fim da execução no detalhe, sobre as rotas reais (#251),
// com `fetch` falso e dados sintéticos.
import { act, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  abrir,
  atualizar,
  bloco,
  botao,
  ID,
  passar,
  responder,
  segurarLeitura,
  servir,
  usarRelogio,
  ZERADO,
} from "../test/monitorHttp";
import { screen, userEvent, within } from "../test/render";
import {
  eventoDaApi,
  itemDaApi,
  itensDaApi,
  resposta,
  SEM_DURAVEL,
} from "../test/servidorDeTarefas";

afterEach(() => vi.useRealTimers());

describe("eventos", () => {
  it("mostra em ordem, com rótulo, ação e motivo, sem atribuir fonte", async () => {
    abrir(
      servir(
        "falhou",
        {},
        {
          eventos: [
            eventoDaApi(1, "execucao_criada", { estado_novo: "na_fila" }),
            eventoDaApi(2, "item_concluido", { acao: "coletar" }),
            eventoDaApi(3, "execucao_falhou", { motivo: "item_falhou" }),
          ],
        },
      ),
    );
    const eventos = await bloco("Eventos");
    await within(eventos).findAllByRole("listitem");
    expect(
      within(eventos)
        .getAllByRole("listitem")
        .map((l) => l.textContent?.replace(/ 10\/01.*/, "")),
    ).toEqual([
      "#1 Execução criada",
      "#2 Item concluído (coletar)",
      "#3 Execução falhou (item_falhou)",
    ]);
    expect(document.body.textContent).not.toMatch(
      /Sem fonte|Eventos por fonte/,
    );
  });

  it("um evento desconhecido aparece com o nome recebido", async () => {
    abrir(
      servir("rodando", {}, { eventos: [eventoDaApi(1, "evento_do_futuro")] }),
    );
    expect(await screen.findByText(/evento_do_futuro/)).toBeVisible();
  });

  it("o polling pede só o que vem depois da última sequência e não repete", async () => {
    const eventos = [eventoDaApi(1), eventoDaApi(2)];
    const servidor = servir("rodando", {}, { eventos });
    usarRelogio();
    abrir(servidor, 1000);
    await passar(0);
    eventos.push(eventoDaApi(3));
    await passar(1000);
    await passar(1000);
    expect(servidor.lidos("eventos")).toEqual([
      "depois=0&limite=500",
      "depois=2&limite=500",
      "depois=3&limite=500",
    ]);
    const lista = screen.getByRole("region", { name: "Eventos" });
    expect(within(lista).getAllByRole("listitem")).toHaveLength(3);
  });

  it.each([
    ["proximo repetido", { eventos: [eventoDaApi(3)], proximo: 2 }],
    ["item malformado", { eventos: [{ sequencia: 3 }], proximo: null }],
  ])(
    "%s vira alerta e preserva os eventos já lidos, até a recuperação",
    async (_nome, corpo) => {
      const servidor = servir(
        "rodando",
        {},
        { eventos: [eventoDaApi(1), eventoDaApi(2)] },
      );
      abrir(servidor);
      await screen.findByText("#2");
      responder(servidor, "/eventos", () => resposta(200, corpo));
      await atualizar();
      const alerta = await screen.findByRole("alert");
      expect(alerta).toHaveTextContent("Não foi possível carregar os eventos.");
      expect(screen.getByText("#2")).toBeVisible();
      expect(servidor.lidos("eventos")).toHaveLength(2);
      servidor.interceptar(undefined);
      await userEvent.click(
        within(alerta).getByRole("button", { name: "Tentar de novo" }),
      );
      await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    },
  );

  it("carregando, erro sem dados e vazio são estados diferentes", async () => {
    const servidor = servir();
    const soltar = segurarLeitura(servidor, "/eventos");
    abrir(servidor);
    const eventos = await bloco("Eventos");
    const carregando = within(eventos).getByText("Carregando os eventos…");
    expect(carregando).toHaveAttribute("aria-live", "polite");
    expect(eventos).not.toHaveTextContent("Nenhum evento");
    await soltar();
    expect(
      await within(eventos).findByText("Nenhum evento registrado até agora."),
    ).toHaveAttribute("aria-live", "polite");
  });

  it("falha na primeira leitura não diz que não há eventos", async () => {
    const servidor = servir();
    responder(servidor, "/eventos", () => resposta(500, {}));
    abrir(servidor);
    await screen.findByRole("alert");
    expect(await bloco("Eventos")).not.toHaveTextContent(
      /Nenhum evento|Carregando/,
    );
  });

  it("mostra os 20 mais recentes e abre os anteriores por um botão", async () => {
    abrir(
      servir(
        "rodando",
        {},
        { eventos: Array.from({ length: 21 }, (_, i) => eventoDaApi(i + 1)) },
      ),
    );
    await screen.findByText("#21");
    expect(screen.queryByText("#1")).toBeNull();
    const abrirTodos = botao("Mostrar todos os 21 eventos");
    expect(abrirTodos).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(abrirTodos);
    expect(screen.getByText("#1")).toBeVisible();
    await userEvent.click(botao("Mostrar só os 20 mais recentes"));
    expect(screen.queryByText("#1")).toBeNull();
  });

  it("com exatamente 20 eventos não há o que abrir", async () => {
    abrir(
      servir(
        "rodando",
        {},
        { eventos: Array.from({ length: 20 }, (_, i) => eventoDaApi(i + 1)) },
      ),
    );
    expect(await screen.findByText("#1")).toBeVisible();
    expect(screen.queryByRole("button", { name: /Mostrar/ })).toBeNull();
  });
});

describe("funil", () => {
  const numeros = (funil: HTMLElement) =>
    Object.fromEntries(
      within(funil)
        .getAllByRole("term")
        .map((t) => [
          t.textContent,
          t.parentElement?.querySelector("dd")?.textContent,
        ]),
    );

  it("mostra os cinco estados do campo funil, sem encontrados nem únicos", async () => {
    const funil = {
      pendente: 4,
      em_execucao: 1,
      concluido: 3,
      falhou: 2,
      cancelado: 0,
    };
    abrir(servir("rodando", { feitos: 3, total: 10, funil }));
    const secao = await bloco("Funil");
    expect(numeros(secao)).toEqual({
      Pendentes: "4",
      "Em execução": "1",
      Concluídos: "3",
      Falharam: "2",
      Cancelados: "0",
    });
    expect(secao).toHaveTextContent("3 de 10 itens feitos");
    expect(secao).toHaveTextContent("Funil por fonte: ainda não disponível.");
    expect(secao).not.toHaveTextContent(/Encontrados|Únicos|Investigados/);
  });

  it("zeros que a API mandou aparecem como zeros", async () => {
    abrir(servir("rodando", { feitos: 0, total: 0, funil: ZERADO }));
    expect(Object.values(numeros(await bloco("Funil")))).toEqual(
      Array(5).fill("0"),
    );
  });

  it("sem o campo, só feitos e total", async () => {
    abrir(servir("rodando", { feitos: 3, total: 7 }));
    expect(numeros(await bloco("Funil"))).toEqual({ Feitos: "3", Total: "7" });
  });

  it("campo inválido vira erro visível e o último funil bom fica", async () => {
    const servidor = servir("rodando", {
      funil: { ...ZERADO, concluido: 8 },
    });
    abrir(servidor);
    await bloco("Funil");
    servidor.mudar(ID, { funil: { ...ZERADO, concluido: "9" } });
    await atualizar();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /formato inesperado.*Mostrando os últimos dados carregados/,
    );
    expect(numeros(await bloco("Funil")).Concluídos).toBe("8");
  });
});

describe("fim da execução", () => {
  it("lê os últimos eventos e itens depois do estado terminal e então para", async () => {
    const eventos = [eventoDaApi(1)];
    const itens = [itemDaApi(1, "em_execucao")];
    const servidor = servir("rodando", {}, { eventos, itens });
    usarRelogio();
    abrir(servidor, 1000);
    await passar(0);
    await passar(0);
    // A leitura dos eventos sai antes de a execução terminar e a do detalhe, depois.
    let virou = false;
    servidor.interceptar(async (_metodo, caminho) => {
      if (virou || !caminho.includes("/eventos")) return undefined;
      virou = true;
      const antiga = resposta(200, { eventos: [], proximo: null });
      servidor.mudar(ID, { estado_execucao: "concluida" });
      eventos.push(eventoDaApi(2, "execucao_concluida"));
      itens[0].estado = "concluido";
      return antiga;
    });
    await passar(1000);
    await passar(1000);
    expect(screen.getByRole("banner")).toHaveTextContent("Concluída");
    expect(screen.getByText(/Execução concluída/)).toBeVisible();
    expect(
      within(screen.getByRole("table")).getByText("Concluído"),
    ).toBeVisible();
    const total = servidor.chamadas.length;
    await passar(10_000);
    expect(servidor.chamadas).toHaveLength(total);
  });

  it("o estado da execução fica numa região anunciada", async () => {
    abrir(servir("concluida"));
    const tag = await screen.findByText("Concluída", { selector: ".tag" });
    expect(tag.closest("[aria-live]")).toHaveAttribute("aria-live", "polite");
  });
});

describe("duplicar", () => {
  const duplicar = () => botao(/Duplicar pesquisa/);

  it("oferece o link e abre a execução nova", async () => {
    const servidor = servir("concluida");
    abrir(servidor);
    await bloco("Funil");
    await userEvent.click(duplicar());
    await userEvent.click(
      await screen.findByRole("link", { name: "Abrir a execução nova" }),
    );
    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: `Execução ${ID}-copia-1`,
      }),
    ).toHaveFocus();
    await waitFor(() =>
      expect(screen.getByRole("banner")).toHaveTextContent("Na fila"),
    );
    expect(servidor.pedidos("duplicar")).toBe(1);
  });

  it("clique duplo faz um POST só, com o botão desabilitado em voo", async () => {
    const servidor = servir("concluida");
    abrir(servidor);
    await bloco("Funil");
    const soltar = segurarLeitura(servidor, "/duplicar");
    await userEvent.dblClick(duplicar());
    expect(duplicar()).toBeDisabled();
    await userEvent.click(duplicar());
    await soltar();
    expect(
      await screen.findByRole("link", { name: "Abrir a execução nova" }),
    ).toBeVisible();
    expect(servidor.pedidos()).toBe(1);
  });

  const INCERTA =
    "A cópia pode ter sido criada: confira a lista de execuções antes de repetir.";
  it.each([
    [
      "409",
      () =>
        resposta(409, {
          detail: "Já existe um processamento da planilha em andamento",
        }),
      "Já existe um processamento da planilha em andamento",
      false,
    ],
    [
      "404",
      () => resposta(404, { detail: "Tarefa não encontrada" }),
      "Tarefa não encontrada",
      false,
    ],
    [
      "falha de rede",
      () => {
        throw new TypeError("Failed to fetch");
      },
      "Não foi possível falar com o servidor.",
      true,
    ],
    ["500", () => resposta(500, {}), "erro (500)", true],
    ["201 inválido", () => resposta(201, {}), "formato inesperado", true],
  ])(
    "%s mostra o motivo, sem link e sem repetir o POST",
    async (_nome, fabricar, motivo, incerta) => {
      const servidor = servir("concluida");
      usarRelogio();
      abrir(servidor, 1000);
      await passar(0);
      responder(servidor, "/duplicar", fabricar);
      act(() => duplicar().click());
      await passar(0);
      const alerta = screen.getByRole("alert");
      expect(alerta).toHaveTextContent(`Não foi possível duplicar: `);
      expect(alerta).toHaveTextContent(motivo);
      if (incerta) expect(alerta).toHaveTextContent(INCERTA);
      else expect(alerta).not.toHaveTextContent(INCERTA);
      expect(screen.queryByRole("link", { name: /execução nova/ })).toBeNull();
      await passar(10_000);
      expect(servidor.pedidos()).toBe(1);
      expect(duplicar()).toBeEnabled();
    },
  );
});

describe("execução durável desligada", () => {
  it("cada bloco mostra o motivo, sem alerta, e o resto da tela funciona", async () => {
    const servidor = servir(
      undefined,
      { feitos: 1, total: 4 },
      { duravel: false },
    );
    abrir(servidor);
    for (const nome of ["Eventos", "Itens"])
      await waitFor(async () =>
        expect(await bloco(nome)).toHaveTextContent(
          `Indisponível: ${SEM_DURAVEL}`,
        ),
      );
    expect(screen.queryByRole("alert")).toBeNull();
    expect(await bloco("Funil")).toHaveTextContent("Feitos1Total4");
    servidor.mudar(ID, { feitos: 2 });
    await atualizar();
    await waitFor(async () =>
      expect(await bloco("Funil")).toHaveTextContent("Feitos2Total4"),
    );
  });
});

describe("o que a API não informa", () => {
  it("resultado parcial, meta, orçamento e funil por fonte seguem indisponíveis", async () => {
    abrir(
      servir(
        "rodando",
        { funil: ZERADO },
        { itens: itensDaApi(2), eventos: [eventoDaApi(1)] },
      ),
    );
    for (const nome of ["Resultados parciais", "Meta e orçamento"])
      expect(await bloco(nome)).toHaveTextContent("Ainda não disponível");
    expect(await bloco("Funil")).toHaveTextContent(
      "Funil por fonte: ainda não disponível.",
    );
    await screen.findByRole("table");
    expect(document.body.textContent).not.toMatch(
      /estimativa|previs[ãa]o|restante|\beta\b|falta[mn]? \d/i,
    );
  });
});
