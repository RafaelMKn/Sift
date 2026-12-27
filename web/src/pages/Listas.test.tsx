import { waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { json, recusa } from "../test/empresas";
import { adiavel } from "../test/execucoes";
import {
  bloqueio,
  envios,
  lista,
  paginaDe,
  servirListas,
} from "../test/listas";
import { renderComRota, screen, userEvent, within } from "../test/render";
import Listas from "./Listas";

afterEach(() => vi.unstubAllGlobals());

const abrir = () => renderComRota(<Listas />, { rota: "/listas" });
const nomeDaLista = () =>
  screen.getByRole("textbox", { name: "Nome da lista" });
const criar = () => screen.getByRole("button", { name: /Criar lista|Criando/ });

async function preencher(user: ReturnType<typeof userEvent.setup>) {
  await screen.findByRole("option", { name: "Oferta Sintética" });
  await user.type(nomeDaLista(), "Lista Beta");
}

describe("criar lista", () => {
  it("envio repetido manda um pedido só, com list_id e a oferta", async () => {
    const resposta = adiavel<Response>();
    const pedidos = servirListas({
      "POST /api/listas": () => resposta.promessa,
    });
    const user = userEvent.setup();
    abrir();
    await preencher(user);
    await user.dblClick(criar());
    await user.type(nomeDaLista(), "{Enter}");

    const enviados = envios(pedidos, "/api/listas");
    expect(enviados).toHaveLength(1);
    expect(enviados[0]?.corpo).toEqual({
      list_id: expect.stringMatching(/^[0-9a-f]{32}$/),
      nome: "Lista Beta",
      oferta_id: "oferta-1",
    });
    resposta.resolver(json(lista("l9", "Lista Beta")));
  });

  it("depois de a rede cair, tentar de novo reusa o list_id; outro nome gera outro", async () => {
    const pedidos = servirListas({
      "POST /api/listas": () => Promise.reject(new TypeError("sem rede")),
    });
    const user = userEvent.setup();
    abrir();
    await preencher(user);
    await user.click(criar());
    await screen.findByText(/Não foi possível falar com o servidor/);
    await user.click(criar());
    await waitFor(() => expect(envios(pedidos, "/api/listas")).toHaveLength(2));
    await user.type(nomeDaLista(), " 2");
    await user.click(criar());
    await waitFor(() => expect(envios(pedidos, "/api/listas")).toHaveLength(3));

    const ids = envios(pedidos, "/api/listas").map(
      (p) => (p.corpo as { list_id: string }).list_id,
    );
    expect(ids[1]).toBe(ids[0]);
    expect(ids[2]).not.toBe(ids[0]);
  });

  it.each([404, 409, 422, 500, 503])(
    "erro %i mostra a mensagem e mantém o que foi digitado",
    async (status) => {
      servirListas({
        "POST /api/listas": () =>
          recusa(status, "codigo_sintetico", `Recusa ${status}.`),
      });
      const user = userEvent.setup();
      abrir();
      await preencher(user);
      await user.click(criar());

      expect(await screen.findByRole("alert")).toHaveTextContent(
        `Recusa ${status}.`,
      );
      expect(nomeDaLista()).toHaveValue("Lista Beta");
    },
  );

  it("sem oferta ativa, explica e não envia", async () => {
    const pedidos = servirListas({ "GET /api/portfolio": () => json([]) });
    const user = userEvent.setup();
    abrir();
    await screen.findByText("Não há oferta ativa no Portfólio.", {
      exact: false,
    });
    await user.type(nomeDaLista(), "Lista Beta{Enter}");

    expect(envios(pedidos, "/api/listas")).toHaveLength(0);
  });
});

it("página vazia com `proxima` ainda permite carregar mais", async () => {
  let vez = 0;
  const pedidos = servirListas({
    "GET /api/listas": () =>
      json(
        ++vez === 1
          ? paginaDe([], "cursor-1")
          : paginaDe([lista("l2", "Lista Gama")]),
      ),
  });
  const user = userEvent.setup();
  abrir();
  await screen.findByText("Nenhum item nesta página. Há mais para carregar.");
  await user.click(screen.getByRole("button", { name: "Carregar mais" }));

  await screen.findByRole("link", { name: "Lista Gama" });
  expect(pedidos.some((p) => p.url.search === "?depois=cursor-1")).toBe(true);
  // O botão sumiu: o foco vai para o título da seção, não para o corpo.
  await waitFor(() =>
    expect(screen.getByRole("heading", { name: "Suas listas" })).toHaveFocus(),
  );
});

describe("bloqueios", () => {
  it.each([
    ["Telefone", "telefone", "(11) 90000-4567"],
    ["E-mail", "email", "pessoa@example.com"],
  ])(
    "%s digitado vai só no corpo: nem URL, nem armazenamento, nem console",
    async (rotulo, tipo, valor) => {
      const gravar = vi.spyOn(Storage.prototype, "setItem");
      const logs = (["log", "info", "warn", "error", "debug"] as const).map(
        (m) => vi.spyOn(console, m),
      );
      const pedidos = servirListas({
        "POST /api/bloqueios": () => json(bloqueio({ tipo })),
      });
      const user = userEvent.setup();
      abrir();
      await user.selectOptions(
        screen.getByRole("combobox", { name: "Tipo de contato" }),
        rotulo,
      );
      await user.type(
        screen.getByRole("textbox", { name: "Contato a bloquear" }),
        valor,
      );
      await user.click(screen.getByRole("button", { name: "Bloquear…" }));
      await user.click(
        screen.getByRole("button", { name: "Bloquear contato" }),
      );
      await screen.findByText("Bloqueio registrado.");

      expect(envios(pedidos, "/api/bloqueios")[0]?.corpo).toEqual({
        tipo,
        valor,
        motivo: "pedido_do_contato",
      });
      const fora = JSON.stringify([
        pedidos.map((p) => p.url.href),
        window.location.href,
        gravar.mock.calls,
        logs.flatMap((l) => l.mock.calls),
      ]);
      expect(fora).not.toContain(valor);
      expect(fora).not.toContain(encodeURIComponent(valor));
      vi.restoreAllMocks();
    },
  );

  it("erro no bloqueio aparece no diálogo e mantém o valor; Escape volta ao botão", async () => {
    servirListas({
      "POST /api/bloqueios": () =>
        recusa(422, "telefone_invalido", "Telefone não reconhecido."),
    });
    const user = userEvent.setup();
    abrir();
    await user.type(
      screen.getByRole("textbox", { name: "Contato a bloquear" }),
      "loja.example.com",
    );
    const abre = screen.getByRole("button", { name: "Bloquear…" });
    abre.focus();
    await user.keyboard("{Enter}");
    const dialogo = screen.getByRole("dialog");
    expect(dialogo).toHaveTextContent("bloqueia example.com");
    await user.click(
      within(dialogo).getByRole("button", { name: "Bloquear contato" }),
    );
    expect(await within(dialogo).findByRole("alert")).toHaveTextContent(
      "Telefone não reconhecido.",
    );
    await user.keyboard("{Escape}");

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(abre).toHaveFocus();
    expect(
      screen.getByRole("textbox", { name: "Contato a bloquear" }),
    ).toHaveValue("loja.example.com");
  });

  it("desfaz com confirmação, sem campo no corpo, e o foco vai para o título", async () => {
    let desfeito = false;
    const pedidos = servirListas({
      "GET /api/bloqueios": () =>
        json(paginaDe([bloqueio({ ativo: !desfeito })])),
      "POST /api/bloqueios/b-1/desfazer": () => {
        desfeito = true;
        return json(bloqueio({ ativo: false }));
      },
    });
    const user = userEvent.setup();
    abrir();
    await user.click(
      await screen.findByRole("button", {
        name: "Desfazer o bloqueio de Telefone ***67",
      }),
    );
    expect(envios(pedidos, "/api/bloqueios/b-1/desfazer")).toHaveLength(0);
    await user.click(screen.getByRole("button", { name: "Desfazer bloqueio" }));

    await screen.findByText("Desfeito");
    expect(envios(pedidos, "/api/bloqueios/b-1/desfazer")[0]?.corpo).toEqual(
      {},
    );
    expect(
      screen.getByRole("heading", { name: "Bloqueios de contato" }),
    ).toHaveFocus();
  });
});
