import { describe, expect, it, vi } from "vitest";
import { criarFonteDeFixtures } from "../prospeccao/fixtures";
import { criarFonteHttp } from "../prospeccao/http";
import {
  adiavel,
  PLANO_PADRAO,
  renderProspectar,
  revisarPlano,
} from "../test/prospeccao";
import { screen, userEvent } from "../test/render";

const botao = (nome: RegExp | string) =>
  screen.getByRole("button", { name: nome });

/** Fonte HTTP de verdade; o `fetch` falso segura a resposta do POST até o teste liberá-la. */
function fonteHttpComPostPendente(segurar: Promise<void>) {
  const base = criarFonteDeFixtures();
  const chamadas: { metodo: string; corpo: unknown }[] = [];
  const buscar = vi.fn(async (_url: string, init?: RequestInit) => {
    const corpo =
      typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    chamadas.push({ metodo: init?.method ?? "GET", corpo });
    await segurar;
    const criada = await base.criar(corpo.plano, corpo.confirmacao_orcamento);
    return new Response(JSON.stringify(criada), { status: 201 });
  });
  return { fonte: criarFonteHttp(buscar), chamadas };
}

describe("criação da prévia pendente (L-102)", () => {
  it("não dá para trocar de plano enquanto a criação espera: a resposta chega ao plano e ao modo que a pediram", async () => {
    const espera = adiavel<void>();
    const { fonte, chamadas } = fonteHttpComPostPendente(espera.promessa);
    const usuario = userEvent.setup();
    renderProspectar(fonte);
    await revisarPlano(usuario, { ...PLANO_PADRAO, manual: true });
    await usuario.click(botao(/^Confirmar orçamento de 100 registros/));
    await usuario.click(botao("Criar prévia"));
    expect(
      await screen.findByRole("button", { name: "Criando a prévia…" }),
    ).toBeDisabled();
    expect(botao("Editar plano")).toBeDisabled();
    await usuario.click(botao("Editar plano"));
    expect(
      screen.getByRole("heading", { level: 2, name: "Revisão do plano" }),
    ).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Revisar plano" }),
    ).not.toBeInTheDocument();
    espera.resolver();
    await screen.findByRole("heading", { level: 2, name: "Prospecção criada" });
    const criacoes = chamadas.filter((c) => c.metodo === "POST");
    expect(criacoes).toHaveLength(1);
    expect(criacoes[0].corpo).toMatchObject({
      plano: { meta: 8 },
      confirmacao_orcamento: { meta: 8, orcamento: 100 },
    });
    expect(screen.getByText("Manual, na prévia")).toBeVisible();
    expect(botao("Selecionar os escolhidos")).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Selecionar todos os candidatos" }),
    ).not.toBeInTheDocument();
  });
});
