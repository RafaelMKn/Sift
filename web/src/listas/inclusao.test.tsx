import { waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import Empresa from "../pages/Empresa";
import Empresas from "../pages/Empresas";
import {
  conflito,
  DOSSIE_VAZIO,
  detalhe,
  json,
  pagina,
  presente,
  RESTRITO,
  resumo,
  unidade,
} from "../test/empresas";
import { bloqueio, envios, paginaDe, servirListas } from "../test/listas";
import { renderComRota, screen, userEvent, within } from "../test/render";
import { IncluirDialogo } from "./IncluirDialogo";
import { ESCOPO, MAXIMO_DE_LEADS } from "./tipos";

afterEach(() => vi.unstubAllGlobals());

const incluir = () => screen.getByRole("button", { name: "Incluir na lista" });

it("na base de empresas: seleciona, inclui como `selecao` e volta à contagem", async () => {
  const pedidos = servirListas({
    "GET /api/empresas": () =>
      json(pagina([resumo("c1", "Padaria Sintética Aurora")])),
    "POST /api/listas/l1/leads": () => json({ alterados: 1 }),
  });
  const user = userEvent.setup();
  renderComRota(<Empresas />, { rota: "/empresas" });
  await screen.findByRole("link", { name: "Padaria Sintética Aurora" });
  expect(screen.queryByRole("checkbox")).toBeNull();

  await user.click(
    screen.getByRole("button", { name: "Selecionar para uma lista" }),
  );
  await user.click(
    screen.getByRole("checkbox", {
      name: "Selecionar Padaria Sintética Aurora",
    }),
  );
  await user.click(
    screen.getByRole("button", { name: "Incluir em uma lista" }),
  );
  await screen.findByRole("option", { name: "Lista Alfa" });
  await user.click(incluir());

  await screen.findByRole("link", { name: "Lista Alfa" });
  expect(envios(pedidos, "/api/listas/l1/leads")[0]?.corpo).toEqual({
    motivo: "selecao",
    leads: [{ alvo_tipo: "company", alvo_id: "c1", escopo: "padrao" }],
  });
  expect(screen.getByText("0 empresas selecionadas")).toHaveFocus();
});

it("na página da empresa: inclui a unidade como `inclusao_manual`", async () => {
  const pedidos = servirListas({
    "GET /api/empresas/c1": () =>
      json(detalhe("c1", "Exemplo", { unidades: [unidade("u1")] })),
    "GET /api/empresas/c1/dossie": () =>
      json({
        edicao_habilitada: false,
        afirmacoes: [],
        ofertas: [],
        linha_do_tempo: [],
        investigacoes: [],
        investigacoes_total: 0,
      }),
    "POST /api/listas/l1/leads": () => json({ alterados: 0 }),
  });
  const user = userEvent.setup();
  renderComRota(<Empresa />, {
    rota: "/empresas/c1",
    caminho: "/empresas/:id",
  });
  const abre = await screen.findByRole("button", {
    name: "Incluir em uma lista",
  });
  await user.click(abre);
  await screen.findByRole("option", { name: "Lista Alfa" });
  await user.click(incluir());
  expect(envios(pedidos, "/api/listas/l1/leads")).toHaveLength(0);

  await user.click(screen.getByRole("checkbox", { name: "Unidade 1" }));
  await user.click(incluir());

  await screen.findByText("Já estava na lista", { exact: false });
  expect(envios(pedidos, "/api/listas/l1/leads")[0]?.corpo).toEqual({
    motivo: "inclusao_manual",
    leads: [{ alvo_tipo: "establishment", alvo_id: "u1", escopo: "padrao" }],
  });
});

it.each([
  [MAXIMO_DE_LEADS, 1],
  [MAXIMO_DE_LEADS + 1, 0],
])("com %i Leads manda %i pedido", async (quantos, pedidosEsperados) => {
  const pedidos = servirListas({
    "POST /api/listas/l1/leads": () => json({ alterados: quantos }),
  });
  const user = userEvent.setup();
  renderComRota(
    <IncluirDialogo
      leads={Array.from({ length: quantos }, (_, i) => ({
        alvo_tipo: "company" as const,
        alvo_id: `c${i}`,
        escopo: ESCOPO,
      }))}
      motivo="selecao"
      destino={{ current: null }}
      aoIncluir={() => {}}
      aoFechar={() => {}}
    />,
  );
  await screen.findByRole("option", { name: "Lista Alfa" });
  await user.click(incluir());

  await waitFor(() =>
    expect(envios(pedidos, "/api/listas/l1/leads")).toHaveLength(
      pedidosEsperados,
    ),
  );
});

it("sem nenhuma lista, aponta para criar uma e não envia", async () => {
  servirListas({ "GET /api/listas": () => json(paginaDe([])) });
  renderComRota(
    <IncluirDialogo
      leads={[]}
      motivo="selecao"
      destino={{ current: null }}
      aoIncluir={() => {}}
      aoFechar={() => {}}
    />,
  );

  await screen.findByRole("link", { name: "Criar uma lista" });
  expect(incluir()).toHaveAttribute("aria-disabled", "true");
});

it("na página da empresa, cada unidade mostra cidade e CNPJ e o bloqueio vai na escolhida", async () => {
  const pedidos = servirListas({
    "GET /api/empresas/c1": () =>
      json(
        detalhe("c1", "Exemplo", {
          unidades: [
            unidade("u1", { municipio: presente("Campinas") }),
            unidade("u2", {
              municipio: presente("Niterói"),
              uf: presente("RJ"),
              cnpj: presente("00000000000192"),
            }),
          ],
        }),
      ),
    "GET /api/empresas/c1/dossie": () => json(DOSSIE_VAZIO),
    "POST /api/bloqueios": () =>
      json(bloqueio({ tipo: "establishment", valor: "u2" })),
  });
  const user = userEvent.setup();
  renderComRota(<Empresa />, {
    rota: "/empresas/c1",
    caminho: "/empresas/:id",
  });
  await user.click(
    await screen.findByRole("button", { name: "Bloquear contato" }),
  );
  expect(
    screen.getByRole("option", { name: "Unidade 1 · Campinas" }),
  ).toBeVisible();
  await user.selectOptions(
    screen.getByRole("combobox", { name: "O que bloquear" }),
    "u2",
  );
  expect(
    screen.getByRole("option", {
      name: "Unidade 2 · Niterói/RJ · CNPJ 00.000.000/0001-92",
    }),
  ).toBeVisible();
  await user.click(
    within(screen.getByRole("dialog")).getByRole("button", {
      name: "Bloquear contato",
    }),
  );

  await screen.findByText(/Bloqueio registrado: Unidade 2 · Niterói/);
  expect(envios(pedidos, "/api/bloqueios")[0]?.corpo).toMatchObject({
    tipo: "establishment",
    valor: "u2",
  });
});

it("o rótulo da unidade omite CNPJ restrito e município com fontes em conflito", async () => {
  servirListas({
    "GET /api/empresas/c1": () =>
      json(
        detalhe("c1", "Exemplo", {
          unidades: [
            unidade("u1", {
              municipio: conflito(["Campinas", "rfb"], ["Niterói", "osm"]),
              cnpj: RESTRITO,
            }),
          ],
        }),
      ),
    "GET /api/empresas/c1/dossie": () => json(DOSSIE_VAZIO),
  });
  const user = userEvent.setup();
  renderComRota(<Empresa />, {
    rota: "/empresas/c1",
    caminho: "/empresas/:id",
  });
  await user.click(
    await screen.findByRole("button", { name: "Bloquear contato" }),
  );

  expect(screen.getByRole("option", { name: "Unidade 1" })).toBeInTheDocument();
});
