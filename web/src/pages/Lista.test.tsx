import { waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { json, recusa } from "../test/empresas";
import { adiavel } from "../test/execucoes";
import {
  acionaveis,
  bloqueio,
  envios,
  lead,
  paginaDe,
  servirListas,
} from "../test/listas";
import { renderComRota, screen, userEvent, within } from "../test/render";
import Lista from "./Lista";

afterEach(() => vi.unstubAllGlobals());

const abrir = () =>
  renderComRota(<Lista />, { rota: "/listas/l1", caminho: "/listas/:id" });
const secao = (nome: string) => screen.findByRole("region", { name: nome });
const AURORA = lead("c1", "Padaria Sintética Aurora");
const comUm = () => json(paginaDe([AURORA]));

describe("três estados dos prontos para abordar", () => {
  it("indisponível explica e não parece lista vazia", async () => {
    servirListas({
      "GET /api/listas/l1/acionaveis": () =>
        recusa(503, "qualificacao_indisponivel", "Sem qualificação."),
    });
    abrir();
    const prontos = await secao("Prontos para abordar");

    await within(prontos).findByText(/qualificação ainda não está ligada/);
    expect(within(prontos).queryByText(/Nenhum Lead está pronto/)).toBeNull();
    expect(within(prontos).queryByRole("alert")).toBeNull();
  });

  it("vazia diz que não há ninguém", async () => {
    servirListas();
    abrir();
    const prontos = await secao("Prontos para abordar");

    await within(prontos).findByText(
      "Nenhum Lead está pronto para abordar agora.",
    );
  });

  it("com itens mostra os Leads e, à parte, os não conferidos", async () => {
    servirListas({
      "GET /api/listas/l1/acionaveis": () =>
        json(acionaveis([AURORA], [lead("c2", "Mercado Sintético Brisa")])),
    });
    abrir();
    const prontos = await secao("Prontos para abordar");

    await within(prontos).findByRole("link", {
      name: "Padaria Sintética Aurora",
    });
    expect(
      within(prontos).getByRole("heading", { name: "Contato não conferido" }),
    ).toBeVisible();
    expect(prontos).toHaveTextContent("Mercado Sintético Brisa");
  });

  it("outro erro 503 é erro, com tentar de novo", async () => {
    servirListas({
      "GET /api/listas/l1/acionaveis": () =>
        recusa(503, "banco_ocupado", "O banco está ocupado."),
    });
    abrir();
    const prontos = await secao("Prontos para abordar");

    expect(await within(prontos).findByRole("alert")).toHaveTextContent(
      "O banco está ocupado.",
    );
  });
});

it("página vazia de prontos com `proxima` carrega a seguinte", async () => {
  let vez = 0;
  servirListas({
    "GET /api/listas/l1/acionaveis": () =>
      json(++vez === 1 ? acionaveis([], [], "cursor-1") : acionaveis([AURORA])),
  });
  const user = userEvent.setup();
  abrir();
  const prontos = await secao("Prontos para abordar");
  await user.click(
    await within(prontos).findByRole("button", { name: "Carregar mais" }),
  );

  await within(prontos).findByRole("link", {
    name: "Padaria Sintética Aurora",
  });
});

it("Lead sem `empresa` mostra o identificador, sem consulta por linha", async () => {
  const pedidos = servirListas({
    "GET /api/listas/l1/pesquisa": () =>
      json(paginaDe([lead("c1", null), lead("c2", null)])),
  });
  abrir();
  const pesquisa = await secao("Lista de pesquisa");

  await within(pesquisa).findByText("c2");
  expect(pedidos.filter((p) => p.url.pathname.includes("empresas"))).toEqual(
    [],
  );
});

it("lista que não existe", async () => {
  servirListas({
    "GET /api/listas/l1": () =>
      recusa(404, "lista_inexistente", "A lista não existe."),
  });
  abrir();

  await screen.findByRole("heading", { name: "Lista não encontrada" });
});

describe("ações de um Lead", () => {
  const botao = async (nome: string) =>
    within(await secao("Lista de pesquisa")).findByRole("button", {
      name: `${nome}: Padaria Sintética Aurora`,
    });

  it("retira pelo teclado, com motivo; o texto diz que a empresa fica na base", async () => {
    let retirada = false;
    const pedidos = servirListas({
      "GET /api/listas/l1/pesquisa": () =>
        json(paginaDe(retirada ? [] : [AURORA])),
      "POST /api/listas/l1/retiradas": () => {
        retirada = true;
        return json({ alterados: 1 });
      },
    });
    const user = userEvent.setup();
    abrir();
    const retirar = await botao("Retirar");
    retirar.focus();
    await user.keyboard("{Enter}");
    const dialogo = screen.getByRole("dialog", { name: "Retirar da lista" });
    expect(dialogo).toHaveTextContent("A empresa continua na base");
    expect(
      within(dialogo).getByRole("button", { name: "Cancelar" }),
    ).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(retirar).toHaveFocus();
    expect(envios(pedidos, "/api/listas/l1/retiradas")).toHaveLength(0);

    await user.keyboard("{Enter}");
    await user.selectOptions(
      screen.getByRole("combobox", { name: "Motivo da retirada" }),
      "correcao",
    );
    screen.getByRole("button", { name: "Retirar da lista" }).focus();
    await user.keyboard("{Enter}");

    await screen.findByText("Retirada da lista: Padaria Sintética Aurora.");
    expect(envios(pedidos, "/api/listas/l1/retiradas")[0]?.corpo).toEqual({
      motivo: "correcao",
      leads: [{ alvo_tipo: "company", alvo_id: "c1", escopo: "padrao" }],
    });
    expect(
      screen.getByRole("heading", { name: "Lista de pesquisa" }),
    ).toHaveFocus();
  });

  it("entrega pede confirmação, manda uma vez e o Lead aparece marcado", async () => {
    let entregue = false;
    const resposta = adiavel<Response>();
    const pedidos = servirListas({
      "GET /api/listas/l1/pesquisa": () =>
        json(paginaDe([{ ...AURORA, ja_entregue: entregue }])),
      "POST /api/listas/l1/entregas": () => resposta.promessa,
    });
    const user = userEvent.setup();
    abrir();
    await user.click(await botao("Registrar entrega"));
    await user.dblClick(
      screen.getByRole("button", { name: "Registrar entrega" }),
    );
    await user.keyboard("{Escape}");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    entregue = true;
    resposta.resolver(json({ entregas: [] }));

    const pesquisa = await secao("Lista de pesquisa");
    await within(pesquisa).findByText("Entregue");
    expect(envios(pedidos, "/api/listas/l1/entregas")).toHaveLength(1);
    expect(
      within(pesquisa).queryByRole("button", { name: /Registrar entrega/ }),
    ).toBeNull();
  });

  it("bloqueia a empresa com motivo", async () => {
    const pedidos = servirListas({
      "GET /api/listas/l1/pesquisa": comUm,
      "POST /api/bloqueios": () =>
        json(bloqueio({ tipo: "company", valor: "c1" })),
    });
    const user = userEvent.setup();
    abrir();
    await user.click(await botao("Bloquear"));
    await user.click(screen.getByRole("button", { name: "Bloquear contato" }));

    await screen.findByText("Bloqueio registrado: Padaria Sintética Aurora.");
    expect(envios(pedidos, "/api/bloqueios")[0]?.corpo).toEqual({
      tipo: "company",
      valor: "c1",
      motivo: "pedido_do_contato",
    });
  });

  it.each([404, 409, 422, 500, 503])(
    "erro %i fica no diálogo, com o motivo escolhido",
    async (status) => {
      servirListas({
        "GET /api/listas/l1/pesquisa": comUm,
        "POST /api/listas/l1/retiradas": () =>
          recusa(status, "codigo_sintetico", `Recusa ${status}.`),
      });
      const user = userEvent.setup();
      abrir();
      await user.click(await botao("Retirar"));
      const motivo = screen.getByRole("combobox", {
        name: "Motivo da retirada",
      });
      await user.selectOptions(motivo, "correcao");
      await user.click(
        screen.getByRole("button", { name: "Retirar da lista" }),
      );

      expect(await screen.findByRole("alert")).toHaveTextContent(
        `Recusa ${status}.`,
      );
      expect(motivo).toHaveValue("correcao");
    },
  );

  it("releitura depois de carregar mais volta à primeira página", async () => {
    const BRISA = lead("c2", "Mercado Sintético Brisa");
    let vez = 0;
    servirListas({
      "GET /api/listas/l1/pesquisa": () => {
        vez += 1;
        if (vez === 2) return json(paginaDe([BRISA]));
        return json(paginaDe([AURORA], "cursor-1"));
      },
      "POST /api/listas/l1/entregas": () => json({ entregas: [] }),
    });
    const user = userEvent.setup();
    abrir();
    const pesquisa = await secao("Lista de pesquisa");
    await user.click(
      await within(pesquisa).findByRole("button", { name: "Carregar mais" }),
    );
    await within(pesquisa).findByRole("link", { name: /Brisa/ });
    await user.click(await botao("Registrar entrega"));
    await user.click(screen.getByRole("button", { name: "Registrar entrega" }));

    await waitFor(() =>
      expect(
        within(pesquisa).queryByRole("link", { name: /Brisa/ }),
      ).toBeNull(),
    );
    expect(
      within(pesquisa).getByRole("button", { name: "Carregar mais" }),
    ).toBeVisible();
  });
});
