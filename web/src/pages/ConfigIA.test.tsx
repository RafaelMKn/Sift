import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type {
  ConfigIA as DadosConfigIA,
  InfoProvedorIA,
  ProvedorIA,
} from "../api";
import { renderComRota, screen, userEvent, within } from "../test/render";
import ConfigIA from "./ConfigIA";

vi.mock("../api", async () => {
  const real = await vi.importActual<typeof import("../api")>("../api");
  return {
    ...real,
    api: { ...real.api, configIa: vi.fn(), salvarConfigIa: vi.fn() },
  };
});

import { api, EVENTO_CONFIG_IA_ATUALIZADA } from "../api";

const AVISO =
  "Uso local e pessoal da própria conta, via binário oficial do Claude Code. Nunca em SaaS.";

function provedor(p: Partial<InfoProvedorIA>): InfoProvedorIA {
  return {
    nome: "Provedor",
    tipo: "api_key",
    env_var: null,
    chave_configurada: null,
    disponivel: false,
    motivo_indisponivel: null,
    modelo_verificacao: "m-v",
    modelo_analise: "m-a",
    modelo_padrao: "m-p",
    aviso_compliance: null,
    ...p,
  };
}

function config(over: Partial<DadosConfigIA> = {}): DadosConfigIA {
  const provedores: Record<ProvedorIA, InfoProvedorIA> = {
    anthropic: provedor({
      nome: "Anthropic API",
      env_var: "ANTHROPIC_API_KEY",
      chave_configurada: true,
      disponivel: true,
      modelo_verificacao: "claude-v",
      modelo_analise: "claude-a",
      modelo_padrao: "claude-p",
    }),
    openai: provedor({
      nome: "OpenAI",
      env_var: "OPENAI_API_KEY",
      chave_configurada: false,
      motivo_indisponivel: "Defina OPENAI_API_KEY.",
    }),
    openrouter: provedor({
      nome: "OpenRouter",
      env_var: "OPENROUTER_API_KEY",
      chave_configurada: false,
      motivo_indisponivel: "Defina OPENROUTER_API_KEY.",
    }),
    claude_cli: provedor({
      nome: "Claude CLI local",
      tipo: "cli_local",
      motivo_indisponivel: "Bloqueado.",
      aviso_compliance: AVISO,
    }),
  };
  return {
    provedor_ativo: "anthropic",
    modelo: "claude-a",
    modelo_verificacao: "claude-v",
    modelo_analise: "claude-a",
    configurado: true,
    motivo_indisponivel: null,
    modos_disponiveis: ["anthropic"],
    cli_local_disponivel: false,
    cli_local_permitido: false,
    cli_local_binario: false,
    provedores,
    ...over,
  };
}

beforeEach(() => {
  vi.resetAllMocks();
});

describe("<ConfigIA> em /config", () => {
  it("lista os 4 provedores num radio group nomeado, com badge de prontidão", async () => {
    vi.mocked(api.configIa).mockResolvedValue(config());
    renderComRota(<ConfigIA />, { rota: "/config" });

    const grupo = await screen.findByRole("radiogroup", { name: /provedor/i });
    const radios = within(grupo).getAllByRole("radio");
    expect(radios.map((r) => (r as HTMLInputElement).value)).toEqual([
      "anthropic",
      "openai",
      "openrouter",
      "claude_cli",
    ]);
    expect(
      within(grupo).getByRole("radio", { name: "Anthropic API" }),
    ).toBeChecked();

    const badge = (nome: string) => {
      // biome-ignore lint/style/noNonNullAssertion: asserção de teste: valor nulo falha o teste
      const opcao = within(grupo)
        .getByRole("radio", { name: nome })
        .closest("label")!;
      return within(opcao).getByText(/^(Pronto|Indisponível|Bloqueado)$/);
    };
    expect(badge("Anthropic API")).toHaveTextContent("Pronto");
    expect(badge("Anthropic API")).toHaveClass("tag", "ok");
    expect(badge("OpenAI")).toHaveTextContent("Indisponível");
    expect(badge("OpenAI")).toHaveClass("tag", "warn");
    expect(badge("Claude CLI local")).toHaveTextContent("Bloqueado");
    expect(badge("Claude CLI local")).toHaveClass("tag", "err");
  });

  it("não mostra o aviso de compliance com a Anthropic selecionada", async () => {
    vi.mocked(api.configIa).mockResolvedValue(config());
    renderComRota(<ConfigIA />, { rota: "/config" });
    await screen.findByRole("radiogroup", { name: /provedor/i });
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("ao selecionar Claude CLI bloqueado mostra o aviso (note), o bloqueio (alert) e impede salvar", async () => {
    vi.mocked(api.configIa).mockResolvedValue(config());
    renderComRota(<ConfigIA />, { rota: "/config" });
    await userEvent.click(
      await screen.findByRole("radio", { name: "Claude CLI local" }),
    );

    expect(screen.getByRole("note")).toHaveTextContent(AVISO);
    expect(screen.getByRole("alert")).toHaveTextContent(
      /SIFT_ALLOW_LOCAL_CLI=1/,
    );
    expect(
      screen.getByRole("button", { name: /salvar configuração/i }),
    ).toBeDisabled();
  });

  it("com Claude CLI liberado mostra só o aviso e salva com o mesmo payload de antes", async () => {
    const liberada = config({
      cli_local_permitido: true,
      cli_local_binario: true,
      cli_local_disponivel: true,
    });
    liberada.provedores.claude_cli.disponivel = true;
    vi.mocked(api.configIa).mockResolvedValue(liberada);
    vi.mocked(api.salvarConfigIa).mockResolvedValue({
      ...liberada,
      provedor_ativo: "claude_cli",
    });
    const evento = vi.fn();
    window.addEventListener(EVENTO_CONFIG_IA_ATUALIZADA, evento);

    renderComRota(<ConfigIA />, { rota: "/config" });
    await userEvent.click(
      await screen.findByRole("radio", { name: "Claude CLI local" }),
    );
    expect(screen.getByRole("note")).toHaveTextContent(AVISO);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();

    await userEvent.click(
      screen.getByRole("button", { name: /salvar configuração/i }),
    );
    expect(api.salvarConfigIa).toHaveBeenCalledWith({
      provedor_ativo: "claude_cli",
      modelos: {},
    });
    expect(
      await screen.findByText("Configuração de IA salva."),
    ).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(
      "Configuração de IA salva.",
    );
    expect(evento).toHaveBeenCalledTimes(1);
    window.removeEventListener(EVENTO_CONFIG_IA_ATUALIZADA, evento);
  });

  it("envia só os modelos editados no payload de salvar", async () => {
    vi.mocked(api.configIa).mockResolvedValue(config());
    vi.mocked(api.salvarConfigIa).mockResolvedValue(config());
    renderComRota(<ConfigIA />, { rota: "/config" });

    const campo = await screen.findByLabelText("Modelo de análise");
    await userEvent.clear(campo);
    await userEvent.type(campo, "claude-novo");
    await userEvent.click(
      screen.getByRole("button", { name: /salvar configuração/i }),
    );

    expect(api.salvarConfigIa).toHaveBeenCalledWith({
      provedor_ativo: "anthropic",
      modelos: { anthropic: { analise: "claude-novo" } },
    });
  });

  it("não tem campo de senha nem de chave/segredo", async () => {
    vi.mocked(api.configIa).mockResolvedValue(config());
    const { container } = renderComRota(<ConfigIA />, { rota: "/config" });
    await screen.findByRole("radiogroup", { name: /provedor/i });

    expect(container.querySelector('input[type="password"]')).toBeNull();
    const campos = Array.from(
      container.querySelectorAll("input, textarea"),
    ).filter((c) => (c as HTMLInputElement).type !== "radio");
    for (const c of campos) {
      const nome = `${c.getAttribute("name") ?? ""} ${c.id} ${c.getAttribute("placeholder") ?? ""}`;
      expect(nome).not.toMatch(/chave|key|secret|segredo|token|senha/i);
    }
    expect(
      screen.queryByLabelText(/chave|api key|segredo|token|senha/i),
    ).not.toBeInTheDocument();
  });

  it("usa .page-title no título", async () => {
    vi.mocked(api.configIa).mockResolvedValue(config());
    renderComRota(<ConfigIA />, { rota: "/config" });
    expect(
      await screen.findByRole("heading", { level: 1, name: "Provedor de IA" }),
    ).toHaveClass("page-title");
  });

  it("mostra erro de carga com alerta", async () => {
    vi.mocked(api.configIa).mockRejectedValue(new Error("falhou"));
    renderComRota(<ConfigIA />, { rota: "/config" });
    expect(await screen.findByRole("alert")).toHaveTextContent("falhou");
  });
});

describe("ConfigIA.css", () => {
  const css = readFileSync(
    resolve(process.cwd(), "src/pages/ConfigIA.css"),
    "utf8",
  );

  it("só usa tokens --ds-* e a unidade --u, sem hex nem variável antiga", () => {
    expect(css).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
    const usadas = [...css.matchAll(/var\(\s*(--[\w-]+)/g)].map((m) => m[1]);
    expect(usadas.length).toBeGreaterThan(0);
    expect(usadas.filter((v) => v !== "--u" && !v.startsWith("--ds-"))).toEqual(
      [],
    );
  });

  it("tem o breakpoint mobile de 768px", () => {
    expect(css).toContain("@media (max-width: 768px)");
  });
});
