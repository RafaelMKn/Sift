import { waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AUSENTE, json, recusa } from "../test/empresas";
import { adiavel } from "../test/execucoes";
import {
  acionaveis,
  bloqueio,
  empresaDoLead,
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

describe("três estados dos Leads acionáveis", () => {
  it("indisponível explica e não parece lista vazia", async () => {
    servirListas({
      "GET /api/listas/l1/acionaveis": () =>
        recusa(503, "qualificacao_indisponivel", "Sem qualificação."),
    });
    abrir();
    const prontos = await secao("Leads acionáveis");

    await within(prontos).findByText(/qualificação ainda não está ligada/);
    expect(
      within(prontos).queryByText(/ainda não tem Leads acionáveis/),
    ).toBeNull();
    expect(within(prontos).queryByRole("alert")).toBeNull();
  });

  it("vazia diz que não há ninguém", async () => {
    servirListas();
    abrir();
    const prontos = await secao("Leads acionáveis");

    await within(prontos).findByText(
      "Esta lista ainda não tem Leads acionáveis.",
    );
  });

  it("com itens mostra os Leads e, à parte, os não conferidos", async () => {
    servirListas({
      "GET /api/listas/l1/acionaveis": () =>
        json(acionaveis([AURORA], [lead("c2", "Mercado Sintético Brisa")])),
    });
    abrir();
    const prontos = await secao("Leads acionáveis");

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
    const prontos = await secao("Leads acionáveis");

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
  const prontos = await secao("Leads acionáveis");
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

  it("retirada recusada pelo servidor ainda relê a lista", async () => {
    const pedidos = servirListas({
      "GET /api/listas/l1/pesquisa": () => json(paginaDe([AURORA])),
      "POST /api/listas/l1/retiradas": () =>
        recusa(409, "banco_ocupado", "A base está ocupada."),
    });
    const user = userEvent.setup();
    abrir();
    await user.click(await botao("Retirar"));
    const leituras = () =>
      pedidos.filter((p) => p.url.pathname === "/api/listas/l1/pesquisa")
        .length;
    const antes = leituras();
    await user.click(screen.getByRole("button", { name: "Retirar da lista" }));

    await waitFor(() => expect(leituras()).toBeGreaterThan(antes));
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

describe("Lead bloqueado (issue 482)", () => {
  const BLOQUEADO = lead("c2", "Mercado Sintético Brisa", {
    bloqueado: true,
    motivo_do_bloqueio: "bloqueio_ativo",
  });
  const recusaDaEntrega = () =>
    json(
      {
        detail: {
          codigo: "lead_bloqueado",
          mensagem: "Há Lead bloqueado.",
          leads: [
            {
              alvo_tipo: "company",
              alvo_id: "c1",
              escopo: "padrao",
              motivo_do_bloqueio: "bloqueio_ativo",
            },
          ],
        },
      },
      409,
    );
  const linhaDe = async (nome: string) => {
    const pesquisa = await secao("Lista de pesquisa");
    const link = await within(pesquisa).findByRole("link", { name: nome });
    return link.closest("li") as HTMLElement;
  };

  it("mostra `Bloqueado` no lugar da entrega; o Lead livre ao lado a mantém", async () => {
    servirListas({
      "GET /api/listas/l1/pesquisa": () => json(paginaDe([AURORA, BLOQUEADO])),
    });
    abrir();

    const bloqueada = await linhaDe("Mercado Sintético Brisa");
    expect(within(bloqueada).getByText("Bloqueado")).toBeVisible();
    expect(bloqueada).toHaveTextContent("há um bloqueio de contato ativo");
    expect(
      within(bloqueada).queryByRole("button", { name: /Registrar entrega/ }),
    ).toBeNull();
    const livre = await linhaDe("Padaria Sintética Aurora");
    expect(within(livre).queryByText("Bloqueado")).toBeNull();
    expect(
      within(livre).getByRole("button", { name: /Registrar entrega/ }),
    ).toBeVisible();
  });

  it("contato não conferido tem texto próprio; entrega antiga continua marcada", async () => {
    servirListas({
      "GET /api/listas/l1/pesquisa": () =>
        json(
          paginaDe([
            {
              ...BLOQUEADO,
              ja_entregue: true,
              motivo_do_bloqueio: "contato_nao_conferido",
            },
          ]),
        ),
    });
    abrir();

    const linha = await linhaDe("Mercado Sintético Brisa");
    expect(linha).toHaveTextContent("Entregue");
    expect(linha).toHaveTextContent("Bloqueado");
    expect(linha).toHaveTextContent("não pôde ser conferido");
  });

  it("recusa da entrega diz quem está bloqueado e a lista é relida, só pelo teclado", async () => {
    let recusada = false;
    servirListas({
      "GET /api/listas/l1/pesquisa": () =>
        json(
          paginaDe([
            recusada
              ? {
                  ...AURORA,
                  bloqueado: true,
                  motivo_do_bloqueio: "bloqueio_ativo",
                }
              : AURORA,
          ]),
        ),
      "POST /api/listas/l1/entregas": () => {
        recusada = true;
        return recusaDaEntrega();
      },
    });
    const user = userEvent.setup();
    abrir();
    const linha = await linhaDe("Padaria Sintética Aurora");
    within(linha)
      .getByRole("button", { name: /Registrar entrega/ })
      .focus();
    await user.keyboard("{Enter}");
    screen.getByRole("button", { name: "Registrar entrega" }).focus();
    await user.keyboard("{Enter}");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "A entrega não foi registrada. Bloqueado: Padaria Sintética Aurora (há um bloqueio de contato ativo).",
    );
    await within(linha).findByText("Bloqueado");
    await user.keyboard("{Escape}");
    expect(
      screen.getByRole("heading", { name: "Lista de pesquisa" }),
    ).toHaveFocus();
    await user.tab();
    expect(
      screen.getByRole("link", { name: "Padaria Sintética Aurora" }),
    ).toHaveFocus();
  });

  it("erro 500 depois de gravar o bloqueio: a tela relê e mostra o Lead bloqueado", async () => {
    let gravado = false;
    servirListas({
      "GET /api/listas/l1/pesquisa": () =>
        json(
          paginaDe([
            gravado
              ? {
                  ...AURORA,
                  bloqueado: true,
                  motivo_do_bloqueio: "bloqueio_ativo",
                }
              : AURORA,
          ]),
        ),
      "POST /api/bloqueios": () => {
        gravado = true;
        return recusa(500, "listas_falharam", "Falha sintética.");
      },
    });
    const user = userEvent.setup();
    abrir();
    const linha = await linhaDe("Padaria Sintética Aurora");
    await user.click(within(linha).getByRole("button", { name: /^Bloquear/ }));
    await user.click(screen.getByRole("button", { name: "Bloquear contato" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Falha sintética.",
    );
    await within(linha).findByText("Bloqueado");
    expect(
      within(linha).queryByRole("button", { name: /Registrar entrega/ }),
    ).toBeNull();
    expect(screen.queryByText(/Bloqueio registrado/)).toBeNull();
  });
});

it("retirar o que outra aba já retirou não anuncia uma retirada", async () => {
  let vez = 0;
  servirListas({
    "GET /api/listas/l1/pesquisa": () =>
      json(paginaDe(++vez === 1 ? [AURORA] : [])),
    "POST /api/listas/l1/retiradas": () => json({ alterados: 0 }),
  });
  const user = userEvent.setup();
  abrir();
  await user.click(
    await screen.findByRole("button", {
      name: "Retirar: Padaria Sintética Aurora",
    }),
  );
  await user.click(screen.getByRole("button", { name: "Retirar da lista" }));

  await screen.findByText(
    "Padaria Sintética Aurora já não estava nesta lista. Nada mudou.",
  );
  expect(screen.queryByText(/^Retirada da lista:/)).toBeNull();
});

it("duas unidades da mesma empresa têm botões distintos e cada um age na sua", async () => {
  const unidadeDe = (id: string) =>
    lead(id, null, {
      alvo_tipo: "establishment",
      empresa: empresaDoLead("c1", "Padaria Sintética Aurora"),
    });
  const pedidos = servirListas({
    "GET /api/listas/l1/pesquisa": () =>
      json(paginaDe([unidadeDe("u1"), unidadeDe("u2")])),
    "POST /api/listas/l1/entregas": () => json({ entregas: [] }),
  });
  const user = userEvent.setup();
  abrir();
  await user.click(
    await screen.findByRole("button", {
      name: "Registrar entrega: unidade u2 de Padaria Sintética Aurora",
    }),
  );
  await user.click(screen.getByRole("button", { name: "Registrar entrega" }));

  await screen.findByText(/Entrega registrada: unidade u2/);
  expect(envios(pedidos, "/api/listas/l1/entregas")[0]?.corpo).toEqual({
    leads: [{ alvo_tipo: "establishment", alvo_id: "u2", escopo: "padrao" }],
  });
});

it("eventos iguais no mesmo instante não repetem a chave da linha", async () => {
  const erros = vi.spyOn(console, "error");
  const evento = {
    ...lead("c1", "Padaria Sintética Aurora"),
    presente: true,
    motivo: "inclusao_manual",
    em: "2026-12-19T12:00:00+00:00",
  };
  servirListas({
    "GET /api/listas/l1/historico": () => json(paginaDe([evento, evento])),
  });
  abrir();
  const historico = await secao("Histórico");

  await waitFor(() =>
    expect(within(historico).getAllByRole("listitem")).toHaveLength(2),
  );
  expect(erros).not.toHaveBeenCalled();
  erros.mockRestore();
});

it.each([
  ["município", { municipio: AUSENTE }, "Município: Não informado", /^UF: SP/],
  ["UF", { uf: AUSENTE }, "Município: Campinas", /^UF: Não informado$/],
])("falta %s: cada um fica na sua linha", async (_, falta, municipio, uf) => {
  servirListas({
    "GET /api/listas/l1/pesquisa": () =>
      json(
        paginaDe([
          lead("c1", null, {
            empresa: { ...empresaDoLead("c1", "Aurora Sintética"), ...falta },
          }),
        ]),
      ),
  });
  abrir();
  const pesquisa = await secao("Lista de pesquisa");
  await within(pesquisa).findByRole("link", { name: "Aurora Sintética" });
  const linhas = [...pesquisa.querySelectorAll(".listas-nome > span")].map(
    (no) => no.textContent ?? "",
  );

  expect(linhas).toHaveLength(3);
  expect(linhas[1]?.startsWith(municipio)).toBe(true);
  expect(linhas[1]).not.toContain("UF:");
  expect(linhas[2]).toMatch(uf);
});
