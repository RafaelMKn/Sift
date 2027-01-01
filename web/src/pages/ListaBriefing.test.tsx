// O painel de briefing em /listas/:id lê o dossiê do Lead aberto (issue 330).
import { waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { json, recusa } from "../test/empresas";
import { adiavel } from "../test/execucoes";
import { acionaveis, EM, lead, servirListas } from "../test/listas";
import { renderComRota, screen, userEvent, within } from "../test/render";
import Lista from "./Lista";

afterEach(() => vi.unstubAllGlobals());

const AURORA = lead("c1", "Padaria Sintética Aurora");
const UNIDADE = lead("e2", "Padaria Sintética Aurora", {
  alvo_tipo: "establishment",
  empresa: { ...AURORA.empresa, company_id: "c1" },
});
const BRISA = lead("c2", "Mercado Sintético Brisa");

const analise = (hipotese: string, criada_em = EM, fatos: unknown[] = []) => ({
  oportunidade_id: hipotese,
  criada_em,
  estado: "acionavel",
  motivos: [],
  fit_estado: "avaliado",
  fit_nota: null,
  fit_evidencias: [],
  fit_criterios: [],
  condicoes: [],
  contraindicacoes: [],
  briefing: {
    versao: 1,
    criado_em: criada_em,
    fatos,
    hipoteses: [hipotese],
    perguntas: [],
    edicoes: [],
  },
});
const oferta = (
  oferta_id: string,
  establishment_id: string | null,
  ...analises: unknown[]
) => ({ oferta_id, nome: "Oferta Sintética", establishment_id, analises });
const dossie = (...ofertas: unknown[]) =>
  json({
    edicao_habilitada: true,
    afirmacoes: [],
    ofertas,
    linha_do_tempo: [],
    investigacoes: [],
    investigacoes_total: 0,
    gates: null,
    cobertura: null,
  });
const DOIS_PARES = () =>
  dossie(
    oferta("oferta-2", null, analise("outra oferta")),
    oferta("oferta-1", "e1", analise("outra unidade")),
    oferta("oferta-1", null, analise("da empresa")),
    oferta("oferta-1", "e2", analise("da unidade dois")),
  );

async function abrir(leads: unknown[], rotas = {}) {
  const pedidos = servirListas({
    "GET /api/listas/l1/acionaveis": () => json(acionaveis(leads)),
    "GET /api/empresas/c1/dossie": DOIS_PARES,
    ...rotas,
  });
  const user = userEvent.setup();
  renderComRota(<Lista />, { rota: "/listas/l1", caminho: "/listas/:id" });
  const secao = await screen.findByRole("region", { name: "Leads acionáveis" });
  const botoes = await within(secao).findAllByRole("button", {
    name: /^Ver briefing/,
  });
  return { pedidos, user, botoes };
}
const painel = () => screen.getByRole("dialog", { name: /^Briefing:/ });

it.each([
  ["da empresa", AURORA],
  ["da unidade dois", UNIDADE],
])("abre o briefing %s, sem pegar o de outro par", async (texto, alvo) => {
  const { user, botoes, pedidos } = await abrir([alvo]);
  expect(pedidos.some((p) => p.url.pathname.endsWith("dossie"))).toBe(false);
  await user.click(botoes[0]);

  await within(painel()).findByText(`Hipótese: ${texto}`);
  expect(within(painel()).getAllByText(/Hipótese:/)).toHaveLength(1);
});

it("sem par exato de oferta e unidade, diz que não há briefing", async () => {
  const { user, botoes } = await abrir([AURORA], {
    "GET /api/empresas/c1/dossie": () =>
      dossie(
        oferta("oferta-2", null, analise("outra oferta")),
        oferta("oferta-1", "e1", analise("outra unidade")),
      ),
  });
  await user.click(botoes[0]);

  await within(painel()).findByText(/ainda não tem briefing/);
  expect(within(painel()).queryByText(/Hipótese:/)).toBeNull();
});

it("usa a última análise da lista, mesmo com data menor, e marca o restrito", async () => {
  const { user, botoes } = await abrir([AURORA], {
    "GET /api/empresas/c1/dossie": () =>
      dossie(
        oferta(
          "oferta-1",
          null,
          analise("primeira", "2026-12-20T00:00:00+00:00"),
          analise("última", "2026-01-01T00:00:00+00:00", [
            {
              claim_id: "a1",
              campo: "porte",
              valor: null,
              contraindica: false,
              corrigido_depois: false,
              contato_bloqueado: false,
            },
          ]),
        ),
      ),
  });
  await user.click(botoes[0]);

  await within(painel()).findByText("Hipótese: última");
  expect(within(painel()).queryByText("Hipótese: primeira")).toBeNull();
  expect(painel()).toHaveTextContent("informação restrita");
});

it.each([
  ["bloqueado, sem o valor", true, null, "Contato bloqueado"],
  ["restrito por outro motivo", false, null, "informação restrita"],
  ["livre, com o valor", false, "+55 11 5555-0142", "+55 11 5555-0142"],
])(
  "mostra o fato de contato %s",
  async (_, contato_bloqueado, valor, texto) => {
    const fato = {
      claim_id: "a1",
      campo: "telefone",
      valor,
      contraindica: false,
      corrigido_depois: false,
      contato_bloqueado,
    };
    const { user, botoes } = await abrir([AURORA], {
      "GET /api/empresas/c1/dossie": () =>
        dossie(oferta("oferta-1", null, analise("com contato", EM, [fato]))),
    });
    await user.click(botoes[0]);

    await within(painel()).findByText("Hipótese: com contato");
    expect(within(painel()).getByRole("listitem")).toHaveTextContent(texto);
  },
);

it("falha tem texto próprio e nova tentativa", async () => {
  let resposta = () => recusa(500, "falha", "Erro sintético.");
  const { user, botoes } = await abrir([AURORA], {
    "GET /api/empresas/c1/dossie": () => resposta(),
  });
  await user.click(botoes[0]);

  await within(painel()).findByText(/Não foi possível carregar o briefing/);
  expect(within(painel()).queryByText(/ainda não tem briefing/)).toBeNull();
  resposta = DOIS_PARES;
  await user.click(
    within(painel()).getByRole("button", { name: "Tentar de novo" }),
  );
  await within(painel()).findByText("Hipótese: da empresa");
  // O botão sumiu na releitura: o foco não cai no corpo da página.
  expect(
    within(painel()).getByRole("button", { name: "Fechar" }),
  ).toHaveFocus();
});

it("textos iguais aparecem duas vezes, sem chave repetida", async () => {
  const erros = vi.spyOn(console, "error");
  const repetida = analise("repetida");
  repetida.briefing.hipoteses.push("repetida");
  repetida.briefing.perguntas.push("igual?" as never, "igual?" as never);
  const { user, botoes } = await abrir([AURORA], {
    "GET /api/empresas/c1/dossie": () =>
      dossie(oferta("oferta-1", null, repetida)),
  });
  await user.click(botoes[0]);

  expect(
    await within(painel()).findAllByText("Hipótese: repetida"),
  ).toHaveLength(2);
  expect(within(painel()).getAllByText("Pergunta: igual?")).toHaveLength(2);
  expect(erros).not.toHaveBeenCalled();
  erros.mockRestore();
});

it("pelo teclado: abre, fecha com Esc e o foco volta ao Lead", async () => {
  const { user, botoes } = await abrir([AURORA]);
  botoes[0].focus();
  await user.keyboard("{Enter}");
  expect(
    within(painel()).getByRole("button", { name: "Fechar" }),
  ).toHaveFocus();

  await user.keyboard("{Escape}");

  expect(screen.queryByRole("dialog")).toBeNull();
  expect(botoes[0]).toHaveFocus();
});

it("abrir outro Lead antes da resposta do primeiro não troca o conteúdo", async () => {
  const primeira = adiavel<Response>();
  const { user, botoes } = await abrir([AURORA, BRISA], {
    "GET /api/empresas/c1/dossie": () => primeira.promessa,
    "GET /api/empresas/c2/dossie": () =>
      dossie(oferta("oferta-1", null, analise("da segunda"))),
  });
  await user.click(botoes[0]);
  await user.click(within(painel()).getByRole("button", { name: "Fechar" }));
  await user.click(botoes[1]);
  await within(painel()).findByText("Hipótese: da segunda");

  primeira.resolver(DOIS_PARES());
  await primeira.promessa;

  await waitFor(() =>
    expect(painel()).toHaveTextContent("Mercado Sintético Brisa"),
  );
  expect(within(painel()).queryByText("Hipótese: da empresa")).toBeNull();
  within(painel()).getByText("Hipótese: da segunda");
});
