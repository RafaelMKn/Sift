import { fireEvent } from "@testing-library/react";
import { useLocation } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api, EVENTO_CONFIG_IA_ATUALIZADA, type StatusServidor } from "../api";
import { CHAVE_TEMA } from "../tema";
import { renderComRota, screen, userEvent, within } from "../test/render";
import { Shell } from "./Shell";

vi.mock("../api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api")>();
  return { ...real, api: { ...real.api, status: vi.fn() } };
});

const status = vi.mocked(api.status);
const statusConfigurado: StatusServidor = {
  saida: "saida-teste",
  tem_dados: false,
  planilha_padrao: "leads.csv",
  ia: {
    provedor_ativo: "openai",
    modelo: "modelo-teste",
    modelo_verificacao: "modelo-teste",
    modelo_analise: "modelo-teste",
    configurado: true,
    motivo_indisponivel: null,
    modos_disponiveis: ["openai"],
    cli_local_disponivel: false,
  },
};

beforeEach(() => {
  status.mockReset();
  status.mockResolvedValue(statusConfigurado);
});

// Costura pública: rotas e acessibilidade do Shell, não dimensões/layout.
it.each([
  ["/", "Fila"],
  ["/lojas/1", "Fila"],
  ["/consulta", "Consulta"],
  ["/prospectar", "Prospectar"],
  ["/empresas", "Empresas"],
  ["/empresas/1", "Empresas"],
  ["/listas", "Listas"],
  ["/listas/1", "Listas"],
  ["/fit", "Fit com portfólio"],
  ["/estrategia", "Estratégia"],
  ["/config", "Provedor de IA"],
])(
  "expõe os destinos da sidebar e indica a página atual em %s",
  async (rota, ativo) => {
    renderComRota(<Shell>Conteúdo</Shell>, { rota });
    await screen.findByText("OpenAI API");
    const nav = within(screen.getByRole("navigation", { name: "Principal" }));

    expect(nav.getAllByRole("link")).toHaveLength(8);
    for (const [nome, href] of [
      ["Fila", "/"],
      ["Consulta", "/consulta"],
      ["Prospectar", "/prospectar"],
      ["Empresas", "/empresas"],
      ["Listas", "/listas"],
      ["Fit com portfólio", "/fit"],
      ["Estratégia", "/estrategia"],
      ["Provedor de IA", "/config"],
    ]) {
      const link = nav.getByRole("link", { name: nome });
      expect(link).toHaveAttribute("href", href);
      expect(link).toHaveTextContent(nome);
      if (nome === ativo) expect(link).toHaveAttribute("aria-current", "page");
      else expect(link).not.toHaveAttribute("aria-current");
    }
  },
);

it("não oferece campo de URL no cabeçalho", async () => {
  renderComRota(<Shell>Conteúdo</Shell>);
  const header = within(screen.getByRole("banner"));
  expect(header.queryByRole("textbox")).not.toBeInTheDocument();
  expect(header.queryByRole("search")).not.toBeInTheDocument();
});

function RotaAtual() {
  return <p>{useLocation().pathname}</p>;
}

it.each(["botão", "Ctrl+K", "Cmd+K"])(
  "abre a Consulta pela busca: %s",
  async (acao) => {
    const usuario = userEvent.setup();
    renderComRota(
      <Shell>
        <RotaAtual />
      </Shell>,
      { rota: "/fit" },
    );
    await screen.findByText("OpenAI API");

    if (acao === "botão") {
      const header = within(screen.getByRole("banner"));
      await usuario.click(header.getByRole("button", { name: "Buscar leads" }));
    } else {
      await usuario.keyboard(
        acao === "Ctrl+K" ? "{Control>}k{/Control}" : "{Meta>}k{/Meta}",
      );
    }

    expect(
      within(screen.getByRole("main")).getByText("/consulta"),
    ).toBeVisible();
  },
);

it("no celular, o menu abre a sidebar com foco dentro, Tab circula nela e Esc devolve o foco ao botão", async () => {
  const usuario = userEvent.setup();
  renderComRota(<Shell>Conteúdo</Shell>, { rota: "/fit" });
  await screen.findByText("OpenAI API");
  const menu = within(screen.getByRole("banner")).getByRole("button", {
    name: "Abrir navegação",
  });
  const sidebar = screen.getByRole("complementary");
  expect(menu).toHaveAttribute("aria-expanded", "false");
  expect(menu).toHaveAttribute("aria-controls", sidebar.id);

  await usuario.click(menu);
  expect(menu).toHaveAttribute("aria-expanded", "true");
  expect(sidebar).toContainElement(document.activeElement as HTMLElement);
  expect(sidebar).toHaveAttribute("data-aberta", "true");

  await usuario.tab({ shift: true });
  await usuario.tab({ shift: true });
  expect(sidebar).toContainElement(document.activeElement as HTMLElement);

  await usuario.keyboard("{Escape}");
  expect(menu).toHaveAttribute("aria-expanded", "false");
  expect(sidebar).not.toHaveAttribute("data-aberta");
  expect(menu).toHaveFocus();
});

it("fecha o menu ao escolher um destino e pelo botão de fechar", async () => {
  const usuario = userEvent.setup();
  renderComRota(
    <Shell>
      <RotaAtual />
    </Shell>,
    { rota: "/fit" },
  );
  await screen.findByText("OpenAI API");
  const menu = screen.getByRole("button", { name: "Abrir navegação" });

  await usuario.click(menu);
  await usuario.click(
    within(screen.getByRole("navigation", { name: "Principal" })).getByRole(
      "link",
      { name: "Consulta" },
    ),
  );
  expect(within(screen.getByRole("main")).getByText("/consulta")).toBeVisible();
  expect(menu).toHaveAttribute("aria-expanded", "false");

  await usuario.click(menu);
  await usuario.click(screen.getByRole("button", { name: "Fechar navegação" }));
  expect(menu).toHaveAttribute("aria-expanded", "false");
});

it("navegar com a gaveta fechada não move o foco para o botão do menu", async () => {
  const usuario = userEvent.setup();
  renderComRota(
    <Shell>
      <RotaAtual />
    </Shell>,
    { rota: "/fit" },
  );
  await screen.findByText("OpenAI API");
  const menu = screen.getByRole("button", { name: "Abrir navegação" });

  await usuario.click(
    within(screen.getByRole("navigation", { name: "Principal" })).getByRole(
      "link",
      { name: "Consulta" },
    ),
  );
  expect(within(screen.getByRole("main")).getByText("/consulta")).toBeVisible();
  expect(menu).not.toHaveFocus();
});

it("os botões de abrir e fechar a navegação são controles exclusivos da gaveta (escondidos no desktop)", async () => {
  renderComRota(<Shell>Conteúdo</Shell>);
  await screen.findByText("OpenAI API");
  expect(screen.getByRole("button", { name: "Abrir navegação" })).toHaveClass(
    "top-mobile",
  );
  expect(screen.getByRole("button", { name: "Fechar navegação" })).toHaveClass(
    "nav-close",
  );
});

afterEach(() => {
  delete document.documentElement.dataset.theme;
  localStorage.removeItem(CHAVE_TEMA);
});

it("alterna o tema no cabeçalho e reflete o estado no botão e no html", async () => {
  document.documentElement.dataset.theme = "claro";
  const usuario = userEvent.setup();
  renderComRota(<Shell>Conteúdo</Shell>);
  const tema = within(screen.getByRole("banner")).getByRole("button", {
    name: "Tema preto",
  });
  expect(tema).toHaveAttribute("aria-pressed", "false");
  expect(tema).toHaveAttribute("title", "Usar tema preto");

  await usuario.click(tema);
  expect(tema).toHaveAttribute("aria-pressed", "true");
  expect(tema).toHaveAttribute("title", "Usar tema claro");
  expect(document.documentElement).toHaveAttribute("data-theme", "preto");

  await usuario.click(tema);
  expect(tema).toHaveAttribute("aria-pressed", "false");
  expect(tema).toHaveAttribute("title", "Usar tema preto");
  expect(document.documentElement).toHaveAttribute("data-theme", "claro");
});

it("mostra provedor e modelo na região viva da sidebar", async () => {
  renderComRota(<Shell>Conteúdo</Shell>, { rota: "/fit" });
  const sidebar = within(screen.getByRole("complementary"));
  const provedor = await sidebar.findByText("OpenAI API");
  const regiaoViva = provedor.closest('[aria-live="polite"]');
  expect(regiaoViva).toBeVisible();
  expect(regiaoViva).toHaveTextContent("modelo-teste");
});

it("atualiza o status após mudança de configuração e oferece o link quando indisponível", async () => {
  renderComRota(<Shell>Conteúdo</Shell>, { rota: "/config" });
  const sidebar = within(screen.getByRole("complementary"));
  const provedor = await sidebar.findByText("OpenAI API");
  const regiaoViva = provedor.closest('[aria-live="polite"]');
  const motivo = "Chave de API não configurada";

  status.mockResolvedValue({
    ...statusConfigurado,
    ia: {
      ...statusConfigurado.ia,
      configurado: false,
      motivo_indisponivel: motivo,
    },
  });
  fireEvent(window, new Event(EVENTO_CONFIG_IA_ATUALIZADA));

  const link = await sidebar.findByRole("link", {
    name: "Configurar provedor",
  });
  expect(link).toHaveAttribute("href", "/config");
  expect(regiaoViva).toBeVisible();
  expect(regiaoViva).toContainElement(link);
  expect(regiaoViva).toHaveTextContent(motivo);
  expect(regiaoViva).not.toHaveTextContent("modelo-teste");
});
