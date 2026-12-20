import { waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { DADOS_PADRAO } from "../execucoes/fixtures";
import { ErroFonte } from "../execucoes/fonte";
import { adiavel, fonteEspionada, renderMonitor } from "../test/execucoes";
import { screen, userEvent, within } from "../test/render";

const IDS = DADOS_PADRAO.execucoes.map((e) => e.investigation_run_id);

describe("lista de execuções", () => {
  it("mostra uma linha por execução, com estado e motivo de parada", async () => {
    renderMonitor(fonteEspionada());
    const tabela = await screen.findByRole("table", { name: "Execuções" });
    const linhas = within(tabela).getAllByRole("row").slice(1);
    expect(linhas).toHaveLength(IDS.length);
    const falhou = within(tabela).getByRole("row", { name: /ex-falhou/ });
    expect(within(falhou).getByText("Falhou")).toBeInTheDocument();
    expect(
      within(falhou).getByText("Orçamento esgotado antes da meta."),
    ).toBeInTheDocument();
    const rodando = within(tabela).getByRole("row", { name: /ex-rodando/ });
    expect(within(rodando).getByText("Rodando")).toBeInTheDocument();
  });

  it("avisa que está carregando enquanto a fonte não responde", async () => {
    const fonte = fonteEspionada();
    const espera = adiavel<never[]>();
    fonte.listar.mockReturnValueOnce(espera.promessa);
    renderMonitor(fonte);
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Carregando execuções…",
    );
    espera.resolver([]);
    expect(await screen.findByText("Nenhuma execução ainda")).toBeVisible();
  });

  it("estado vazio explica o que acontece e não mostra tabela", async () => {
    const fonte = fonteEspionada();
    fonte.listar.mockResolvedValue([]);
    renderMonitor(fonte);
    expect(await screen.findByText("Nenhuma execução ainda")).toBeVisible();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("erro total aparece com saída e se recupera ao tentar de novo", async () => {
    const fonte = fonteEspionada();
    fonte.listar.mockRejectedValueOnce(
      new ErroFonte("indisponivel", "Fonte fora do ar."),
    );
    renderMonitor(fonte);
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("Não foi possível carregar as execuções.");
    expect(alerta).toHaveTextContent("Fonte fora do ar.");
    await userEvent.click(
      within(alerta).getByRole("button", { name: "Tentar de novo" }),
    );
    expect(
      await screen.findByRole("table", { name: "Execuções" }),
    ).toBeVisible();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("erro parcial mantém a última lista, avisa e se recupera", async () => {
    const fonte = fonteEspionada();
    renderMonitor(fonte);
    await screen.findByRole("table", { name: "Execuções" });
    fonte.listar.mockRejectedValueOnce(
      new ErroFonte("indisponivel", "Sem resposta."),
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Atualizar agora" }),
    );
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("Não foi possível atualizar a lista.");
    expect(alerta).toHaveTextContent("Mostrando a última lista carregada.");
    expect(screen.getByRole("table", { name: "Execuções" })).toBeVisible();
    await userEvent.click(
      within(alerta).getByRole("button", { name: "Tentar de novo" }),
    );
    await waitFor(() =>
      expect(screen.queryByRole("alert")).not.toBeInTheDocument(),
    );
    expect(screen.getByRole("table", { name: "Execuções" })).toBeVisible();
  });
});

describe("atualização por polling", () => {
  it("relê no intervalo configurado e mostra a execução nova", async () => {
    const fonte = fonteEspionada();
    renderMonitor(fonte, { intervaloPadraoMs: 20 });
    await screen.findByRole("table", { name: "Execuções" });
    await fonte.duplicar("ex-concluida");
    expect(await screen.findByText("ex-concluida-copia-1")).toBeVisible();
    expect(fonte.listar.mock.calls.length).toBeGreaterThan(1);
  });

  it("o usuário escolhe o intervalo e 'Desligada' para o polling", async () => {
    const fonte = fonteEspionada();
    renderMonitor(fonte, { intervaloPadraoMs: 20 });
    const seletor = await screen.findByRole("combobox", {
      name: "Atualizar a cada",
    });
    expect(seletor).toHaveValue("20");
    await userEvent.selectOptions(seletor, "Desligada");
    await new Promise((r) => setTimeout(r, 60));
    const chamadas = fonte.listar.mock.calls.length;
    await new Promise((r) => setTimeout(r, 120));
    expect(fonte.listar.mock.calls.length).toBe(chamadas);
  });

  it("não sobrepõe pedidos: o próximo só sai quando o anterior volta", async () => {
    const fonte = fonteEspionada();
    const espera = adiavel<never[]>();
    fonte.listar.mockReturnValue(espera.promessa);
    renderMonitor(fonte, { intervaloPadraoMs: 10 });
    await new Promise((r) => setTimeout(r, 80));
    expect(fonte.listar).toHaveBeenCalledTimes(1);
    espera.resolver([]);
    await screen.findByText("Nenhuma execução ainda");
  });
});

describe("teclado na lista", () => {
  it("Tab chega ao link de cada execução e Enter abre o detalhe com foco no título", async () => {
    renderMonitor(fonteEspionada());
    await screen.findByRole("table", { name: "Execuções" });
    const usuario = userEvent.setup();
    const alvo = screen.getByRole("link", { name: "ex-pausada" });
    for (let i = 0; i < 12 && document.activeElement !== alvo; i++)
      await usuario.tab();
    expect(alvo).toHaveFocus();
    await usuario.keyboard("{Enter}");
    const titulo = await screen.findByRole("heading", {
      level: 1,
      name: /Execução ex-pausada/,
    });
    await waitFor(() => expect(titulo).toHaveFocus());
  });
});
