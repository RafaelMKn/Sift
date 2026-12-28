// Atualizar e Reanalisar no dossiê (issues 492 e 537): o que a tela diz antes, o que envia
// e o que mostra depois. Respostas sintéticas, sem dado real.
import { fireEvent, render, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import Empresa from "../../pages/Empresa";
import { DOSSIE_VAZIO, detalhe, json, recusa } from "../../test/empresas";
import { renderComRota, screen, userEvent, within } from "../../test/render";
import type { InvestigacaoDoDossie } from "../dossie";
import { Acoes } from "./Acoes";

afterEach(() => vi.unstubAllGlobals());

const MIB = 1024 * 1024;

const investigacao = (
  numero: number,
  mudancas: Partial<InvestigacaoDoDossie> = {},
): InvestigacaoDoDossie => ({
  numero,
  investigation_run_id: `inv-${numero}`,
  original_id: `inv-${numero}`,
  prospecting_run_id: "prosp-a",
  tipo: "prospeccao",
  estado: "concluida",
  data: `2026-12-0${numero}T10:00:00+00:00`,
  descartes: [],
  ...mudancas,
});

const orcamento = (mudancas: object = {}) => ({
  candidatos: 4,
  sugestao: { acoes: 40, bytes: 8 * MIB, tokens: 4000 },
  ia_com_limite: true,
  confirmado: null,
  leitura_ativa: true,
  ...mudancas,
});

/** Três investigações de duas prospecções; a 2 é uma atualização da 1. */
const DUAS_PROSPECCOES = [
  investigacao(3, { prospecting_run_id: "prosp-b" }),
  investigacao(2, { original_id: "inv-1", tipo: "atualizacao" }),
  investigacao(1),
];

interface Pedido {
  metodo: string;
  caminho: string;
  corpo: unknown;
}

function servir({
  investigacoes = [investigacao(1)],
  total = investigacoes.length,
  ler = () => json(orcamento()),
  gravar = () =>
    json(
      {
        investigation_run_id: "atu-nova",
        prospecting_run_id: "prosp-a",
        criada: true,
        execucoes: [{ investigation_run_id: "inv-1", estado: "na_fila" }],
      },
      201,
    ),
}: {
  investigacoes?: InvestigacaoDoDossie[];
  total?: number;
  ler?: (pedido: Pedido) => Response | Promise<Response>;
  gravar?: (pedido: Pedido) => Response | Promise<Response>;
} = {}) {
  const pedidos: Pedido[] = [];
  let dossies = 0;
  vi.stubGlobal("fetch", async (caminho: string, init: RequestInit = {}) => {
    const url = new URL(caminho, "http://sift.example");
    if (url.pathname.endsWith("/dossie")) {
      dossies += 1;
      return json({
        ...DOSSIE_VAZIO,
        investigacoes,
        investigacoes_total: total,
      });
    }
    if (!url.pathname.startsWith("/api/prospeccoes/"))
      return json(detalhe("a", "Exemplo"));
    const pedido = {
      metodo: init.method ?? "GET",
      caminho: url.pathname,
      corpo: init.body === undefined ? undefined : JSON.parse(`${init.body}`),
    };
    pedidos.push(pedido);
    return pedido.metodo === "GET" ? ler(pedido) : gravar(pedido);
  });
  return {
    pedidos,
    posts: () => pedidos.filter((p) => p.metodo === "POST"),
    dossies: () => dossies,
  };
}

async function abrir({ strict = false } = {}) {
  renderComRota(<Empresa />, {
    rota: "/empresas/a",
    caminho: "/empresas/:id",
    strict,
  });
  return within(
    await screen.findByRole(
      "region",
      { name: "Atualizar ou reanalisar" },
      { timeout: 5000 },
    ),
  );
}

const botao = (name: string | RegExp) => screen.getByRole("button", { name });
const confirmacao = (name: string) =>
  within(screen.getByRole("region", { name }));

const ACOES = [
  {
    abrirPor: "Atualizar",
    titulo: "Atualizar uma investigação",
    confirmar: "Confirmar atualização",
  },
  {
    abrirPor: "Reanalisar",
    titulo: "Reanalisar uma prospecção",
    confirmar: "Confirmar reanálise",
  },
];

/** Abre a confirmação e espera o limite chegar. */
async function abrirConfirmacao({ abrirPor, confirmar }: (typeof ACOES)[0]) {
  await abrir();
  await userEvent.click(botao(abrirPor));
  return screen.findByRole("button", { name: confirmar });
}

const [ATUALIZAR, REANALISAR] = ACOES as [(typeof ACOES)[0], (typeof ACOES)[0]];

describe("quando não há o que pedir", () => {
  it.each([
    ["sem investigação", [], 0, /ainda não tem investigação/],
    [
      "só com migrada",
      [
        investigacao(1, {
          tipo: "migrada",
          original_id: null,
          prospecting_run_id: null,
        }),
      ],
      1,
      /só tem investigações migradas/,
    ],
    [
      "só com avulsa",
      [
        investigacao(1, {
          tipo: "avulsa",
          original_id: null,
          prospecting_run_id: null,
        }),
      ],
      1,
      /Nenhuma das investigações listadas veio de uma prospecção/,
    ],
    [
      "com migradas e outras mais antigas, fora da lista",
      [
        investigacao(1, {
          tipo: "migrada",
          original_id: null,
          prospecting_run_id: null,
        }),
      ],
      21,
      /Nenhuma das investigações listadas veio de uma prospecção/,
    ],
  ])("%s: nenhum botão, e diz o motivo", async (_, lista, total, motivo) => {
    const servidor = servir({ investigacoes: lista, total });
    const r = await abrir();
    expect(r.getByText(motivo)).toBeInTheDocument();
    expect(r.queryByRole("button")).not.toBeInTheDocument();
    expect(servidor.pedidos).toEqual([]);
  });

  it("com a leitura de sites desligada, os dois botões dizem por que não valem", async () => {
    const servidor = servir({
      ler: () => json(orcamento({ leitura_ativa: false })),
    });
    await abrir();
    for (const nome of ["Atualizar", "Reanalisar"]) {
      await waitFor(() =>
        expect(botao(nome)).toHaveAttribute("aria-disabled", "true"),
      );
      expect(botao(nome)).toHaveAccessibleDescription(
        /A leitura de sites está desligada nesta instalação/,
      );
      await userEvent.click(botao(nome));
    }
    for (const { titulo } of ACOES)
      expect(
        screen.queryByRole("region", { name: titulo }),
      ).not.toBeInTheDocument();
    expect(servidor.posts()).toEqual([]);
  });

  it("sem investigação original, só o Atualizar fica indisponível", async () => {
    servir({ investigacoes: [investigacao(1, { original_id: null })] });
    await abrir();
    expect(botao("Atualizar")).toHaveAttribute("aria-disabled", "true");
    expect(botao("Atualizar")).toHaveAccessibleDescription(
      /Nenhuma investigação desta empresa pode ser atualizada/,
    );
    expect(botao("Reanalisar")).not.toHaveAttribute("aria-disabled");
  });
});

describe("Atualizar", () => {
  it("diz investigação, data e limites antes, envia o confirmado e mostra o caminho", async () => {
    const servidor = servir();
    const confirmar = await abrirConfirmacao(ATUALIZAR);
    const r = confirmacao(ATUALIZAR.titulo);
    expect(r.getByRole("heading", { name: ATUALIZAR.titulo })).toHaveFocus();
    expect(r.getByText("Investigação 1 · 01/12/2026")).toBeInTheDocument();
    expect(r.getByText(/Usa a rede/)).toBeInTheDocument();
    for (const limite of [
      "Ações: até 10",
      "Dados: até 2 MB",
      "Tokens de IA: até 1.000",
    ])
      expect(r.getByText(limite)).toBeInTheDocument();
    expect(servidor.posts()).toEqual([]);
    // Antes do pedido o dossiê não aponta para a investigação.
    expect(document.querySelector('a[href*="investigacao"]')).toBeNull();

    await userEvent.click(confirmar);
    const link = await r.findByRole("link", {
      name: "Acompanhar a atualização",
    });
    expect(link).toHaveAttribute(
      "href",
      "/prospectar/prosp-a/investigacao/atu-nova",
    );
    expect(link).toHaveFocus();
    expect(r.getByRole("status")).toHaveTextContent("Atualização pedida.");
    expect(servidor.posts()).toEqual([
      {
        metodo: "POST",
        caminho: "/api/prospeccoes/prosp-a/atualizacao",
        corpo: {
          investigation_run_id: "inv-1",
          confirmacao_orcamento: {
            acoes: 10,
            bytes: 2 * MIB,
            tokens: 1000,
          },
        },
      },
    ]);
  });

  it("com uma atualização já aberta, diz isso e não que pediu outra", async () => {
    servir({
      gravar: () =>
        json({ investigation_run_id: "atu-aberta", criada: false }, 200),
    });
    await userEvent.click(await abrirConfirmacao(ATUALIZAR));
    const r = confirmacao(ATUALIZAR.titulo);
    expect(
      await r.findByText("Já há uma atualização aberta com estes limites."),
    ).toBeInTheDocument();
    expect(r.queryByText("Atualização pedida.")).not.toBeInTheDocument();
  });
});

describe("Reanalisar", () => {
  it("diz que vale para a prospecção inteira, sem rede, e depois oferece recarregar", async () => {
    const servidor = servir();
    const confirmar = await abrirConfirmacao(REANALISAR);
    const r = confirmacao(REANALISAR.titulo);
    expect(
      r.getByText(
        "Vale para a prospecção inteira: 4 empresas, não só esta. Não usa a rede.",
      ),
    ).toBeInTheDocument();
    expect(r.getByText("Tokens de IA: até 4.000")).toBeInTheDocument();
    await userEvent.click(confirmar);
    const recarregar = await r.findByRole("button", {
      name: "Carregar o dossiê de novo",
    });
    expect(recarregar).toHaveFocus();
    expect(r.getByRole("status")).toHaveTextContent("Reanálise pedida.");
    expect(servidor.posts()).toEqual([
      {
        metodo: "POST",
        caminho: "/api/prospeccoes/prosp-a/reanalise",
        corpo: { confirmacao_orcamento: { tokens: 4000 } },
      },
    ]);
    expect(servidor.dossies()).toBe(1);
    await userEvent.click(recarregar);
    await waitFor(() => expect(servidor.dossies()).toBe(2));
    expect(botao("Reanalisar")).toHaveFocus();
    expect(
      screen.queryByRole("region", { name: REANALISAR.titulo }),
    ).not.toBeInTheDocument();
  });

  it.each([
    [
      "sem o que reanalisar",
      { criada: false, execucoes: [] },
      "Nada a reanalisar.",
    ],
    [
      "com uma já em andamento",
      { criada: false, execucoes: [{ investigation_run_id: "inv-1" }] },
      "Já em andamento.",
    ],
  ])("%s, diz isso", async (_, corpo, frase) => {
    servir({ gravar: () => json(corpo) });
    await userEvent.click(await abrirConfirmacao(REANALISAR));
    expect(
      await confirmacao(REANALISAR.titulo).findByText(frase),
    ).toBeInTheDocument();
  });
});

const semRede = () => Promise.reject(new TypeError("sem rede"));
const erro = (status: number, codigo: string) => () =>
  recusa(status, codigo, "texto do servidor");

describe("erro do pedido", () => {
  const casos: [string, (typeof ACOES)[0], () => unknown, RegExp][] = [
    [
      "404 na atualização",
      ATUALIZAR,
      erro(404, "investigacao_inexistente"),
      /Esta investigação não existe mais/,
    ],
    [
      "409",
      ATUALIZAR,
      erro(409, "conflito_atualizacao"),
      /há outra atualização aberta com outros limites/,
    ],
    [
      "422 de limite",
      ATUALIZAR,
      erro(422, "orcamento_invalido"),
      /O limite não foi aceito/,
    ],
    [
      "422 de corpo",
      ATUALIZAR,
      erro(422, "corpo_invalido"),
      /O pedido não foi aceito/,
    ],
    [
      "503",
      ATUALIZAR,
      erro(503, "investigacao_indisponivel"),
      /não está disponível nesta instalação/,
    ],
    [
      "código desconhecido",
      ATUALIZAR,
      erro(500, "outro"),
      /um jeito que esta tela não conhece/,
    ],
    [
      "queda de rede na atualização",
      ATUALIZAR,
      semRede,
      /Não sabemos se o pedido chegou/,
    ],
    [
      "404 na reanálise",
      REANALISAR,
      erro(404, "prospeccao_inexistente"),
      /Esta prospecção não existe/,
    ],
    [
      "503 na reanálise",
      REANALISAR,
      erro(503, "investigacao_indisponivel"),
      /não está disponível nesta instalação/,
    ],
    [
      "422 na reanálise",
      REANALISAR,
      erro(422, "orcamento_invalido"),
      /O limite não foi aceito/,
    ],
    [
      "resposta sem as execuções",
      REANALISAR,
      () => json({ criada: true }),
      /um jeito que esta tela não conhece/,
    ],
    [
      "queda de rede na reanálise",
      REANALISAR,
      semRede,
      /Não sabemos se o pedido chegou/,
    ],
  ];
  it.each(casos)(
    "%s: texto próprio, e dá para tentar de novo",
    async (_, acao, gravar, frase) => {
      const servidor = servir({ gravar: gravar as () => Response });
      await userEvent.click(await abrirConfirmacao(acao));
      const r = confirmacao(acao.titulo);
      expect(await r.findByRole("alert")).toHaveTextContent(frase);
      expect(r.queryByText("texto do servidor")).not.toBeInTheDocument();
      await userEvent.click(r.getByRole("button", { name: acao.confirmar }));
      await waitFor(() => expect(servidor.posts()).toHaveLength(2));
    },
  );
});

describe("um pedido por confirmação", () => {
  it.each(ACOES)("$abrirPor: duplo clique pede uma vez", async (acao) => {
    const servidor = servir();
    await userEvent.dblClick(await abrirConfirmacao(acao));
    await confirmacao(acao.titulo).findByRole("button", { name: "Fechar" });
    expect(servidor.posts()).toHaveLength(1);
  });

  it.each(ACOES)(
    "$abrirPor: duplo clique recusado também pede uma vez",
    async (acao) => {
      const servidor = servir({
        gravar: erro(503, "investigacao_indisponivel"),
      });
      await userEvent.dblClick(await abrirConfirmacao(acao));
      await confirmacao(acao.titulo).findByRole("alert");
      expect(servidor.posts()).toHaveLength(1);
    },
  );

  it.each(ACOES)(
    "$abrirPor: Enter segurado não repete o clique",
    async (acao) => {
      servir();
      const confirmar = await abrirConfirmacao(acao);
      expect(fireEvent.keyDown(confirmar, { key: "Enter", repeat: true })).toBe(
        false,
      );
    },
  );

  it.each(ACOES)(
    "$abrirPor: cancelar não pede nada e devolve o foco",
    async (acao) => {
      const servidor = servir();
      await abrirConfirmacao(acao);
      await userEvent.click(botao("Cancelar"));
      expect(
        screen.queryByRole("region", { name: acao.titulo }),
      ).not.toBeInTheDocument();
      expect(botao(acao.abrirPor)).toHaveFocus();
      expect(servidor.posts()).toEqual([]);
    },
  );
});

describe("limite conferido antes de enviar", () => {
  it("se a conferência falha, nada é pedido; depois que volta, pede", async () => {
    let resposta = () => json(orcamento());
    const servidor = servir({ ler: () => resposta() });
    const confirmar = await abrirConfirmacao(ATUALIZAR);
    resposta = erro(500, "outro");
    await userEvent.click(confirmar);
    const r = confirmacao(ATUALIZAR.titulo);
    expect(await r.findByRole("alert")).toHaveTextContent(/nada foi pedido/);
    expect(servidor.posts()).toEqual([]);
    resposta = () => json(orcamento());
    await userEvent.click(confirmar);
    await r.findByText("Atualização pedida.");
    expect(servidor.posts()).toHaveLength(1);
  });

  it("se o limite mudou, mostra o novo e pede outra confirmação", async () => {
    let resposta = () => json(orcamento());
    const servidor = servir({ ler: () => resposta() });
    const confirmar = await abrirConfirmacao(ATUALIZAR);
    resposta = () => json(orcamento({ candidatos: 8 }));
    await userEvent.click(confirmar);
    const r = confirmacao(ATUALIZAR.titulo);
    expect(await r.findByRole("alert")).toHaveTextContent(/O limite mudou/);
    expect(r.getByText("Ações: até 5")).toBeInTheDocument();
    expect(servidor.posts()).toEqual([]);
    await userEvent.click(confirmar);
    await r.findByText("Atualização pedida.");
    expect(servidor.posts()[0]?.corpo).toMatchObject({
      confirmacao_orcamento: { acoes: 5, bytes: MIB, tokens: 500 },
    });
  });

  it("se a leitura de sites foi desligada, nada é pedido e o botão sai", async () => {
    let resposta = () => json(orcamento());
    const servidor = servir({ ler: () => resposta() });
    const confirmar = await abrirConfirmacao(REANALISAR);
    resposta = () => json(orcamento({ leitura_ativa: false }));
    await userEvent.click(confirmar);
    const r = confirmacao(REANALISAR.titulo);
    expect(
      await r.findByText(/A leitura de sites está desligada/),
    ).toBeInTheDocument();
    expect(confirmar).not.toBeInTheDocument();
    expect(r.getByRole("heading", { name: REANALISAR.titulo })).toHaveFocus();
    expect(servidor.posts()).toEqual([]);
  });

  it("se os números somem no clique, tentar de novo lê outra vez", async () => {
    let resposta = () => json(orcamento());
    const servidor = servir({ ler: () => resposta() });
    const confirmar = await abrirConfirmacao(ATUALIZAR);
    resposta = () => json(orcamento({ sugestao: null }));
    await userEvent.click(confirmar);
    const r = confirmacao(ATUALIZAR.titulo);
    await r.findByText(/Não deu para calcular o limite/);
    resposta = () => json(orcamento({ candidatos: 8 }));
    await userEvent.click(r.getByRole("button", { name: "Tentar de novo" }));
    expect(await r.findByText("Ações: até 5")).toBeInTheDocument();
    expect(servidor.posts()).toEqual([]);
  });

  it("sem limite na primeira leitura, avisa e deixa tentar de novo", async () => {
    let resposta = erro(500, "outro");
    servir({ ler: () => resposta() });
    await abrir();
    // Sem a leitura, a tela não sabe se está desligada: o botão segue valendo.
    await userEvent.click(botao("Atualizar"));
    const r = confirmacao(ATUALIZAR.titulo);
    expect(await r.findByRole("alert")).toHaveTextContent(
      /um jeito que esta tela não conhece/,
    );
    expect(
      r.queryByRole("button", { name: ATUALIZAR.confirmar }),
    ).not.toBeInTheDocument();
    resposta = () => json(orcamento());
    await userEvent.click(r.getByRole("button", { name: "Tentar de novo" }));
    expect(
      await r.findByRole("button", { name: ATUALIZAR.confirmar }),
    ).toBeInTheDocument();
    expect(r.getByRole("heading", { name: ATUALIZAR.titulo })).toHaveFocus();
  });

  it.each([
    ["sem o número de empresas", { candidatos: null }],
    ["sem sugestão", { sugestao: null }],
    ["com menos ações que empresas", { candidatos: 41 }],
  ])("%s, não há o que confirmar", async (_, mudancas) => {
    servir({ ler: () => json(orcamento(mudancas)) });
    await abrir();
    await userEvent.click(botao("Atualizar"));
    const r = confirmacao(ATUALIZAR.titulo);
    expect(
      await r.findByText(/Não deu para calcular o limite/),
    ).toBeInTheDocument();
    expect(
      r.queryByRole("button", { name: ATUALIZAR.confirmar }),
    ).not.toBeInTheDocument();
  });
});

describe("várias prospecções", () => {
  const porProspeccao = ({ caminho }: Pedido) =>
    json(
      caminho.includes("prosp-b")
        ? orcamento({
            candidatos: 2,
            sugestao: { acoes: 10, bytes: 2 * MIB, tokens: 200 },
          })
        : orcamento(),
    );

  it("Atualizar lista uma por original, a mais nova marcada, com o limite de cada", async () => {
    const servidor = servir({
      investigacoes: DUAS_PROSPECCOES,
      ler: porProspeccao,
    });
    await abrirConfirmacao(ATUALIZAR);
    const r = confirmacao(ATUALIZAR.titulo);
    expect(
      r.getAllByRole("radio").map((o) => o.closest("label")?.textContent),
    ).toEqual([
      "Investigação 3 · 03/12/2026 (mais recente)",
      "Investigação 1 · 01/12/2026",
    ]);
    expect(r.getByText("Ações: até 5")).toBeInTheDocument();
    await userEvent.click(r.getByRole("radio", { name: /Investigação 1/ }));
    expect(await r.findByText("Ações: até 10")).toBeInTheDocument();
    await userEvent.click(botao(ATUALIZAR.confirmar));
    await r.findByText("Atualização pedida.");
    expect(servidor.posts()).toMatchObject([
      {
        caminho: "/api/prospeccoes/prosp-a/atualizacao",
        corpo: { investigation_run_id: "inv-1" },
      },
    ]);
  });

  it("Reanalisar lista uma por prospecção e envia só a escolhida", async () => {
    const servidor = servir({
      investigacoes: DUAS_PROSPECCOES,
      ler: porProspeccao,
    });
    await abrirConfirmacao(REANALISAR);
    const r = confirmacao(REANALISAR.titulo);
    expect(
      r.getAllByRole("radio").map((o) => o.closest("label")?.textContent),
    ).toEqual([
      "Prospecção da Investigação 3 · 03/12/2026 (mais recente)",
      "Prospecção da Investigação 2 · 02/12/2026",
    ]);
    expect(r.getByText(/2 empresas/)).toBeInTheDocument();
    await userEvent.click(r.getByRole("radio", { name: /Investigação 2/ }));
    expect(await r.findByText(/4 empresas/)).toBeInTheDocument();
    await userEvent.click(botao(REANALISAR.confirmar));
    await r.findByText("Reanálise pedida.");
    expect(servidor.posts()).toMatchObject([
      { caminho: "/api/prospeccoes/prosp-a/reanalise" },
    ]);
  });

  it("enquanto o limite da escolhida não chega, não mostra o da outra", async () => {
    servir({
      investigacoes: DUAS_PROSPECCOES,
      ler: ({ caminho }) =>
        caminho.includes("prosp-b")
          ? json(orcamento())
          : new Promise<Response>(() => {}),
    });
    await abrirConfirmacao(ATUALIZAR);
    const r = confirmacao(ATUALIZAR.titulo);
    await userEvent.click(r.getByRole("radio", { name: /Investigação 1/ }));
    expect(r.queryByText(/Ações: até/)).not.toBeInTheDocument();
    expect(
      r.queryByRole("button", { name: ATUALIZAR.confirmar }),
    ).not.toBeInTheDocument();
    expect(r.getByText("Lendo o limite…")).toBeInTheDocument();
  });
});

describe("resposta que a tela não reconhece (issue 537)", () => {
  const DESCONHECIDA =
    "O servidor respondeu de um jeito que esta tela não conhece.";
  // A reanálise não aparece na linha do tempo: quem a mostra é a data da análise.
  const ONDE_CONFERIR = [
    [ATUALIZAR, "Confira a linha do tempo antes de pedir de novo."],
    [
      REANALISAR,
      "Recarregue a página e veja a data da análise antes de pedir de novo.",
    ],
  ] as const;
  const RESPOSTAS = [
    ["código de erro novo", erro(500, "outro")],
    ["sucesso sem os dados", () => json({ criada: true })],
    ["outro status de sucesso", () => json({}, 202)],
    ["corpo que não é JSON", () => new Response("<html>", { status: 200 })],
  ] as const;

  it.each(
    ONDE_CONFERIR.flatMap(([acao, onde]) =>
      RESPOSTAS.map(
        ([caso, gravar]) => [acao.abrirPor, caso, acao, gravar, onde] as const,
      ),
    ),
  )("%s, %s: diz onde conferir", async (_, __, acao, gravar, onde) => {
    servir({ gravar });
    await userEvent.click(await abrirConfirmacao(acao));
    const alerta = await confirmacao(acao.titulo).findByRole("alert");
    expect(alerta.textContent).toBe(`${DESCONHECIDA} ${onde}`);
  });
});

describe("a leitura de sites aparece desligada com a confirmação aberta (issue 537)", () => {
  /** Prende a leitura que a tela fez ao abrir o dossiê; as seguintes chegam ligadas. */
  async function comALeituraPresa() {
    const presas: ((resposta: Response) => void)[] = [];
    let prender = true;
    const servidor = servir({
      ler: () =>
        prender
          ? new Promise<Response>((chegar) => presas.push(chegar))
          : json(orcamento()),
    });
    // Como em `main.tsx`: o StrictMode monta os efeitos duas vezes.
    await abrir({ strict: true });
    await waitFor(() => expect(presas.length).toBeGreaterThan(0));
    prender = false;
    const desligar = async () => {
      for (const chegar of presas)
        chegar(json(orcamento({ leitura_ativa: false })));
      for (const nome of ["Atualizar", "Reanalisar"])
        await waitFor(() =>
          expect(botao(nome)).toHaveAttribute("aria-disabled", "true"),
        );
    };
    return { servidor, desligar };
  }

  async function abrirNaTela({
    abrirPor,
    confirmar,
    titulo,
  }: (typeof ACOES)[0]) {
    await userEvent.click(botao(abrirPor));
    await screen.findByRole("button", { name: confirmar });
    expect(screen.getByRole("heading", { name: titulo })).toHaveFocus();
  }

  const semConfirmacao = ({ titulo }: (typeof ACOES)[0]) =>
    expect(
      screen.queryByRole("region", { name: titulo }),
    ).not.toBeInTheDocument();

  it.each(ACOES)(
    "$abrirPor: a confirmação fecha e o foco fica no botão da ação",
    async (acao) => {
      const { servidor, desligar } = await comALeituraPresa();
      await abrirNaTela(acao);
      await desligar();
      semConfirmacao(acao);
      expect(botao(acao.abrirPor)).toHaveFocus();
      expect(botao(acao.abrirPor)).toHaveAttribute("aria-expanded", "false");
      expect(servidor.posts()).toEqual([]);
    },
  );

  it("com as duas abertas, as duas fecham e o foco volta à que o tinha", async () => {
    const { desligar } = await comALeituraPresa();
    await abrirNaTela(ATUALIZAR);
    await abrirNaTela(REANALISAR);
    await desligar();
    for (const acao of ACOES) semConfirmacao(acao);
    expect(botao("Reanalisar")).toHaveFocus();
  });

  it("quem já levou o foco para outro controle fica onde está", async () => {
    const { desligar } = await comALeituraPresa();
    await abrirNaTela(ATUALIZAR);
    botao("Reanalisar").focus();
    await desligar();
    semConfirmacao(ATUALIZAR);
    expect(botao("Reanalisar")).toHaveFocus();
  });

  it("quem já soltou o foco da confirmação não é puxado de volta", async () => {
    const { desligar } = await comALeituraPresa();
    await abrirNaTela(ATUALIZAR);
    (document.activeElement as HTMLElement).blur();
    await desligar();
    semConfirmacao(ATUALIZAR);
    expect(document.body).toHaveFocus();
  });

  it("fechada assim, a confirmação não reabre quando a leitura volta", async () => {
    servir();
    const dossie = {
      ...DOSSIE_VAZIO,
      investigacoes: [investigacao(1)],
      investigacoes_total: 1,
    };
    const tela = (leitura: boolean | null) => (
      <MemoryRouter>
        <Acoes dossie={dossie} leitura={leitura} reler={() => {}} />
      </MemoryRouter>
    );
    const { rerender } = render(tela(null));
    await userEvent.click(botao("Reanalisar"));
    await screen.findByRole("button", { name: REANALISAR.confirmar });
    rerender(tela(false));
    semConfirmacao(REANALISAR);
    rerender(tela(true));
    expect(botao("Reanalisar")).not.toHaveAttribute("aria-disabled");
    expect(botao("Reanalisar")).toHaveAttribute("aria-expanded", "false");
    semConfirmacao(REANALISAR);
    await userEvent.click(botao("Reanalisar"));
    expect(
      await screen.findByRole("region", { name: REANALISAR.titulo }),
    ).toBeInTheDocument();
  });
});
