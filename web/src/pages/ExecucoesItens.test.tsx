// Lista de itens do detalhe, sobre as rotas reais (#251), com `fetch` falso e dados
// sintéticos.
import { act, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  abrir,
  atualizar,
  botao,
  passar,
  responder,
  segurarLeitura,
  servir,
  usarRelogio,
} from "../test/monitorHttp";
import { screen, userEvent, within } from "../test/render";
import { itemDaApi, itensDaApi, resposta } from "../test/servidorDeTarefas";

/** O recurso de cada linha. Consulta direta: por papel, tabelas de 100 linhas são lentas no jsdom. */
const linhas = () =>
  [...document.querySelectorAll("tbody td:nth-child(2)")].map(
    (c) => c.textContent,
  );
const urls = (de: number, ate: number) =>
  itensDaApi(ate)
    .slice(de - 1)
    .map((i) => i.recurso);
const filtrar = (nome: string) =>
  userEvent.selectOptions(screen.getByLabelText("Estado do item"), nome);

afterEach(() => vi.useRealTimers());

describe("itens", () => {
  it("mostra os campos da API, sem id nem resultado parcial", async () => {
    abrir(servir("rodando", {}, { itens: [itemDaApi(1, "falhou")] }));
    const tabela = await screen.findByRole("table", {
      name: "Itens da execução",
    });
    expect(
      within(tabela)
        .getAllByRole("columnheader")
        .map((c) => c.textContent),
    ).toEqual([
      "Ação",
      "Recurso",
      "Escopo",
      "Estado",
      "Tentativas",
      "Criado",
      "Atualizado",
    ]);
    expect(
      within(tabela)
        .getAllByRole("cell")
        .map((c) => c.textContent),
    ).toEqual([
      "coletar",
      "https://loja-001.example.com/",
      "1:L-1",
      "Falhou",
      "1 de 2",
      "10/01/2026, 10:00:00 UTC",
      "10/01/2026, 10:05:00 UTC",
    ]);
  });

  it("carrega mais por página, em ordem, e leva o foco à lista na última", async () => {
    const servidor = servir("rodando", {}, { itens: itensDaApi(201) });
    abrir(servidor);
    const mais = await screen.findByRole("button", { name: "Carregar mais" });
    expect(
      await screen.findByText("Mostrando 100 itens. Há mais para carregar."),
    ).toHaveAttribute("aria-live", "polite");
    await userEvent.click(mais);
    await waitFor(() => expect(linhas()).toHaveLength(200));
    expect(mais).toHaveFocus();
    await userEvent.click(mais);
    await waitFor(() => expect(linhas()).toEqual(urls(1, 201)));
    expect(await screen.findByText("Mostrando 201 itens.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Carregar mais" })).toBeNull();
    expect(document.activeElement).toContainElement(screen.getByRole("table"));
    expect(servidor.lidos("itens")).toEqual([
      "depois=0&limite=100",
      "depois=1000&limite=100",
      "depois=2000&limite=100",
    ]);
  });

  it("clique duplo em Carregar mais lê uma página só", async () => {
    const servidor = servir("rodando", {}, { itens: itensDaApi(301) });
    abrir(servidor);
    const mais = await screen.findByRole("button", { name: "Carregar mais" });
    const soltar = segurarLeitura(servidor, "depois=1000");
    await userEvent.dblClick(mais);
    expect(mais).toHaveAttribute("aria-disabled", "true");
    await soltar();
    await waitFor(() => expect(linhas()).toHaveLength(200));
    expect(servidor.lidos("itens")).toHaveLength(2);
  });

  it("falha em Carregar mais mantém a lista e deixa tentar de novo", async () => {
    const servidor = servir("rodando", {}, { itens: itensDaApi(101) });
    abrir(servidor);
    const mais = await screen.findByRole("button", { name: "Carregar mais" });
    responder(servidor, "depois=1000", () =>
      resposta(200, { itens: itensDaApi(1), proximo: 1000 }),
    );
    await userEvent.click(mais);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Não foi possível carregar mais itens. O servidor respondeu em um formato inesperado.",
    );
    expect(linhas()).toHaveLength(100);
    servidor.interceptar(undefined);
    await userEvent.click(mais);
    await waitFor(() => expect(linhas()).toHaveLength(101));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("filtra por estado na API e distingue o vazio do filtro", async () => {
    const servidor = servir(
      "rodando",
      {},
      { itens: [itemDaApi(1), itemDaApi(2, "falhou")] },
    );
    abrir(servidor);
    await screen.findByRole("table");
    await filtrar("Falhou");
    await waitFor(() => expect(linhas()).toEqual(urls(2, 2)));
    await filtrar("Cancelado");
    expect(
      await screen.findByText("Nenhum item neste estado."),
    ).toHaveAttribute("aria-live", "polite");
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByLabelText("Estado do item")).toHaveFocus();
    expect(servidor.lidos("itens").slice(1)).toEqual([
      "depois=0&limite=100&estado=falhou",
      "depois=0&limite=100&estado=cancelado",
    ]);
  });

  it("trocar o filtro com leituras em voo não mistura resultados", async () => {
    const itens = [...itensDaApi(101), itemDaApi(102, "falhou")];
    const servidor = servir("rodando", {}, { itens });
    abrir(servidor);
    await userEvent.click(
      await screen.findByRole("button", { name: "Carregar mais" }),
    );
    await waitFor(() => expect(linhas()).toHaveLength(102));
    await atualizar();
    await waitFor(() => expect(linhas()).toHaveLength(100));
    const soltar = segurarLeitura(servidor, "depois=1000");
    await userEvent.click(botao("Carregar mais"));
    await filtrar("Falhou");
    await waitFor(() => expect(linhas()).toEqual(urls(102, 102)));
    // A página do filtro anterior chega depois: é descartada.
    await soltar();
    expect(linhas()).toEqual(urls(102, 102));
    expect(screen.getByText("Mostrando 1 item.")).toBeVisible();
  });

  it("a resposta do primeiro filtro que chega por último não vence o segundo", async () => {
    const servidor = servir(
      "rodando",
      {},
      {
        itens: [itemDaApi(1), itemDaApi(2, "falhou"), itemDaApi(3, "pendente")],
      },
    );
    abrir(servidor);
    await screen.findByRole("table");
    const soltar = segurarLeitura(servidor, "estado=falhou");
    await filtrar("Falhou");
    expect(screen.getByText("Carregando os itens…")).toBeVisible();
    await filtrar("Pendente");
    await waitFor(() => expect(linhas()).toEqual(urls(3, 3)));
    await soltar();
    expect(linhas()).toEqual(urls(3, 3));
  });

  it("o polling relê a única página carregada, e nenhuma depois de Carregar mais", async () => {
    const itens = itensDaApi(101, "pendente");
    const servidor = servir("rodando", {}, { itens });
    usarRelogio();
    abrir(servidor, 1000);
    await passar(0);
    await passar(0);
    itens[0].estado = "concluido";
    await passar(1000);
    expect(servidor.lidos("itens")).toHaveLength(2);
    expect(
      within(screen.getAllByRole("row")[1]).getByText("Concluído"),
    ).toBeVisible();
    act(() => botao("Carregar mais").click());
    await passar(0);
    expect(linhas()).toHaveLength(101);
    expect(servidor.lidos("itens")).toHaveLength(3);
    await passar(5000);
    expect(servidor.lidos("itens")).toHaveLength(3);
    expect(screen.getByText(/não se atualiza sozinha/)).toBeVisible();
    act(() => botao("Atualizar agora").click());
    await passar(0);
    expect(servidor.lidos("itens").slice(3)).toEqual(["depois=0&limite=100"]);
    expect(linhas()).toHaveLength(100);
    // De volta a uma página, o polling recomeça.
    await passar(1000);
    expect(servidor.lidos("itens")).toHaveLength(5);
  });

  it("Carregar mais durante uma releitura do polling não perde nem repete item", async () => {
    const servidor = servir("rodando", {}, { itens: itensDaApi(150) });
    abrir(servidor);
    const mais = await screen.findByRole("button", { name: "Carregar mais" });
    const soltar = segurarLeitura(servidor, "depois=0");
    await atualizar();
    await userEvent.click(mais);
    await soltar();
    await waitFor(() => expect(linhas()).toEqual(urls(1, 150)));
  });

  it("resposta inválida na releitura preserva a lista e avisa", async () => {
    const servidor = servir("rodando", {}, { itens: itensDaApi(2) });
    abrir(servidor);
    await screen.findByRole("table");
    responder(servidor, "/itens", () =>
      resposta(200, { itens: [{}], proximo: null }),
    );
    await atualizar();
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("Não foi possível carregar os itens.");
    expect(linhas()).toHaveLength(2);
    servidor.interceptar(undefined);
    await userEvent.click(
      within(alerta).getByRole("button", { name: "Tentar de novo" }),
    );
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  });

  it("com várias páginas, a releitura que falha preserva a lista, e Tentar de novo relê", async () => {
    const servidor = servir("rodando", {}, { itens: itensDaApi(101) });
    abrir(servidor);
    await userEvent.click(
      await screen.findByRole("button", { name: "Carregar mais" }),
    );
    await waitFor(() => expect(linhas()).toHaveLength(101));
    responder(servidor, "/itens", () => resposta(503, {}));
    await atualizar();
    const alerta = await screen.findByRole("alert");
    expect(linhas()).toHaveLength(101);
    // Pausar relê a tela, mas não esta lista: o erro dela continua à vista.
    await userEvent.click(botao("Pausar"));
    await screen.findByText("Pausando", { selector: ".tag" });
    expect(alerta).toBeVisible();
    servidor.interceptar(undefined);
    const antes = servidor.lidos("itens").length;
    await userEvent.click(
      within(alerta).getByRole("button", { name: "Tentar de novo" }),
    );
    await waitFor(() => expect(linhas()).toHaveLength(100));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(servidor.lidos("itens").slice(antes)).toEqual([
      "depois=0&limite=100",
    ]);
  });

  it("sem nenhum item, diz que não há item registrado", async () => {
    abrir(servir());
    expect(
      await screen.findByText("Nenhum item registrado até agora."),
    ).toBeVisible();
  });

  it("só o teclado filtra e carrega mais", async () => {
    const servidor = servir("rodando", {}, { itens: itensDaApi(101) });
    abrir(servidor);
    const mais = await screen.findByRole("button", { name: "Carregar mais" });
    const usuario = userEvent.setup();
    const filtro = screen.getByLabelText("Estado do item");
    for (let i = 0; i < 20 && document.activeElement !== filtro; i++)
      await usuario.tab();
    expect(filtro).toHaveFocus();
    await usuario.tab();
    expect(mais).toHaveFocus();
    await usuario.keyboard("{Enter}");
    await waitFor(() => expect(linhas()).toHaveLength(101));
  });
});
