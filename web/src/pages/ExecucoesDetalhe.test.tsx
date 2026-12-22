import { act, fireEvent, render, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Controles } from "../execucoes/Controles";
import { DADOS_PADRAO } from "../execucoes/fixtures";
import { ErroFonte } from "../execucoes/fonte";
import {
  type AcaoDeControle,
  ESTADOS_EXECUCAO,
  podeExecutar,
} from "../execucoes/tipos";
import {
  adiavel,
  fonteEspionada,
  renderMonitor,
  segurar,
} from "../test/execucoes";
import { screen, userEvent, within } from "../test/render";

const rodando = DADOS_PADRAO.execucoes[0];
const botao = (nome: RegExp | string) =>
  screen.getByRole("button", { name: nome });

async function abrir(id: string, fonte = fonteEspionada()) {
  renderMonitor(fonte, { rota: `/execucoes/${id}` });
  await screen.findByRole("heading", { level: 2, name: "Funil" });
  return fonte;
}

function valorDo(rotulo: string): string {
  const dt = screen.getByText(rotulo, { selector: "dt" });
  return dt.parentElement?.querySelector("dd")?.textContent ?? "";
}

describe("funil, orçamento, motivo e parciais", () => {
  it("os contadores batem com registros únicos mesmo com item repetido", async () => {
    await abrir("ex-rodando");
    expect(valorDo("Encontrados (com repetições)")).toBe("5");
    expect(valorDo("Únicos")).toBe("4");
    expect(valorDo("Investigados")).toBe("1");
    expect(valorDo("Em execução")).toBe("1");
    expect(valorDo("Pendentes")).toBe("1");
    expect(valorDo("Falharam")).toBe("1");
    expect(valorDo("Cancelados")).toBe("0");
  });

  it("mostra meta e orçamento gasto, ou diz que a fonte não informou", async () => {
    await abrir("ex-rodando");
    const bloco = screen.getByRole("region", { name: "Meta e orçamento" });
    expect(bloco).toHaveTextContent("Meta: 50");
    expect(bloco).toHaveTextContent("4 de 200 registros lidos");
    expect(within(bloco).getByRole("progressbar")).toHaveAttribute(
      "max",
      "200",
    );
  });

  it("sem orçamento na fonte, não inventa números", async () => {
    await abrir("ex-concluida");
    expect(
      screen.getByRole("region", { name: "Meta e orçamento" }),
    ).toHaveTextContent(
      "Ainda não disponível: a fonte não informou meta nem orçamento.",
    );
  });

  it("execução parada mostra o motivo; execução em curso diz que não parou", async () => {
    await abrir("ex-falhou");
    expect(
      screen.getByRole("region", { name: "Motivo de parada" }),
    ).toHaveTextContent("Orçamento esgotado antes da meta.");
  });

  it("execução em curso diz que ainda não parou", async () => {
    await abrir("ex-rodando");
    expect(
      screen.getByRole("region", { name: "Motivo de parada" }),
    ).toHaveTextContent("A execução ainda não parou.");
  });

  it("agrupa os eventos por fonte e guarda os sem fonte à parte", async () => {
    await abrir("ex-rodando");
    const eventos = await screen.findByRole("region", {
      name: "Eventos por fonte",
    });
    await within(eventos).findByRole("heading", { name: /fonte-sintetica-a/ });
    expect(within(eventos).getByText(/Sem fonte informada/)).toBeVisible();
    expect(within(eventos).getAllByRole("listitem")).toHaveLength(4);
  });

  it("lista os resultados parciais dos itens que os guardaram", async () => {
    await abrir("ex-rodando");
    const bloco = screen.getByRole("region", { name: "Resultados parciais" });
    expect(within(bloco).getAllByRole("listitem")).toHaveLength(1);
    expect(bloco).toHaveTextContent('"achados": 2');
  });

  it("não mostra nenhuma estimativa de término", async () => {
    await abrir("ex-rodando");
    expect(document.body.textContent).not.toMatch(
      /estimativa|previs[ãa]o|restante|\beta\b|falta[mn]? \d/i,
    );
  });
});

describe("estados de erro e vazio", () => {
  it("execução inexistente tem tela própria, sem alerta de erro", async () => {
    renderMonitor(fonteEspionada(), { rota: "/execucoes/nao-existe" });
    expect(await screen.findByText("Execução não encontrada")).toBeVisible();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /Todas as execuções/ }),
    ).toBeVisible();
  });

  it("falha ao carregar a execução oferece tentar de novo e se recupera", async () => {
    const fonte = fonteEspionada();
    fonte.detalhar.mockRejectedValueOnce(
      new ErroFonte("indisponivel", "Sem conexão."),
    );
    renderMonitor(fonte, { rota: "/execucoes/ex-rodando" });
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("Não foi possível carregar a execução.");
    await userEvent.click(
      within(alerta).getByRole("button", { name: "Tentar de novo" }),
    );
    expect(
      await screen.findByRole("heading", { level: 2, name: "Funil" }),
    ).toBeVisible();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("erro parcial: os eventos falham e o resto da tela segue, até a recuperação", async () => {
    const fonte = fonteEspionada();
    fonte.eventos.mockRejectedValueOnce(
      new ErroFonte("indisponivel", "Eventos fora do ar."),
    );
    await abrir("ex-rodando", fonte);
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("Não foi possível carregar os eventos.");
    expect(valorDo("Únicos")).toBe("4");
    await userEvent.click(
      within(alerta).getByRole("button", { name: "Tentar de novo" }),
    );
    await waitFor(() =>
      expect(screen.queryByRole("alert")).not.toBeInTheDocument(),
    );
    expect(await screen.findByText(/#4/)).toBeVisible();
  });

  it("erro parcial: a releitura falha e a tela mantém os últimos dados", async () => {
    const fonte = await abrir("ex-rodando");
    fonte.detalhar.mockRejectedValueOnce(
      new ErroFonte("indisponivel", "Tempo esgotado."),
    );
    await userEvent.click(botao("Atualizar agora"));
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("Não foi possível atualizar a execução.");
    expect(alerta).toHaveTextContent("Mostrando os últimos dados carregados.");
    expect(valorDo("Únicos")).toBe("4");
    await userEvent.click(
      within(alerta).getByRole("button", { name: "Tentar de novo" }),
    );
    await waitFor(() =>
      expect(screen.queryByRole("alert")).not.toBeInTheDocument(),
    );
  });

  it("execução sem eventos e sem itens mostra os vazios", async () => {
    const fonte = fonteEspionada();
    fonte.eventos.mockResolvedValue([]);
    fonte.detalhar.mockResolvedValue({
      execucao: DADOS_PADRAO.execucoes[2],
      itens: [],
      orcamento: null,
    });
    renderMonitor(fonte, { rota: "/execucoes/ex-na-fila" });
    expect(
      await screen.findByText("Nenhum evento registrado até agora."),
    ).toBeVisible();
    expect(
      screen.getByText("Nenhum item guardou resultado parcial."),
    ).toBeVisible();
    expect(valorDo("Encontrados (com repetições)")).toBe("0");
  });
});

describe("controles", () => {
  const habilitados = (estado: (typeof ESTADOS_EXECUCAO)[number]) => {
    const { unmount } = render(
      <Controles estado={estado} aoPedir={async () => {}} />,
    );
    const nomes: Record<AcaoDeControle, string> = {
      pausar: "Pausar",
      retomar: "Retomar",
      cancelar: "Cancelar execução",
      duplicar: "Duplicar pesquisa",
    };
    const ligados = (Object.keys(nomes) as AcaoDeControle[]).filter(
      (a) =>
        !screen
          .getByRole("button", { name: nomes[a] })
          .hasAttribute("disabled"),
    );
    unmount();
    return ligados;
  };

  it.each(ESTADOS_EXECUCAO)(
    "em %s, só habilita o que a tabela do contrato permite",
    (estado) => {
      const esperado = (
        ["pausar", "retomar", "cancelar", "duplicar"] as AcaoDeControle[]
      ).filter((a) => podeExecutar(a, estado));
      expect(habilitados(estado).sort()).toEqual(esperado.sort());
    },
  );

  it("estados terminais só permitem duplicar", () => {
    for (const estado of ["cancelada", "concluida", "falhou"] as const)
      expect(habilitados(estado)).toEqual(["duplicar"]);
  });

  it("clique duplo dispara um pedido só e desabilita os controles até a volta", async () => {
    const fonte = fonteEspionada();
    const volta = segurar(fonte, "pausar");
    await abrir("ex-rodando", fonte);
    await userEvent.dblClick(botao("Pausar"));
    expect(fonte.pausar).toHaveBeenCalledTimes(1);
    for (const nome of ["Retomar", "Duplicar pesquisa", "Cancelar execução"])
      expect(botao(nome)).toBeDisabled();
    expect(botao(/Pausar/)).toBeDisabled();
    volta.resolver();
    await waitFor(() => expect(botao("Duplicar pesquisa")).toBeEnabled());
    expect(fonte.pausar).toHaveBeenCalledTimes(1);
  });

  it("um gesto de dois cliques em Duplicar cria uma só execução com a fonte padrão, que responde na hora", async () => {
    const fonte = await abrir("ex-concluida");
    await userEvent.dblClick(botao("Duplicar pesquisa"));
    await screen.findByRole("status");
    const copias = (await fonte.base.listar()).filter((e) =>
      e.investigation_run_id.startsWith("ex-concluida-copia-"),
    );
    expect(copias.map((e) => e.investigation_run_id)).toEqual([
      "ex-concluida-copia-1",
    ]);
    expect(fonte.duplicar).toHaveBeenCalledTimes(1);
  });

  it("dois gestos separados em Duplicar continuam valendo dois pedidos", async () => {
    const fonte = await abrir("ex-concluida");
    await userEvent.click(botao("Duplicar pesquisa"));
    await waitFor(() => expect(botao("Duplicar pesquisa")).toBeEnabled());
    await userEvent.click(botao("Duplicar pesquisa"));
    await waitFor(() => expect(fonte.duplicar).toHaveBeenCalledTimes(2));
    expect(
      (await fonte.base.listar()).filter((e) =>
        e.investigation_run_id.startsWith("ex-concluida-copia-"),
      ),
    ).toHaveLength(2);
  });

  it("o segundo clique do gesto na confirmação de cancelamento não pede de novo", async () => {
    const aoPedir = vi.fn(async () => {});
    render(<Controles estado="rodando" aoPedir={aoPedir} />);
    await userEvent.click(botao("Cancelar execução"));
    const confirmar = botao("Confirmar cancelamento");
    await act(async () => {
      fireEvent.click(confirmar, { detail: 1 });
      fireEvent.click(confirmar, { detail: 2 });
    });
    expect(aoPedir).toHaveBeenCalledTimes(1);
  });

  it.each(["concluida", "falhou", "cancelada", "cancelando"] as const)(
    "a confirmação aberta fecha, sem pedido, quando o estado vira %s",
    async (novo) => {
      const aoPedir = vi.fn(async () => {});
      const { rerender } = render(
        <Controles estado="rodando" aoPedir={aoPedir} />,
      );
      await userEvent.click(botao("Cancelar execução"));
      expect(botao("Confirmar cancelamento")).toBeVisible();
      rerender(<Controles estado={novo} aoPedir={aoPedir} />);
      expect(
        screen.queryByRole("button", { name: "Confirmar cancelamento" }),
      ).toBeNull();
      expect(screen.getByRole("status")).toHaveTextContent(
        "O estado da execução mudou",
      );
      expect(botao("Cancelar execução")).toBeDisabled();
      expect(aoPedir).not.toHaveBeenCalled();
    },
  );

  it("cancelar uma execução na fila mostra o instante do término na tela", async () => {
    await abrir("ex-na-fila");
    expect(valorDo("Terminada")).toBe("—");
    await userEvent.click(botao("Cancelar execução"));
    await userEvent.click(botao("Confirmar cancelamento"));
    await screen.findByText("Cancelada", { selector: ".tag" });
    await waitFor(() => expect(valorDo("Terminada")).not.toBe("—"));
  });

  it("dois cliques antes de a tela redesenhar também viram um pedido", async () => {
    const fonte = fonteEspionada();
    const volta = segurar(fonte, "pausar");
    await abrir("ex-rodando", fonte);
    const pausar = botao("Pausar");
    act(() => {
      fireEvent.click(pausar);
      fireEvent.click(pausar);
    });
    expect(fonte.pausar).toHaveBeenCalledTimes(1);
    volta.resolver();
    await screen.findByText("Pausando", { selector: ".tag" });
  });

  it("pausar mostra o estado novo e o evento que o pedido gerou", async () => {
    const fonte = await abrir("ex-rodando");
    await userEvent.click(botao("Pausar"));
    await screen.findByText("Pausando", { selector: ".tag" });
    expect(await screen.findByText(/execucao_pausando/)).toBeVisible();
    expect(fonte.eventos).toHaveBeenLastCalledWith("ex-rodando", 4);
  });

  it("depois de pausada, retomar devolve a execução à fila", async () => {
    await abrir("ex-pausada");
    expect(botao("Pausar")).toBeDisabled();
    await userEvent.click(botao("Retomar"));
    await screen.findByText("Na fila", { selector: ".tag" });
    expect(botao("Retomar")).toBeDisabled();
  });

  it("cancelar pede confirmação e só então chama a fonte", async () => {
    const fonte = await abrir("ex-rodando");
    await userEvent.click(botao("Cancelar execução"));
    expect(fonte.cancelar).not.toHaveBeenCalled();
    expect(botao("Confirmar cancelamento")).toHaveFocus();
    await userEvent.click(botao("Manter execução"));
    expect(fonte.cancelar).not.toHaveBeenCalled();
    expect(botao("Cancelar execução")).toHaveFocus();
    await userEvent.click(botao("Cancelar execução"));
    await userEvent.click(botao("Confirmar cancelamento"));
    expect(fonte.cancelar).toHaveBeenCalledTimes(1);
    await screen.findByText("Cancelando", { selector: ".tag" });
  });

  it("duplicar não muda esta tela e oferece abrir a execução nova", async () => {
    const fonte = await abrir("ex-concluida");
    await userEvent.click(botao("Duplicar pesquisa"));
    const aviso = await screen.findByRole("status");
    expect(aviso).toHaveTextContent("Pesquisa duplicada.");
    expect(
      within(aviso).getByRole("link", { name: "Abrir a execução nova" }),
    ).toHaveAttribute("href", "/execucoes/ex-concluida-copia-1");
    expect(fonte.duplicar).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Concluída", { selector: ".tag" })).toBeVisible();
  });

  it("pedido recusado mostra o motivo e libera os controles para tentar de novo", async () => {
    const fonte = fonteEspionada();
    fonte.pausar.mockRejectedValueOnce(
      new ErroFonte("transicao_invalida", "O estado mudou."),
    );
    await abrir("ex-rodando", fonte);
    await userEvent.click(botao("Pausar"));
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(
      "Não foi possível pausar: O estado mudou.",
    );
    await waitFor(() => expect(botao("Pausar")).toBeEnabled());
    await userEvent.click(botao("Pausar"));
    await screen.findByText("Pausando", { selector: ".tag" });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("atualização concorrente", () => {
  it("evento que chega enquanto a ação roda não se perde quando ela termina", async () => {
    const fonte = fonteEspionada();
    const volta = segurar(fonte, "pausar");
    const remotos = [
      ...DADOS_PADRAO.eventos.filter((e) => e.execucao_id === "ex-rodando"),
    ];
    fonte.eventos.mockImplementation(async (_id, depoisDe = 0) =>
      remotos.filter((e) => e.sequencia > depoisDe),
    );
    await abrir("ex-rodando", fonte);

    await userEvent.click(botao("Pausar"));
    remotos.push({
      ...remotos[0],
      event_id: "ex-rodando-e5",
      sequencia: 5,
      evento: "item_concluido_durante_a_acao",
      carga: { fonte: "fonte-sintetica-b" },
    });
    await userEvent.click(botao("Atualizar agora"));
    expect(
      await screen.findByText(/item_concluido_durante_a_acao/),
    ).toBeVisible();

    volta.resolver();
    await screen.findByText("Pausando", { selector: ".tag" });
    expect(screen.getByText(/item_concluido_durante_a_acao/)).toBeVisible();
    expect(
      screen.getAllByText(/item_concluido|Item (concluído|falhou)/),
    ).toHaveLength(4);
    expect(screen.getByText(/Execução iniciada/)).toBeVisible();
  });

  it("leitura emitida antes da ação e respondida depois não desfaz o estado novo", async () => {
    const fonte = fonteEspionada();
    const antiga = adiavel<Awaited<ReturnType<typeof fonte.detalhar>>>();
    const confirmada = adiavel<Awaited<ReturnType<typeof fonte.detalhar>>>();
    await abrir("ex-rodando", fonte);
    const original = await fonte.detalhar("ex-rodando");
    fonte.detalhar
      .mockReturnValueOnce(antiga.promessa)
      .mockReturnValueOnce(confirmada.promessa);
    fonte.pausar.mockResolvedValue({ ...rodando, estado: "pausando" });

    await userEvent.click(botao("Atualizar agora"));
    await userEvent.click(botao("Pausar"));
    await screen.findByText("Pausando", { selector: ".tag" });

    // A leitura antiga volta atrasada, ainda dizendo "rodando": é ignorada.
    antiga.resolver(original);
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.getByText("Pausando", { selector: ".tag" })).toBeVisible();
    expect(
      screen.queryByText("Rodando", { selector: ".tag" }),
    ).not.toBeInTheDocument();

    // A releitura pedida depois da ação confirma o estado novo.
    confirmada.resolver({
      ...original,
      execucao: { ...rodando, estado: "pausada" },
    });
    await screen.findByText("Pausada", { selector: ".tag" });
  });

  it("pedido novo durante uma leitura vira uma releitura logo depois", async () => {
    const fonte = fonteEspionada();
    await abrir("ex-rodando", fonte);
    const lenta = adiavel<Awaited<ReturnType<typeof fonte.detalhar>>>();
    const original = await fonte.detalhar("ex-rodando");
    fonte.detalhar.mockReturnValueOnce(lenta.promessa);
    const antes = fonte.detalhar.mock.calls.length;
    await userEvent.click(botao("Atualizar agora"));
    await userEvent.click(botao("Atualizar agora"));
    expect(fonte.detalhar.mock.calls.length).toBe(antes + 1);
    lenta.resolver(original);
    await waitFor(() =>
      expect(fonte.detalhar.mock.calls.length).toBe(antes + 2),
    );
  });
});

describe("teclado no detalhe", () => {
  it("do link da lista até pausar e cancelar, só com Tab, Enter e Espaço", async () => {
    const fonte = fonteEspionada();
    renderMonitor(fonte);
    const usuario = userEvent.setup();
    await screen.findByRole("table", { name: "Execuções" });
    const link = screen.getByRole("link", { name: "ex-rodando" });
    for (let i = 0; i < 12 && document.activeElement !== link; i++)
      await usuario.tab();
    await usuario.keyboard("{Enter}");
    const titulo = await screen.findByRole("heading", {
      level: 1,
      name: /Execução ex-rodando/,
    });
    await waitFor(() => expect(titulo).toHaveFocus());
    await screen.findByRole("heading", { level: 2, name: "Funil" });

    await usuario.tab();
    expect(botao("Pausar")).toHaveFocus();
    await usuario.keyboard(" ");
    await screen.findByText("Pausando", { selector: ".tag" });
    expect(fonte.pausar).toHaveBeenCalledTimes(1);

    // Com a pausa pedida, o foco segue em um controle que ainda vale.
    await waitFor(() => expect(botao("Cancelar execução")).toBeEnabled());
    expect(document.activeElement).not.toBe(document.body);
    const cancelar = botao("Cancelar execução");
    for (let i = 0; i < 6 && document.activeElement !== cancelar; i++)
      await usuario.tab();
    await usuario.keyboard("{Enter}");
    expect(botao("Confirmar cancelamento")).toHaveFocus();
    await usuario.keyboard("{Enter}");
    await screen.findByText("Cancelando", { selector: ".tag" });
    expect(fonte.cancelar).toHaveBeenCalledTimes(1);
  });

  it("o título recebe o foco ao abrir e o link de volta fica logo antes dele", async () => {
    renderMonitor(fonteEspionada(), { rota: "/execucoes/ex-rodando" });
    await screen.findByRole("heading", { level: 2, name: "Funil" });
    const usuario = userEvent.setup();
    expect(screen.getByRole("heading", { level: 1 })).toHaveFocus();
    await usuario.tab({ shift: true });
    expect(
      screen.getByRole("link", { name: /Todas as execuções/ }),
    ).toHaveFocus();
  });
});
