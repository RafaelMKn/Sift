// Histórico, registro e "baixar de novo" das exportações (issues 332 e 514).
import { afterEach, expect, it, vi } from "vitest";
import { json, recusa } from "../test/empresas";
import {
  espiarDownloads,
  fora,
  item,
  resultado,
  resumo,
} from "../test/exportacoes";
import { envios, paginaDe, servirListas } from "../test/listas";
import { renderComRota, screen, userEvent, within } from "../test/render";
import Exportacao from "./Exportacao";
import { api } from "./fonte";
import Historico from "./Historico";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const HISTORICO = "GET /api/exportacoes";

function abrirHistorico(rota: () => Response) {
  const pedidos = servirListas({ [HISTORICO]: rota });
  const user = userEvent.setup();
  renderComRota(<Historico />);
  return { pedidos, user };
}

it("pagina o histórico pelo cursor e liga cada linha ao registro", async () => {
  const respostas = [
    paginaDe([resumo()], "c1"),
    paginaDe([resumo({ export_id: "x2", finalidade: "revisao_interna" })]),
  ];
  const { pedidos, user } = abrirHistorico(() => json(respostas.shift()));

  await user.click(
    await screen.findByRole("button", { name: "Carregar mais" }),
  );

  expect(
    await screen.findByRole("link", { name: /Revisão interna/ }),
  ).toHaveAttribute("href", "/exportacoes/x2");
  expect(
    screen.getByRole("link", { name: /Prospecção comercial/ }),
  ).toBeVisible();
  expect(pedidos.at(-1)?.url.searchParams.get("cursor")).toBe("c1");
});

it("cursor recusado: tentar de novo recomeça do começo", async () => {
  const respostas = [
    () => json(paginaDe([resumo()], "velho")),
    () => recusa(422, "cursor_invalido", "x"),
    () => json(paginaDe([resumo()])),
  ];
  const { pedidos, user } = abrirHistorico(
    () => respostas.shift()?.() as Response,
  );
  await user.click(
    await screen.findByRole("button", { name: "Carregar mais" }),
  );
  await user.click(
    await screen.findByRole("button", { name: "Tentar de novo" }),
  );

  await screen.findByRole("link", { name: /Prospecção comercial/ });
  expect(pedidos.at(-1)?.url.searchParams.has("cursor")).toBe(false);
});

it("histórico vazio diz como começar", async () => {
  abrirHistorico(() => json(paginaDe([])));

  expect(await screen.findByText(/Nenhuma exportação ainda/)).toBeVisible();
});

it("duas exportações do mesmo dia se distinguem pela hora local e trazem a versão das colunas", async () => {
  vi.stubEnv("TZ", "America/Sao_Paulo");
  abrirHistorico(() =>
    json(
      paginaDe([
        // Já é dia 20 em UTC, mas ainda dia 19 para quem lê.
        resumo({
          export_id: "x2",
          criado_em: "2026-12-20T01:30:00+00:00",
          versao_das_colunas: 2,
          incluidos: 3,
          excluidos: 2,
          campos_omitidos: 1,
        }),
        // Exportação antiga, de antes da coluna de atribuição.
        resumo({ versao_das_colunas: 1 }),
      ]),
    ),
  );
  const [nova, antiga] = await screen.findAllByRole("listitem");

  expect(within(nova as HTMLElement).getByRole("link")).toHaveAccessibleName(
    "Prospecção comercial · 19/12/2026, 22:30",
  );
  expect(nova).toHaveTextContent("3 no arquivo, 2 fora, 1 campo omitido");
  expect(nova).toHaveTextContent("Versão das colunas: 2");
  expect(within(antiga as HTMLElement).getByRole("link")).toHaveAccessibleName(
    "Prospecção comercial · 19/12/2026, 09:00",
  );
  expect(antiga).toHaveTextContent("1 no arquivo, 0 fora, 0 campos omitidos");
  expect(antiga).toHaveTextContent("Versão das colunas: 1");
});

const DETALHE = "GET /api/exportacoes/x1";
const REPETIR = "POST /api/exportacoes/x1/repetir";
const registro = {
  ...resumo({ excluidos: 1 }),
  itens: [
    item("c1", "Padaria Sintética Aurora", { celulas: undefined }),
    fora("c2", "Mercado Sintético Brisa", "sem_qualificacao"),
  ],
};

async function baixarDeNovo(repetir: () => Response | Promise<Response>) {
  const pedidos = servirListas({
    [DETALHE]: () => json(registro),
    [REPETIR]: repetir,
  });
  const user = userEvent.setup();
  renderComRota(<Exportacao />, {
    rota: "/exportacoes/x1",
    caminho: "/exportacoes/:id",
  });
  await user.click(
    await screen.findByRole("button", { name: "Baixar de novo" }),
  );
  const confirmar = within(screen.getByRole("dialog")).getByRole("button", {
    name: "Conferir e baixar",
  });
  return { pedidos, user, confirmar };
}

it("o registro lista quem saiu e quem ficou fora, e só pede ao confirmar", async () => {
  const { pedidos } = await baixarDeNovo(() => json(resultado()));

  const secao = screen.getByRole("region", { name: "Leads deste pedido" });
  expect(secao).toHaveTextContent("Sem qualificação para a oferta desta lista");
  expect(secao.querySelector("details")).toBeNull();
  expect(envios(pedidos, "/api/exportacoes/x1/repetir")).toHaveLength(0);
});

it("o registro mostra a data e a hora locais e a versão das colunas", async () => {
  vi.stubEnv("TZ", "America/Sao_Paulo");
  servirListas({
    [DETALHE]: () => json({ ...registro, versao_das_colunas: 2 }),
  });
  renderComRota(<Exportacao />, {
    rota: "/exportacoes/x1",
    caminho: "/exportacoes/:id",
  });

  expect(await screen.findByText(/^Prospecção comercial/)).toHaveTextContent(
    "Prospecção comercial · 19/12/2026, 09:00 · 1 no arquivo, 1 fora, 0 campos omitidos · Versão das colunas: 2",
  );
});

it("o identificador vai codificado no caminho das rotas do registro", async () => {
  const pedidos = servirListas();

  await api.obter("x/1?a").catch(() => {});
  await api.repetir("x/1?a").catch(() => {});

  expect(pedidos.map((p) => p.url.pathname)).toEqual([
    "/api/exportacoes/x%2F1%3Fa",
    "/api/exportacoes/x%2F1%3Fa/repetir",
  ]);
});

it("ao lado do botão, diz com quais Leads a repetição é feita", async () => {
  servirListas({ [DETALHE]: () => json(registro) });
  renderComRota(<Exportacao />, {
    rota: "/exportacoes/x1",
    caminho: "/exportacoes/:id",
  });

  expect(
    await screen.findByRole("button", { name: "Baixar de novo" }),
  ).toHaveAccessibleDescription(
    "A repetição usa os mesmos Leads desta exportação, inclusive quem saiu da lista depois. Quem perdeu a qualificação ou foi bloqueado fica de fora.",
  );
});

it("baixar de novo confere outra vez, baixa e diz quem saiu", async () => {
  const baixados = espiarDownloads();
  const { pedidos, user, confirmar } = await baixarDeNovo(() =>
    json(
      resultado({
        diferenca: {
          sairam: [
            {
              alvo_tipo: "company",
              alvo_id: "c1",
              oferta_id: "oferta-1",
              motivo: "bloqueado",
            },
          ],
          mudaram: [],
        },
      }),
    ),
  );
  await user.click(confirmar);

  const secao = await screen.findByRole("region", { name: "Arquivo gerado" });
  expect(secao).toHaveTextContent("Padaria Sintética Aurora");
  expect(secao).toHaveTextContent("Empresa, unidade ou contato bloqueado");
  expect(envios(pedidos, "/api/exportacoes/x1/repetir")).toHaveLength(1);
  expect(envios(pedidos, "/api/exportacoes/x1/repetir")[0]?.corpo).toBe(
    undefined,
  );
  expect(baixados).toHaveLength(1);
});

it("baixar de novo recusado não baixa e diz por quê", async () => {
  const baixados = espiarDownloads();
  const { user, confirmar } = await baixarDeNovo(() =>
    recusa(404, "exportacao_desconhecida", "x"),
  );
  await user.click(confirmar);

  expect(
    await within(screen.getByRole("dialog")).findByRole("alert"),
  ).toHaveTextContent("não foi encontrada");
  expect(screen.getByRole("dialog")).not.toHaveTextContent(
    "pode já estar no histórico",
  );
  expect(baixados).toHaveLength(0);
});

it("baixar de novo sem resposta avisa que a exportação pode já estar no histórico", async () => {
  const baixados = espiarDownloads();
  const { user, confirmar } = await baixarDeNovo(() =>
    Promise.reject(new TypeError("sem rede")),
  );
  await user.click(confirmar);

  expect(
    await within(screen.getByRole("dialog")).findByRole("alert"),
  ).toHaveTextContent(
    "A nova exportação pode já estar no histórico: confira antes de repetir.",
  );
  expect(baixados).toHaveLength(0);
});

it("repetição demorada: diz que está em andamento e pede uma vez só", async () => {
  espiarDownloads();
  let resolver: (resposta: Response) => void = () => {};
  const resposta = new Promise<Response>((ok) => {
    resolver = ok;
  });
  const pedidos = servirListas({
    [DETALHE]: () => json(registro),
    [REPETIR]: () => resposta,
  });
  const user = userEvent.setup();
  renderComRota(<Exportacao />, {
    rota: "/exportacoes/x1",
    caminho: "/exportacoes/:id",
  });
  await user.click(
    await screen.findByRole("button", { name: "Baixar de novo" }),
  );
  const botao = within(screen.getByRole("dialog")).getByRole("button", {
    name: "Conferir e baixar",
  });
  await user.click(botao);
  await user.click(botao);

  expect(botao).toHaveTextContent("Enviando…");
  expect(envios(pedidos, "/api/exportacoes/x1/repetir")).toHaveLength(1);
  resolver(json(resultado()));
  await screen.findByRole("region", { name: "Arquivo gerado" });
});

it("banco ocupado ao baixar de novo: dá para tentar outra vez", async () => {
  espiarDownloads();
  let vez = 0;
  const { pedidos, user, confirmar } = await baixarDeNovo(() =>
    vez++ === 0 ? recusa(503, "banco_ocupado", "x") : json(resultado()),
  );
  await user.click(confirmar);
  expect(
    await within(screen.getByRole("dialog")).findByRole("alert"),
  ).toHaveTextContent("tente de novo");

  await user.click(confirmar);
  await screen.findByRole("region", { name: "Arquivo gerado" });
  expect(envios(pedidos, "/api/exportacoes/x1/repetir")).toHaveLength(2);
});
