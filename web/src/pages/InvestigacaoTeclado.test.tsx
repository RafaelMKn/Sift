// O fluxo inteiro só pelo teclado (issue 357, critério 5): confirmar, informar um site, abrir a
// empresa e cancelar. O foco visível vem do contorno global, conferido no navegador.
import { describe, expect, it } from "vitest";
import { abrirInvestigacao, acharTitulo, botao } from "../test/investigacao";
import { screen, userEvent } from "../test/render";
import {
  criarServidorDaInvestigacao,
  empresas,
} from "../test/servidorDaInvestigacao";

const LIMITE_DE_TABS = 40;

/** Anda com Tab até o elemento; falha se ele não é alcançável. */
async function irAte(
  usuario: ReturnType<typeof userEvent.setup>,
  achar: () => HTMLElement,
) {
  for (let i = 0; i < LIMITE_DE_TABS; i += 1) {
    await usuario.tab();
    if (document.activeElement === achar()) return;
  }
  throw new Error(`o Tab não chega a ${achar().textContent}`);
}

describe("critério 5: só com o teclado", () => {
  it("confirma, informa o site que faltava, abre a empresa e cancela", async () => {
    const servidor = criarServidorDaInvestigacao(empresas(2));
    abrirInvestigacao(servidor);
    const usuario = userEvent.setup();
    const site = (n: number) =>
      screen.getByRole("textbox", { name: `Site de Empresa Exemplo 0${n}` });
    await acharTitulo("Confirme o limite e os sites");

    await irAte(usuario, () => site(1));
    await usuario.keyboard("https://empresa-01.example.com");
    await irAte(usuario, () => botao("Revisar antes de confirmar"));
    await usuario.keyboard("{Enter}");
    expect(await screen.findByRole("alert")).toHaveFocus();
    await usuario.tab();
    expect(document.activeElement).toHaveTextContent(/^Empresa Exemplo 01:/);
    await usuario.keyboard("{Enter}");
    expect(site(1)).toHaveFocus();
    await usuario.clear(site(1));
    await usuario.keyboard("empresa-01.example.com{Enter}");
    expect(await acharTitulo("Revise e confirme")).toHaveFocus();
    await irAte(usuario, () => botao("Confirmar limite e começar"));
    await usuario.keyboard("{Enter}");
    expect(await screen.findByText(/^Limite confirmado/)).toHaveFocus();
    expect(servidor.confirmacoes()).toHaveLength(1);

    const informar = await screen.findByRole("button", {
      name: "Informar o site de Empresa Exemplo 02",
    });
    await irAte(usuario, () => informar);
    await usuario.keyboard("{Enter}");
    expect(site(2)).toHaveFocus();
    await usuario.keyboard("empresa-02.example.com");
    await irAte(usuario, () => botao("Salvar o site de Empresa Exemplo 02"));
    await usuario.keyboard(" ");
    expect(
      await screen.findByText(/^Site de Empresa Exemplo 02/),
    ).toHaveFocus();
    expect(servidor.confirmacoes()).toHaveLength(2);

    await irAte(usuario, () =>
      screen.getByRole("link", { name: "Empresa Exemplo 02" }),
    );
    await usuario.keyboard("{Enter}");
    await acharTitulo("Meta");
    expect(await acharTitulo("Empresa Exemplo 02")).toHaveFocus();
    await irAte(usuario, () => botao("Cancelar investigação"));
    await usuario.keyboard("{Enter}");
    await irAte(usuario, () => botao("Confirmar cancelamento"));
    await usuario.keyboard("{Enter}");
    expect(await screen.findByText("Cancelada por você.")).toBeVisible();
    expect(servidor.pedidos("cancelar")).toBe(1);
  });
});
