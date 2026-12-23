// O monitor ligado às rotas de eventos, itens, funil e duplicar (issue 251), sobre a
// fonte HTTP com `fetch` falso e dados sintéticos.
import { act, fireEvent, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { criarFonteHttp } from "../execucoes/fonteHttp";
import { adiavel, renderMonitor } from "../test/execucoes";
import { screen, userEvent, within } from "../test/render";
import {
  criarServidorDeTarefas,
  eventoDaApi,
  eventosDaApi,
  itemDaApi,
  MSG_LOTE_EM_ABERTO,
  MSG_SEM_DURAVEL,
  type OpcoesDoServidor,
  resposta,
  type Tarefa,
  tarefa,
} from "../test/servidorDeTarefas";

type Servidor = ReturnType<typeof criarServidorDeTarefas>;

const ID = "run-a";
const consulta = (estado: string, extra: Record<string, unknown> = {}) =>
  tarefa(ID, estado, { tipo: "consulta", ...extra });
const FUNIL = {
  pendente: 4,
  em_execucao: 1,
  concluido: 3,
  falhou: 2,
  cancelado: 0,
};
const itens = (n: number) =>
  Array.from({ length: n }, (_, i) =>
    itemDaApi(i + 1, i % 2 ? "falhou" : "pendente"),
  );

function criar(t: Tarefa = consulta("rodando"), opcoes: OpcoesDoServidor = {}) {
  return criarServidorDeTarefas([t], opcoes);
}

async function abrir(servidor: Servidor, intervaloPadraoMs = 0) {
  renderMonitor(criarFonteHttp({ fetchImpl: servidor.fetch }), {
    rota: `/execucoes/${ID}`,
    intervaloPadraoMs,
  });
  await screen.findByRole("heading", { level: 2, name: "Funil" });
}

const bloco = (nome: string) => screen.getByRole("region", { name: nome });
const noBloco = (nome: string) => within(bloco(nome));
const sequencias = () =>
  noBloco("Eventos")
    .queryAllByRole("listitem")
    .map((li) => li.textContent?.split(" ")[0]);
const linhas = () =>
  noBloco("Itens")
    .queryAllByRole("row")
    .slice(1)
    .map((tr) => tr.querySelectorAll("td")[1].textContent);
const loja = (n: number) => `https://loja-${n}.example.com/`;
const atualizarAgora = () =>
  userEvent.click(screen.getByRole("button", { name: "Atualizar agora" }));
const botao = (nome: string) => screen.getByRole("button", { name: nome });
const filtrar = (valor: string) =>
  userEvent.selectOptions(screen.getByLabelText("Filtrar por estado"), valor);
const posts = (servidor: Servidor) => servidor.pedidos("duplicar");

async function comRelogio(servidor: Servidor) {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  renderMonitor(criarFonteHttp({ fetchImpl: servidor.fetch }), {
    rota: `/execucoes/${ID}`,
    intervaloPadraoMs: 1000,
  });
  await passar(0);
}

async function passar(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

afterEach(() => vi.useRealTimers());

describe("critério 1: eventos em ordem, sem repetição, incrementais", () => {
  it("cada ciclo pede só o que vem depois da última sequência", async () => {
    const servidor = criar(undefined, {
      eventos: { [ID]: eventosDaApi(2) },
    });
    await abrir(servidor);
    await waitFor(() => expect(sequencias()).toEqual(["#1", "#2"]));
    servidor.registros.eventos[ID].push(eventoDaApi(3, "evento_novo"));
    await atualizarAgora();
    await waitFor(() => expect(sequencias()).toEqual(["#1", "#2", "#3"]));
    expect(servidor.pedidosDe(ID, "eventos").at(-1)).toContain("depois=2&");
    expect(bloco("Eventos")).toHaveTextContent("evento_novo");
    await atualizarAgora();
    await waitFor(() =>
      expect(servidor.pedidosDe(ID, "eventos").at(-1)).toContain("depois=3&"),
    );
    expect(sequencias()).toEqual(["#1", "#2", "#3"]);
  });

  it("item malformado: erro visível, os bons ficam e o resto segue", async () => {
    const servidor = criar(undefined, {
      eventos: {
        [ID]: [eventoDaApi(1), { ...eventoDaApi(2), ts: 5 }, eventoDaApi(3)],
      },
    });
    await abrir(servidor);
    const alerta = await noBloco("Eventos").findByRole("alert");
    expect(alerta).toHaveTextContent("formato inesperado");
    expect(sequencias()).toEqual(["#1"]);
    expect(botao("Pausar")).toBeEnabled();
    // Corrigido o servidor, tentar de novo lê a partir do último bom.
    servidor.registros.eventos[ID][1] = eventoDaApi(2);
    await userEvent.click(
      within(alerta).getByRole("button", { name: "Tentar de novo" }),
    );
    await waitFor(() => expect(sequencias()).toEqual(["#1", "#2", "#3"]));
    expect(noBloco("Eventos").queryByRole("alert")).toBeNull();
    expect(servidor.pedidosDe(ID, "eventos").at(-1)).toContain("depois=1&");
  });

  it("releitura inválida preserva os eventos já mostrados", async () => {
    const servidor = criar(undefined, {
      eventos: { [ID]: eventosDaApi(2) },
    });
    await abrir(servidor);
    await waitFor(() => expect(sequencias()).toHaveLength(2));
    servidor.interceptar((_m, caminho) =>
      caminho.includes("/eventos?")
        ? resposta(200, { eventos: [eventoDaApi(1)], proximo: null })
        : undefined,
    );
    await atualizarAgora();
    await noBloco("Eventos").findByRole("alert");
    expect(sequencias()).toEqual(["#1", "#2"]);
  });

  it("proximo repetido não entra em laço", async () => {
    const servidor = criar();
    let pedidos = 0;
    servidor.interceptar((_m, caminho) => {
      if (!caminho.includes("/eventos?")) return undefined;
      pedidos += 1;
      return resposta(200, { eventos: [eventoDaApi(1)], proximo: 1 });
    });
    await abrir(servidor);
    await noBloco("Eventos").findByRole("alert");
    expect(sequencias()).toEqual(["#1"]);
    expect(pedidos).toBe(2);
  });

  it("evento desconhecido aparece com o nome recebido, sem fonte inventada", async () => {
    const servidor = criar(undefined, {
      eventos: {
        [ID]: [eventoDaApi(1, "algo_que_a_tela_nao_conhece", { fonte: "x" })],
      },
    });
    await abrir(servidor);
    expect(
      await noBloco("Eventos").findByText(/algo_que_a_tela_nao_conhece/),
    ).toBeVisible();
    expect(bloco("Eventos")).not.toHaveTextContent(/fonte/i);
  });

  it("acima de 50 mostra os mais recentes, em ordem, e diz quantos há", async () => {
    await abrir(criar(undefined, { eventos: { [ID]: eventosDaApi(51) } }));
    await waitFor(() => expect(sequencias()).toHaveLength(50));
    expect(sequencias()[0]).toBe("#2");
    expect(sequencias().at(-1)).toBe("#51");
    expect(bloco("Eventos")).toHaveTextContent("50 mais recentes de 51");
  });

  it("ao terminar, o evento final ainda é lido e o polling para", async () => {
    const servidor = criar(undefined, {
      eventos: { [ID]: eventosDaApi(1) },
    });
    // A leitura de eventos do ciclo sai antes de o evento final ser gravado.
    await comRelogio(servidor);
    let gravado = false;
    servidor.interceptar((_m, caminho) => {
      if (gravado || !caminho.includes("/eventos?")) return undefined;
      gravado = true;
      servidor.mudar(ID, { estado_execucao: "concluida" });
      servidor.registros.eventos[ID].push(eventoDaApi(2, "execucao_concluida"));
      return resposta(200, { eventos: [], proximo: null });
    });
    await passar(1000);
    await passar(1000);
    expect(sequencias()).toEqual(["#1", "#2"]);
    const total = servidor.chamadas.length;
    await passar(10_000);
    expect(servidor.chamadas).toHaveLength(total);
  });
});

describe("critério 2: funil igual ao campo funil", () => {
  const valores = () =>
    noBloco("Funil")
      .queryAllByRole("term")
      .map((t) => [t.textContent, t.nextElementSibling?.textContent]);

  it("mostra os cinco estados como vieram, sem encontrados nem únicos", async () => {
    await abrir(criar(consulta("rodando", { funil: FUNIL })));
    expect(valores()).toEqual([
      ["Pendente", "4"],
      ["Em execução", "1"],
      ["Concluído", "3"],
      ["Falhou", "2"],
      ["Cancelado", "0"],
    ]);
    expect(bloco("Funil")).not.toHaveTextContent(/Encontrados|Únicos/);
  });

  it("ausente mostra só feitos e total", async () => {
    await abrir(criar());
    expect(valores()).toEqual([
      ["Feitos", "2"],
      ["Total", "5"],
    ]);
    expect(noBloco("Funil").queryByRole("alert")).toBeNull();
  });

  it.each([
    ["nulo", null],
    ["vazio", {}],
    ["parcial", { pendente: 1 }],
    ["com texto", { ...FUNIL, falhou: "2" }],
  ])("inválido (%s) avisa e não vira zero", async (_nome, funil) => {
    await abrir(criar(consulta("rodando", { funil })));
    expect(noBloco("Funil").getByRole("alert")).toHaveTextContent(
      "Não foi possível ler o funil.",
    );
    expect(valores()).toEqual([
      ["Feitos", "2"],
      ["Total", "5"],
    ]);
  });

  it("inválido numa releitura mantém o último funil válido", async () => {
    const servidor = criar(consulta("rodando", { funil: FUNIL }));
    await abrir(servidor);
    servidor.mudar(ID, { funil: { pendente: -1 } });
    await atualizarAgora();
    expect(await noBloco("Funil").findByRole("alert")).toHaveTextContent(
      "Mostrando o último funil válido.",
    );
    expect(valores()[0]).toEqual(["Pendente", "4"]);
    servidor.mudar(ID, { funil: { ...FUNIL, pendente: 0 } });
    await atualizarAgora();
    await waitFor(() => expect(valores()[0]).toEqual(["Pendente", "0"]));
    expect(noBloco("Funil").queryByRole("alert")).toBeNull();
  });
});

describe("critério 3: itens paginados e filtrados", () => {
  const com = (n: number) => criar(undefined, { itens: { [ID]: itens(n) } });

  it("lê uma página, carrega mais sem repetir e anuncia a contagem", async () => {
    const servidor = com(120);
    await abrir(servidor);
    await waitFor(() => expect(linhas()).toHaveLength(50));
    expect(bloco("Itens")).toHaveTextContent(
      "50 itens carregados. Há mais itens.",
    );
    await userEvent.click(botao("Carregar mais"));
    await waitFor(() => expect(linhas()).toHaveLength(100));
    await userEvent.click(botao("Carregar mais"));
    await waitFor(() => expect(linhas()).toHaveLength(120));
    expect(new Set(linhas()).size).toBe(120);
    expect(linhas()[0]).toBe(loja(1));
    expect(linhas().at(-1)).toBe(loja(120));
    expect(screen.queryByRole("button", { name: "Carregar mais" })).toBeNull();
    // O botão sumiu: o foco fica no bloco, não no corpo da página.
    expect(document.activeElement).not.toBe(document.body);
  });

  it("item que volta na página seguinte não entra duas vezes", async () => {
    const lista = [...itens(50), ...itens(1), itemDaApi(51)];
    await abrir(criar(undefined, { itens: { [ID]: lista } }));
    await waitFor(() => expect(linhas()).toHaveLength(50));
    await userEvent.click(botao("Carregar mais"));
    await waitFor(() => expect(linhas().at(-1)).toBe(loja(51)));
    expect(linhas()).toHaveLength(51);
  });

  it("exatamente uma página não oferece carregar mais", async () => {
    await abrir(com(50));
    await waitFor(() => expect(linhas()).toHaveLength(50));
    expect(screen.queryByRole("button", { name: "Carregar mais" })).toBeNull();
  });

  it("filtra por estado no servidor e diz quando o filtro está vazio", async () => {
    const servidor = com(4);
    await abrir(servidor);
    await filtrar("falhou");
    await waitFor(() => expect(linhas()).toEqual([loja(2), loja(4)]));
    expect(servidor.pedidosDe(ID, "itens").at(-1)).toContain("estado=falhou");
    await filtrar("cancelado");
    expect(
      await noBloco("Itens").findByText("Nenhum item no estado “Cancelado”."),
    ).toBeVisible();
  });

  it("sem itens mostra o vazio", async () => {
    await abrir(com(0));
    expect(
      await noBloco("Itens").findByText("Nenhum item registrado até agora."),
    ).toBeVisible();
  });

  it.each(["primeira página", "carregar mais"])(
    "trocar o filtro com um pedido em voo (%s) não mistura resultados",
    async (caso) => {
      const servidor = com(120);
      const espera = adiavel<void>();
      const alvo = caso === "carregar mais" ? "depois=50&" : "depois=0&";
      let segurou = false;
      servidor.interceptar(async (_m, caminho) => {
        if (segurou || !caminho.includes("/itens?")) return undefined;
        if (!caminho.includes(alvo)) return undefined;
        segurou = true;
        await espera.promessa;
        return undefined;
      });
      await abrir(servidor);
      if (caso === "carregar mais") {
        await waitFor(() => expect(linhas()).toHaveLength(50));
        await userEvent.click(botao("Carregar mais"));
      }
      await filtrar("falhou");
      await waitFor(() => expect(linhas()).toHaveLength(50));
      await act(async () => espera.resolver());
      expect(linhas()).toHaveLength(50);
      expect(linhas()[0]).toBe(loja(2));
      expect(bloco("Itens")).toHaveTextContent("no estado “Falhou”");
    },
  );

  it("falha ao carregar mais mantém itens e cursor, e tentar de novo não repete", async () => {
    const servidor = com(60);
    await abrir(servidor);
    await waitFor(() => expect(linhas()).toHaveLength(50));
    let cair = true;
    servidor.interceptar((_m, caminho) => {
      if (!cair || !caminho.includes("depois=50&")) return undefined;
      cair = false;
      return resposta(500, {});
    });
    await userEvent.click(botao("Carregar mais"));
    const alerta = await noBloco("Itens").findByRole("alert");
    expect(alerta).toHaveTextContent("Mostrando os últimos itens carregados.");
    expect(linhas()).toHaveLength(50);
    await userEvent.click(
      within(alerta).getByRole("button", { name: "Tentar de novo" }),
    );
    await waitFor(() => expect(linhas()).toHaveLength(60));
    expect(new Set(linhas()).size).toBe(60);
  });

  it("duplo clique em carregar mais pede a página uma vez", async () => {
    const servidor = com(120);
    await abrir(servidor);
    await waitFor(() => expect(linhas()).toHaveLength(50));
    await userEvent.dblClick(botao("Carregar mais"));
    await waitFor(() => expect(linhas()).toHaveLength(100));
    expect(
      servidor.pedidosDe(ID, "itens").filter((c) => !c.includes("depois=0&")),
    ).toHaveLength(1);
  });

  it("o polling relê só a primeira página, e para de reler depois de carregar mais", async () => {
    const servidor = com(60);
    await comRelogio(servidor);
    for (let ciclo = 0; ciclo < 3; ciclo++) await passar(1000);
    const lidos = servidor.pedidosDe(ID, "itens");
    expect(lidos).toHaveLength(4);
    expect(lidos.every((c) => c.includes("depois=0&"))).toBe(true);
    await act(async () => {
      fireEvent.click(botao("Carregar mais"));
    });
    expect(linhas()).toHaveLength(60);
    await passar(5000);
    expect(servidor.pedidosDe(ID, "itens")).toHaveLength(5);
    expect(bloco("Itens")).toHaveTextContent("não se atualiza sozinha");
    await act(async () => {
      fireEvent.click(botao("Atualizar itens"));
    });
    expect(linhas()).toHaveLength(50);
  });
});

describe("critério 4: duplicar", () => {
  const duplicar = () => botao("Duplicar pesquisa");

  it("leva à execução nova pelo link", async () => {
    const servidor = criar(consulta("concluida"));
    await abrir(servidor);
    await userEvent.click(duplicar());
    await userEvent.click(
      await screen.findByRole("link", { name: "Abrir a execução nova" }),
    );
    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: /Execução copia-1/,
      }),
    ).toHaveFocus();
    expect(posts(servidor)).toBe(1);
  });

  it("409 mostra o detail do servidor", async () => {
    const servidor = criar(tarefa(ID, "rodando"));
    await abrir(servidor);
    await userEvent.click(duplicar());
    expect(await screen.findByRole("alert")).toHaveTextContent(
      `Não foi possível duplicar: ${MSG_LOTE_EM_ABERTO}`,
    );
    expect(screen.queryByRole("link", { name: /execução nova/ })).toBeNull();
    expect(posts(servidor)).toBe(1);
  });

  it("404 mostra o detail", async () => {
    const servidor = criar(consulta("concluida"));
    await abrir(servidor);
    servidor.interceptar((metodo) =>
      metodo === "POST"
        ? resposta(404, { detail: "Tarefa não encontrada" })
        : undefined,
    );
    await userEvent.click(duplicar());
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Não foi possível duplicar: Tarefa não encontrada",
    );
    expect(posts(servidor)).toBe(1);
  });

  it("falha de rede não repete o POST sozinha", async () => {
    const servidor = criar();
    await comRelogio(servidor);
    servidor.interceptar((metodo) => {
      if (metodo === "POST") throw new TypeError("Failed to fetch");
      return undefined;
    });
    await act(async () => {
      fireEvent.click(duplicar());
    });
    await passar(10_000);
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Confira a lista de execuções antes de pedir de novo.",
    );
    expect(posts(servidor)).toBe(1);
  });

  it("clique duplo gera um só POST", async () => {
    const servidor = criar(consulta("concluida"));
    await abrir(servidor);
    await userEvent.dblClick(duplicar());
    await screen.findByRole("status");
    expect(posts(servidor)).toBe(1);
  });

  it("por teclado o foco vai à mensagem, e um segundo Enter não pausa a origem", async () => {
    const servidor = criar();
    servidor.interceptar((metodo) =>
      metodo === "POST"
        ? resposta(201, tarefa("copia-9", "na_fila"))
        : undefined,
    );
    await abrir(servidor);
    const usuario = userEvent.setup();
    duplicar().focus();
    await usuario.keyboard("{Enter}");
    const aviso = await screen.findByRole("status");
    expect(aviso).toHaveFocus();
    await usuario.keyboard("{Enter}");
    expect(servidor.pedidos("pausar")).toBe(0);
    expect(posts(servidor)).toBe(1);
    await usuario.tab();
    expect(
      screen.getByRole("link", { name: "Abrir a execução nova" }),
    ).toHaveFocus();
  });

  it("Enter segurado cria uma cópia só", async () => {
    const servidor = criar(consulta("concluida"));
    await abrir(servidor);
    duplicar().focus();
    await userEvent.setup().keyboard("{Enter>5/}");
    await screen.findByRole("status");
    expect(posts(servidor)).toBe(1);
  });

  it("a repetição de tecla é ignorada nos controles e na confirmação", async () => {
    await abrir(criar());
    const enter = { key: "Enter" };
    const repetido = { key: "Enter", repeat: true };
    expect(fireEvent.keyDown(duplicar(), enter)).toBe(true);
    expect(fireEvent.keyDown(duplicar(), repetido)).toBe(false);
    await userEvent.click(botao("Cancelar execução"));
    const confirmar = botao("Confirmar cancelamento");
    expect(fireEvent.keyDown(confirmar, repetido)).toBe(false);
  });

  it("duas ações separadas criam duas cópias", async () => {
    const servidor = criar(consulta("concluida"));
    await abrir(servidor);
    const usuario = userEvent.setup();
    duplicar().focus();
    await usuario.keyboard("{Enter}");
    await screen.findByRole("link", { name: "Abrir a execução nova" });
    duplicar().focus();
    await usuario.keyboard("{Enter}");
    await waitFor(() => expect(posts(servidor)).toBe(2));
  });

  it.each([
    [403, "Origem não permitida"],
    [422, "Pedido inválido"],
  ])(
    "%i diz que o servidor recusou, sem mandar conferir a lista",
    async (status, detail) => {
      const servidor = criar(consulta("concluida"));
      await abrir(servidor);
      servidor.interceptar((metodo) =>
        metodo === "POST" ? resposta(status, { detail }) : undefined,
      );
      await userEvent.click(duplicar());
      const alerta = await screen.findByRole("alert");
      expect(alerta).toHaveTextContent(
        `O servidor recusou o pedido (${status}): ${detail}`,
      );
      expect(alerta).not.toHaveTextContent("Confira a lista");
      expect(alerta).toHaveFocus();
    },
  );

  it("com o pedido em voo o botão fica desabilitado", async () => {
    const servidor = criar(consulta("concluida"));
    await abrir(servidor);
    const espera = adiavel<void>();
    servidor.interceptar(async (metodo) => {
      if (metodo === "POST") await espera.promessa;
      return undefined;
    });
    await userEvent.click(duplicar());
    const ocupado = screen.getByRole("button", { name: /Duplicar pesquisa/ });
    expect(ocupado).toBeDisabled();
    await userEvent.click(ocupado);
    await act(async () => espera.resolver());
    expect(posts(servidor)).toBe(1);
  });
});

describe("critério 5: sem estimativa; o que a API não informa segue indisponível", () => {
  it("meta, orçamento, resultado parcial e funil por fonte", async () => {
    await abrir(criar(consulta("rodando", { funil: FUNIL })));
    for (const nome of ["Resultados parciais", "Meta e orçamento"])
      expect(bloco(nome)).toHaveTextContent("Ainda não disponível");
    expect(bloco("Funil")).toHaveTextContent(
      "O funil por fonte ainda não está disponível.",
    );
    expect(document.body.textContent).not.toMatch(
      /estimativa|previs[ãa]o|restante|\beta\b|falta[mn]? \d/i,
    );
  });
});

describe("critério 6: execução durável desligada", () => {
  it("eventos e itens mostram o motivo e o resto da tela segue", async () => {
    const servidor = criar(tarefa(ID, undefined), { duravel: false });
    await abrir(servidor);
    for (const nome of ["Eventos", "Itens"])
      expect(await noBloco(nome).findByRole("alert")).toHaveTextContent(
        MSG_SEM_DURAVEL,
      );
    expect(bloco("Funil")).toHaveTextContent("Feitos");
    expect(bloco("Motivo de parada")).toBeVisible();
    await atualizarAgora();
    expect(screen.queryByText("Execução não encontrada")).toBeNull();
  });
});

describe("critério 7: teclado, foco, erro, concorrência e anúncios", () => {
  it("só com o teclado: filtra e carrega mais, sem perder o foco", async () => {
    await abrir(criar(undefined, { itens: { [ID]: itens(60) } }));
    await waitFor(() => expect(linhas()).toHaveLength(50));
    const usuario = userEvent.setup();
    const mais = botao("Carregar mais");
    screen.getByLabelText("Filtrar por estado").focus();
    await usuario.tab(); // a tabela rolável
    await usuario.tab();
    expect(mais).toHaveFocus();
    await usuario.keyboard("{Enter}");
    await waitFor(() => expect(linhas()).toHaveLength(60));
    expect(document.activeElement).not.toBe(document.body);
    await usuario.tab(); // o botão sumiu: o foco está no bloco, antes da tabela
    await usuario.tab();
    expect(botao("Atualizar itens")).toHaveFocus();
  });

  it("carregamento é anunciado, e a contagem muda numa região viva", async () => {
    const servidor = criar(undefined, {
      eventos: { [ID]: eventosDaApi(1) },
      itens: { [ID]: itens(1) },
    });
    const espera = adiavel<void>();
    servidor.interceptar(async (_m, caminho) => {
      if (caminho.includes("?")) await espera.promessa;
      return undefined;
    });
    await abrir(servidor);
    expect(noBloco("Eventos").getByRole("status")).toHaveTextContent(
      "Carregando os eventos…",
    );
    expect(noBloco("Itens").getByRole("status")).toHaveTextContent(
      "Carregando os itens…",
    );
    await act(async () => espera.resolver());
    for (const [nome, texto] of [
      ["Eventos", "1 evento carregado."],
      ["Itens", "1 item carregado."],
    ])
      expect(await noBloco(nome).findByText(texto)).toHaveAttribute(
        "aria-live",
        "polite",
      );
  });

  it.each(["polling", "atualizar agora", "término"])(
    "releitura (%s) com carregar mais em voo não descarta a página que chega",
    async (gatilho) => {
      const servidor = criar(undefined, { itens: { [ID]: itens(60) } });
      await comRelogio(servidor);
      const espera = adiavel<void>();
      servidor.interceptar(async (_m, caminho) => {
        if (caminho.includes("depois=50&")) await espera.promessa;
        return undefined;
      });
      await act(async () => {
        fireEvent.click(botao("Carregar mais"));
      });
      if (gatilho === "término")
        servidor.mudar(ID, { estado_execucao: "concluida" });
      if (gatilho === "atualizar agora")
        await act(async () => {
          fireEvent.click(botao("Atualizar agora"));
        });
      else await passar(1000);
      await act(async () => espera.resolver());
      await passar(5000);
      expect(linhas()).toHaveLength(60);
      expect(
        servidor.pedidosDe(ID, "itens").at(-1),
        "nada relido depois da página 2",
      ).toContain("depois=50&");
    },
  );

  it.each(["polling", "atualizar agora", "término"])(
    "sem carregar mais em voo, a releitura (%s) do início continua",
    async (gatilho) => {
      const servidor = criar(undefined, { itens: { [ID]: itens(60) } });
      await comRelogio(servidor);
      const antes = servidor.pedidosDe(ID, "itens").length;
      if (gatilho === "término")
        servidor.mudar(ID, { estado_execucao: "concluida" });
      if (gatilho === "atualizar agora")
        await act(async () => {
          fireEvent.click(botao("Atualizar agora"));
        });
      else await passar(1000);
      await passar(0);
      const depois = servidor.pedidosDe(ID, "itens").slice(antes);
      expect(depois.length).toBeGreaterThan(0);
      expect(depois.every((c) => c.includes("depois=0&"))).toBe(true);
    },
  );

  it("se carregar mais falha, a releitura pedida no meio ainda acontece", async () => {
    const servidor = criar(undefined, { itens: { [ID]: itens(60) } });
    await abrir(servidor);
    await waitFor(() => expect(linhas()).toHaveLength(50));
    const espera = adiavel<void>();
    servidor.interceptar(async (_m, caminho) => {
      if (!caminho.includes("depois=50&")) return undefined;
      await espera.promessa;
      return resposta(500, {});
    });
    await userEvent.click(botao("Carregar mais"));
    await atualizarAgora();
    const antes = servidor.pedidosDe(ID, "itens").length;
    await act(async () => espera.resolver());
    await waitFor(() =>
      expect(servidor.pedidosDe(ID, "itens")).toHaveLength(antes + 1),
    );
  });

  it("a tabela de itens é uma região rolável com foco e o estado na segunda coluna", async () => {
    await abrir(criar(undefined, { itens: { [ID]: itens(1) } }));
    const tabela = await noBloco("Itens").findByRole("table");
    const regiao = within(bloco("Itens")).getByRole("region", {
      name: "Tabela de itens",
    });
    // Dois marcos, dois nomes: o bloco e, dentro dele, a região rolável.
    expect(screen.getAllByRole("region", { name: "Itens" })).toEqual([
      bloco("Itens"),
    ]);
    expect(regiao).toContainElement(tabela);
    expect(regiao).toHaveAttribute("tabindex", "0");
    expect(within(tabela).getAllByRole("columnheader")[1]).toHaveTextContent(
      "Estado",
    );
  });

  it("carregar mais durante a releitura do polling não se perde", async () => {
    const servidor = criar(undefined, { itens: { [ID]: itens(60) } });
    await abrir(servidor);
    await waitFor(() => expect(linhas()).toHaveLength(50));
    const espera = adiavel<void>();
    servidor.interceptar(async (_m, caminho) => {
      if (caminho.includes("/itens?depois=0&")) await espera.promessa;
      return undefined;
    });
    await atualizarAgora();
    await userEvent.click(botao("Carregar mais"));
    await act(async () => espera.resolver());
    await waitFor(() => expect(linhas()).toHaveLength(60));
  });
});

describe("issue 279: o erro de carregar mais não some com uma releitura", () => {
  const alerta = () => noBloco("Itens").queryByRole("alert");
  const pedidosDeItens = (servidor: Servidor) =>
    servidor.pedidosDe(ID, "itens");

  /** A página 2 falha uma vez, quando `espera` (se houver) for resolvida. */
  function cairNaPagina2(servidor: Servidor, espera?: Promise<void>) {
    let cair = true;
    servidor.interceptar(async (_m, caminho) => {
      if (!cair || !caminho.includes("depois=50&")) return undefined;
      cair = false;
      await espera;
      return resposta(500, {});
    });
  }

  async function falharAoCarregarMais() {
    const servidor = criar(undefined, { itens: { [ID]: itens(60) } });
    await abrir(servidor);
    await waitFor(() => expect(linhas()).toHaveLength(50));
    cairNaPagina2(servidor);
    await userEvent.click(botao("Carregar mais"));
    await noBloco("Itens").findByRole("alert");
    return servidor;
  }

  it.each(["polling", "atualizar agora", "término"])(
    "releitura (%s) na fila: a mensagem continua e carregar mais funciona",
    async (gatilho) => {
      const servidor = criar(undefined, { itens: { [ID]: itens(60) } });
      await comRelogio(servidor);
      const espera = adiavel<void>();
      cairNaPagina2(servidor, espera.promessa);
      await act(async () => {
        fireEvent.click(botao("Carregar mais"));
      });
      if (gatilho === "término")
        servidor.mudar(ID, { estado_execucao: "concluida" });
      if (gatilho === "atualizar agora")
        await act(async () => {
          fireEvent.click(botao("Atualizar agora"));
        });
      else await passar(1000);
      const antes = pedidosDeItens(servidor).length;
      await act(async () => espera.resolver());
      await passar(0);
      expect(pedidosDeItens(servidor).slice(antes)[0]).toContain("depois=0&");
      expect(alerta()).toHaveTextContent("Não foi possível carregar os itens.");
      await act(async () => {
        fireEvent.click(botao("Carregar mais"));
      });
      await passar(0);
      expect(linhas()).toHaveLength(60);
      expect(alerta()).toBeNull();
    },
  );

  it("releituras seguidas, inclusive uma que falha, não trocam a mensagem nem a nova tentativa", async () => {
    const servidor = await falharAoCarregarMais();
    await atualizarAgora();
    await waitFor(() => expect(pedidosDeItens(servidor)).toHaveLength(3));
    servidor.interceptar((_m, caminho) =>
      caminho.includes("/itens?") ? resposta(500, {}) : undefined,
    );
    await atualizarAgora();
    await waitFor(() => expect(pedidosDeItens(servidor)).toHaveLength(4));
    servidor.interceptar(undefined);
    expect(alerta()).not.toBeNull();
    await userEvent.click(botao("Tentar de novo"));
    await waitFor(() => expect(linhas()).toHaveLength(60));
    expect(pedidosDeItens(servidor).at(-1)).toContain("depois=50&");
    expect(alerta()).toBeNull();
  });

  it.each(["Tentar de novo", "Carregar mais", "Atualizar itens"])(
    "%s com sucesso limpa a mensagem",
    async (nome) => {
      await falharAoCarregarMais();
      await userEvent.click(botao(nome));
      await waitFor(() => expect(alerta()).toBeNull());
    },
  );

  it("trocar o filtro limpa a mensagem", async () => {
    await falharAoCarregarMais();
    await filtrar("falhou");
    await noBloco("Itens").findByText(
      "30 itens carregados no estado “Falhou”.",
    );
    expect(alerta()).toBeNull();
  });

  it.each(["polling", "atualizar agora", "término"])(
    "releitura (%s) com sucesso e sem próxima página remove o aviso",
    async (gatilho) => {
      const servidor = criar(undefined, { itens: { [ID]: itens(60) } });
      await comRelogio(servidor);
      cairNaPagina2(servidor);
      await act(async () => {
        fireEvent.click(botao("Carregar mais"));
      });
      expect(alerta()).not.toBeNull();
      servidor.registros.itens[ID].splice(50);
      if (gatilho === "término")
        servidor.mudar(ID, { estado_execucao: "concluida" });
      if (gatilho === "atualizar agora")
        await act(async () => {
          fireEvent.click(botao("Atualizar agora"));
        });
      else await passar(1000);
      await passar(0);
      expect(alerta()).toBeNull();
      expect(linhas()).toHaveLength(50);
      expect(
        screen.queryByRole("button", { name: "Carregar mais" }),
      ).toBeNull();
    },
  );

  it("com a lista completa, o foco que estava no botão fica no bloco", async () => {
    const servidor = await falharAoCarregarMais();
    expect(botao("Carregar mais")).toHaveFocus();
    servidor.registros.itens[ID].splice(50);
    // Sem clique em outro lugar: a releitura é a do "Atualizar agora".
    await act(async () => {
      fireEvent.click(botao("Atualizar agora"));
    });
    await waitFor(() => expect(alerta()).toBeNull());
    expect(document.activeElement).not.toBe(document.body);
  });

  it("o aviso vem depois dos botões, um só, e o foco continua no botão", async () => {
    await falharAoCarregarMais();
    expect(noBloco("Itens").getAllByRole("alert")).toHaveLength(1);
    expect(
      botao("Atualizar itens").compareDocumentPosition(alerta() as Node),
    ).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(botao("Carregar mais")).toHaveFocus();
  });

  it("o erro de uma releitura continua acima da tabela", async () => {
    const servidor = criar(undefined, { itens: { [ID]: itens(60) } });
    await abrir(servidor);
    await waitFor(() => expect(linhas()).toHaveLength(50));
    servidor.interceptar((_m, caminho) =>
      caminho.includes("/itens?") ? resposta(500, {}) : undefined,
    );
    await atualizarAgora();
    const aviso = await noBloco("Itens").findByRole("alert");
    expect(
      noBloco("Itens").getByRole("table").compareDocumentPosition(aviso),
    ).toBe(Node.DOCUMENT_POSITION_PRECEDING);
  });

  it("o erro da primeira leitura continua antes dos itens", async () => {
    const servidor = criar(undefined, { itens: { [ID]: itens(1) } });
    servidor.interceptar((_m, caminho) =>
      caminho.includes("/itens?") ? resposta(500, {}) : undefined,
    );
    await abrir(servidor);
    const aviso = await noBloco("Itens").findByRole("alert");
    expect(aviso.parentElement?.firstElementChild).toBe(aviso);
  });

  it("cada falha recria o texto do alerta uma vez, sem tirar o foco", async () => {
    const servidor = await falharAoCarregarMais();
    const aviso = alerta() as HTMLElement;
    const primeiro = aviso.firstElementChild;
    await atualizarAgora();
    await waitFor(() => expect(pedidosDeItens(servidor)).toHaveLength(3));
    // A releitura não mexe no aviso: nada a anunciar.
    expect(alerta()).toBe(aviso);
    expect(aviso.firstElementChild).toBe(primeiro);
    cairNaPagina2(servidor);
    const tentar = botao("Tentar de novo");
    await userEvent.click(tentar);
    await waitFor(() => expect(aviso.firstElementChild).not.toBe(primeiro));
    expect(alerta()).toBe(aviso);
    expect(tentar).toHaveFocus();
  });

  it.each([
    ["na janela", 700, 1],
    ["fora da janela", -20, 0],
  ])(
    "com os botões %s, o aviso é rolado o número certo de vezes",
    async (_caso, base, vezes) => {
      const rolar = vi.fn();
      Element.prototype.scrollIntoView = rolar;
      const caixa = vi
        .spyOn(Element.prototype, "getBoundingClientRect")
        .mockReturnValue({ top: base - 40, bottom: base } as DOMRect);
      try {
        await falharAoCarregarMais();
        await atualizarAgora();
        await waitFor(() => expect(linhas()).toHaveLength(50));
        expect(rolar).toHaveBeenCalledTimes(vezes);
      } finally {
        caixa.mockRestore();
        Reflect.deleteProperty(Element.prototype, "scrollIntoView");
      }
    },
  );
});

describe("issue 303: o erro de atualizar itens aparece junto do botão", () => {
  const alerta = () => noBloco("Itens").queryByRole("alert");
  const falhaNosItens = (servidor: Servidor) =>
    servidor.interceptar((_m, caminho) =>
      caminho.includes("/itens?") ? resposta(500, {}) : undefined,
    );
  const depoisDosBotoes = () =>
    botao("Atualizar itens").compareDocumentPosition(alerta() as Node) ===
    Node.DOCUMENT_POSITION_FOLLOWING;
  const antesDaTabela = () =>
    noBloco("Itens")
      .getByRole("table")
      .compareDocumentPosition(alerta() as Node) ===
    Node.DOCUMENT_POSITION_PRECEDING;

  async function abrirComItens(n = 60) {
    const servidor = criar(undefined, { itens: { [ID]: itens(n) } });
    await abrir(servidor);
    await waitFor(() => expect(linhas()).toHaveLength(Math.min(n, 50)));
    return servidor;
  }

  async function falharAoAtualizar(n?: number) {
    const servidor = await abrirComItens(n);
    falhaNosItens(servidor);
    await userEvent.click(botao("Atualizar itens"));
    await noBloco("Itens").findByRole("alert");
    return servidor;
  }

  it.each([60, 50, 1])(
    "com %i itens, o aviso vem depois dos botões e o foco fica no botão",
    async (n) => {
      await falharAoAtualizar(n);
      expect(noBloco("Itens").getAllByRole("alert")).toHaveLength(1);
      expect(depoisDosBotoes()).toBe(true);
      expect(botao("Atualizar itens")).toHaveFocus();
      expect(linhas()).toHaveLength(Math.min(n, 50));
    },
  );

  it("depois do erro de carregar mais, fica só o novo aviso, anunciado uma vez", async () => {
    const servidor = await abrirComItens();
    falhaNosItens(servidor);
    await userEvent.click(botao("Carregar mais"));
    const aviso = await noBloco("Itens").findByRole("alert");
    const primeiro = aviso.firstElementChild;
    const textos: Node[] = [];
    const observador = new MutationObserver((mudancas) => {
      for (const m of mudancas) textos.push(...m.addedNodes);
    });
    observador.observe(aviso, { childList: true });
    await userEvent.click(botao("Atualizar itens"));
    await waitFor(() => expect(aviso.firstElementChild).not.toBe(primeiro));
    observador.disconnect();
    expect(textos).toHaveLength(1);
    expect(noBloco("Itens").getAllByRole("alert")).toEqual([aviso]);
    // A nova tentativa repete o último pedido: a primeira página.
    servidor.interceptar(undefined);
    await userEvent.click(botao("Tentar de novo"));
    await waitFor(() => expect(alerta()).toBeNull());
    expect(servidor.pedidosDe(ID, "itens").at(-1)).toContain("depois=0&");
  });

  it("releitura que falha não troca nem muda o aviso de lugar", async () => {
    const servidor = await falharAoAtualizar();
    const aviso = alerta() as HTMLElement;
    const texto = aviso.firstElementChild;
    const antes = servidor.pedidosDe(ID, "itens").length;
    await atualizarAgora();
    await waitFor(() =>
      expect(servidor.pedidosDe(ID, "itens")).toHaveLength(antes + 1),
    );
    expect(alerta()).toBe(aviso);
    expect(aviso.firstElementChild).toBe(texto);
    expect(depoisDosBotoes()).toBe(true);
  });

  it("releitura que dá certo remove o aviso", async () => {
    const servidor = await falharAoAtualizar();
    servidor.interceptar(undefined);
    await atualizarAgora();
    await waitFor(() => expect(alerta()).toBeNull());
  });

  it("erro de releitura continua acima da tabela até o pedido do botão", async () => {
    const servidor = await abrirComItens();
    falhaNosItens(servidor);
    await atualizarAgora();
    await noBloco("Itens").findByRole("alert");
    expect(antesDaTabela()).toBe(true);
    await userEvent.click(botao("Atualizar itens"));
    await waitFor(() => expect(depoisDosBotoes()).toBe(true));
    expect(noBloco("Itens").getAllByRole("alert")).toHaveLength(1);
  });

  it("botão clicado com a releitura em voo: a falha aparece junto dele", async () => {
    const servidor = await abrirComItens();
    const espera = adiavel<void>();
    servidor.interceptar(async (_m, caminho) => {
      if (!caminho.includes("/itens?")) return undefined;
      await espera.promessa;
      return resposta(500, {});
    });
    await atualizarAgora();
    const antes = servidor.pedidosDe(ID, "itens").length;
    await userEvent.click(botao("Atualizar itens"));
    await act(async () => espera.resolver());
    await noBloco("Itens").findByRole("alert");
    expect(depoisDosBotoes()).toBe(true);
    expect(servidor.pedidosDe(ID, "itens")).toHaveLength(antes);
  });

  it.each(["Carregar mais", "Tentar de novo"])(
    "lista completada por releitura com o foco em %s: o foco volta sem rolar, uma vez",
    async (nome) => {
      const servidor = await abrirComItens();
      falhaNosItens(servidor);
      await userEvent.click(botao("Carregar mais"));
      await noBloco("Itens").findByRole("alert");
      botao(nome).focus();
      servidor.interceptar(undefined);
      servidor.registros.itens[ID].splice(50);
      const focar = vi.spyOn(HTMLElement.prototype, "focus");
      // Sem tirar o foco do botão, como no polling.
      await act(async () => {
        fireEvent.click(botao("Atualizar agora"));
      });
      await waitFor(() => expect(alerta()).toBeNull());
      expect(focar.mock.calls).toEqual([[{ preventScroll: true }]]);
      const lista = focar.mock.contexts[0] as HTMLElement;
      expect(document.activeElement).toBe(lista);
      // Uma vez por ação: quem sai da lista não é levado de volta.
      lista.blur();
      await atualizarAgora();
      await waitFor(() => expect(linhas()).toHaveLength(50));
      expect(focar.mock.contexts.filter((c) => c === lista)).toHaveLength(1);
      focar.mockRestore();
    },
  );

  it.each([
    ["na janela", 700, 1],
    ["fora da janela", -20, 0],
  ])(
    "com os botões %s, cada falha de atualizar rola o aviso o número certo de vezes",
    async (_caso, base, vezes) => {
      const rolar = vi.fn();
      Element.prototype.scrollIntoView = rolar;
      const caixa = vi
        .spyOn(Element.prototype, "getBoundingClientRect")
        .mockReturnValue({ top: base - 40, bottom: base } as DOMRect);
      try {
        await falharAoAtualizar();
        await atualizarAgora();
        await waitFor(() => expect(linhas()).toHaveLength(50));
        expect(rolar).toHaveBeenCalledTimes(vezes);
        const primeiro = alerta()?.firstElementChild;
        await userEvent.click(botao("Atualizar itens"));
        await waitFor(() =>
          expect(alerta()?.firstElementChild).not.toBe(primeiro),
        );
        expect(rolar).toHaveBeenCalledTimes(2 * vezes);
      } finally {
        caixa.mockRestore();
        Reflect.deleteProperty(Element.prototype, "scrollIntoView");
      }
    },
  );
});
