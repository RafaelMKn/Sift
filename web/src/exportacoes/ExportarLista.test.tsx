// Da lista ao CSV: finalidade, prévia, confirmação e resultado (issues 332 e 514).
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { waitFor } from "@testing-library/react";
import { Link } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import Lista from "../pages/Lista";
import { json, recusa } from "../test/empresas";
import { adiavel } from "../test/execucoes";
import {
  assinaturaDe,
  bytes,
  CSV,
  espiarDownloads,
  fora,
  item,
  previa,
  resultado,
  resumo,
} from "../test/exportacoes";
import { envios, lead, lista, paginaDe, servirListas } from "../test/listas";
import { renderComRota, screen, userEvent, within } from "../test/render";
import ExportarLista from "./ExportarLista";
import { RECUSAS } from "./fonte";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const AURORA = item("c1", "Padaria Sintética Aurora", {
  campos_omitidos: [{ campo: "telefone", motivo: "fonte_restrita" }],
});
const BRISA = fora("c2", "Mercado Sintético Brisa", "bloqueado");
const PREVIA = "POST /api/exportacoes/previa";
const GERAR = "POST /api/exportacoes";

const { components } = JSON.parse(
  readFileSync(resolve("..", "docs", "api", "openapi.json"), "utf8"),
);
/** Os modelos de pedido recusam campo a mais: as chaves têm de ser exatamente estas. */
const camposDe = (modelo: string) =>
  Object.keys(components.schemas[modelo].properties).sort();
const chaves = (o: unknown) => Object.keys(o as object).sort();

function abrir(
  rotas: Parameters<typeof servirListas>[0] = {},
  itens = [AURORA, BRISA],
) {
  const pedidos = servirListas({
    [PREVIA]: () => json(previa(itens)),
    [GERAR]: () => json(resultado()),
    ...rotas,
  });
  const user = userEvent.setup();
  renderComRota(<ExportarLista />, {
    rota: "/listas/l1/exportar",
    caminho: "/listas/:id/exportar",
  });
  return { pedidos, user };
}

const gerar = () => screen.getByRole("button", { name: "Gerar CSV" });
const dialogo = () => screen.getByRole("dialog");
const confirmar = () =>
  within(dialogo()).getByRole("button", { name: "Gerar e baixar" });
const marcar = () =>
  within(dialogo()).getByRole("checkbox", { name: /como entregues/ });

async function pedirArquivo(rotas = {}, itens = [AURORA, BRISA]) {
  const aberto = abrir(rotas, itens);
  await aberto.user.click(
    await screen.findByRole("radio", { name: "Prospecção comercial" }),
  );
  await aberto.user.click(gerar());
  return aberto;
}

describe("prévia", () => {
  it("mostra colunas, quem entra, quem fica fora e o que foi omitido", async () => {
    const { pedidos } = abrir();
    const regiao = await screen.findByRole("region", { name: "Prévia" });

    expect(regiao).toHaveTextContent("1 campo omitido na lista");
    expect(regiao).toHaveTextContent("Telefones");
    expect(regiao).toHaveTextContent("Entram no arquivo (1)");
    expect(regiao).toHaveTextContent("Ficam fora (1)");
    expect(regiao).toHaveTextContent("Empresa, unidade ou contato bloqueado");
    expect(regiao).toHaveTextContent(
      "Fica fora: Telefone (a fonte é restrita)",
    );
    const pedido = envios(pedidos, "/api/exportacoes/previa")[0]?.corpo;
    expect(pedido).toEqual({ list_id: "l1", leads: null });
    expect(chaves(pedido)).toEqual(camposDe("PedidoDePrevia"));
  });

  it("campos omitidos, com os nomes do servidor: em português e uma linha por motivo", async () => {
    const omitido = (campo: string, motivo: string) => ({ campo, motivo });
    abrir({}, [
      item("c1", "Padaria Sintética Aurora", {
        campos_omitidos: [
          omitido("telefone", "fonte_restrita"),
          omitido("telefone", "fonte_restrita"),
        ],
      }),
      item("c2", "Mercado Sintético Brisa", {
        campos_omitidos: [
          omitido("telefone", "desatualizado"),
          omitido("email", "desatualizado"),
          omitido("email", "sem_origem_confirmada"),
        ],
      }),
    ]);
    const regiao = await screen.findByRole("region", { name: "Prévia" });

    expect(
      within(regiao)
        .getAllByText(/^Ficam? fora(:| \d)/)
        .map((linha) => linha.textContent),
    ).toEqual([
      "Ficam fora 2 campos: Telefone (a fonte é restrita)",
      "Ficam fora 2 campos: Telefone e E-mail (informação desatualizada)",
      "Fica fora: E-mail (sem origem confirmada)",
    ]);
    expect(regiao).toHaveTextContent("5 campos omitidos na lista");
  });

  it("a coluna atribuicao aparece como Crédito das fontes", async () => {
    const comAtribuicao = item("c1", "Padaria Sintética Aurora", {
      celulas: { atribuicao: "Fonte sintética" },
    });
    abrir({
      [PREVIA]: () =>
        json({ ...previa([comAtribuicao]), colunas: ["atribuicao"] }),
    });
    const regiao = await screen.findByRole("region", { name: "Prévia" });

    // Uma vez nas colunas do arquivo, outra no que vai no arquivo.
    expect(within(regiao).getAllByText("Crédito das fontes")).toHaveLength(2);
    expect(regiao).not.toHaveTextContent("atribuicao");
  });

  it("ninguém pode sair: diz por quê e não gera", async () => {
    const { user } = abrir({}, [BRISA]);
    await user.click(
      await screen.findByRole("radio", { name: "Revisão interna" }),
    );

    expect(screen.getByRole("status")).toHaveTextContent(
      "Nenhum Lead desta lista pode sair agora.",
    );
    await user.click(gerar());
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  const PESQUISA = "GET /api/listas/l1/pesquisa";
  // A resposta real do servidor para uma lista vazia; o código também cobre outras recusas.
  const recusada = () =>
    recusa(422, "pedido_invalido", "Não há Lead para exportar.");
  const comLeads = () =>
    json(paginaDe([lead("c1", "Padaria Sintética Aurora")]));
  const SEM_LEADS = "Esta lista não tem Leads para exportar.";

  it("lista sem Lead: o servidor recusa a prévia, e a tela diz que não há o que exportar", async () => {
    const { pedidos } = abrir({ [PREVIA]: recusada });

    expect(await screen.findByText(SEM_LEADS)).toBeVisible();
    expect(pedidos.map((p) => p.url.pathname)).toContain(
      "/api/listas/l1/pesquisa",
    );
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByRole("radio")).toBeNull();
    expect(screen.queryByRole("button", { name: "Gerar CSV" })).toBeNull();
  });

  it("prévia recusada numa lista com Leads é erro, e tentar de novo pede outra", async () => {
    let tentativas = 0;
    const { user } = abrir({
      [PESQUISA]: comLeads,
      [PREVIA]: () =>
        ++tentativas === 1 ? recusada() : json(previa([AURORA])),
    });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      RECUSAS.pedido_invalido as string,
    );
    expect(screen.queryByText(SEM_LEADS)).toBeNull();
    expect(screen.queryByRole("radio")).toBeNull();

    await user.click(screen.getByRole("button", { name: "Tentar de novo" }));
    expect(await screen.findByRole("region", { name: "Prévia" })).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("outra recusa da prévia não vira lista vazia, mesmo sem Lead", async () => {
    abrir({
      [PREVIA]: () => recusa(503, "banco_ocupado", "Banco ocupado."),
    });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      RECUSAS.banco_ocupado as string,
    );
    expect(screen.queryByText(SEM_LEADS)).toBeNull();
  });

  it("se os Leads da lista não puderem ser lidos, é erro e não lista vazia", async () => {
    abrir({
      [PREVIA]: recusada,
      [PESQUISA]: () => recusa(500, "falha_interna", "Falha ao ler a lista."),
    });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Falha ao ler a lista.",
    );
    expect(screen.queryByText(SEM_LEADS)).toBeNull();
    expect(
      screen.getByRole("button", { name: "Tentar de novo" }),
    ).toBeVisible();
  });

  it("a finalidade escolhida não passa de uma lista para outra", async () => {
    servirListas({
      [PREVIA]: () => json(previa([AURORA])),
      "GET /api/listas/l2": () => json(lista("l2", "Lista Beta")),
    });
    const user = userEvent.setup();
    renderComRota(
      <>
        <Link to="/listas/l2/exportar">outra lista</Link>
        <ExportarLista />
      </>,
      { rota: "/listas/l1/exportar", caminho: "/listas/:id/exportar" },
    );
    const opcao = () =>
      screen.findByRole("radio", { name: "Prospecção comercial" });
    await user.click(await opcao());

    await user.click(screen.getByRole("link", { name: "outra lista" }));

    expect(await opcao()).not.toBeChecked();
  });

  it("sem finalidade escolhida, não abre a confirmação", async () => {
    const { user } = abrir();
    await screen.findByRole("region", { name: "Prévia" });

    expect(gerar()).toHaveAttribute("aria-disabled", "true");
    await user.click(gerar());
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("falha tem mensagem e nova tentativa, sem perder o foco", async () => {
    let resposta = () => recusa(503, "exportacoes_indisponiveis", "x");
    const { user } = abrir({ [PREVIA]: () => resposta() });
    expect(await screen.findByRole("alert")).toHaveTextContent(
      RECUSAS.exportacoes_indisponiveis as string,
    );

    resposta = () => json(previa([AURORA]));
    await user.click(screen.getByRole("button", { name: "Tentar de novo" }));
    await screen.findByRole("region", { name: "Prévia" });
    expect(document.body).not.toHaveFocus();
  });

  it.each([
    ["Lead incluído sem assinatura", { assinatura: null }],
    ["Lead sem a empresa, que o contrato sempre traz", { empresa: null }],
  ])("%s é formato inesperado", async (_caso, falta) => {
    abrir({}, [item("c1", "Lead sintético", falta)]);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "formato inesperado",
    );
  });

  it("enquanto a prévia é relida, não há o que gerar", async () => {
    const segunda = adiavel<Response>();
    let vez = 0;
    const { user } = abrir({
      [PREVIA]: () => (vez++ === 0 ? json(previa([AURORA])) : segunda.promessa),
    });
    await user.click(
      await screen.findByRole("button", { name: "Atualizar prévia" }),
    );

    expect(screen.queryByRole("button", { name: "Gerar CSV" })).toBeNull();
    expect(
      screen.getByRole("heading", { name: "Exportar lista" }),
    ).toHaveFocus();
    segunda.resolver(json(previa([AURORA])));
    await screen.findByRole("button", { name: "Gerar CSV" });
  });
});

describe("espera longa e banco ocupado", () => {
  it("prévia demorada: diz que está em andamento e pede uma vez só", async () => {
    const segunda = adiavel<Response>();
    let vez = 0;
    const { pedidos, user } = abrir({
      [PREVIA]: () => (vez++ === 0 ? json(previa([AURORA])) : segunda.promessa),
    });
    const atualizar = await screen.findByRole("button", {
      name: "Atualizar prévia",
    });
    await user.click(atualizar);
    await user.click(atualizar);

    expect(screen.getByRole("status")).toHaveTextContent("Conferindo os Leads");
    expect(envios(pedidos, "/api/exportacoes/previa")).toHaveLength(2);
    segunda.resolver(json(previa([AURORA])));
    await screen.findByRole("region", { name: "Prévia" });
  });

  it("banco ocupado na prévia: tentar de novo mantém a finalidade", async () => {
    let ocupado = false;
    const { user } = abrir({
      [PREVIA]: () =>
        ocupado ? recusa(503, "banco_ocupado", "x") : json(previa([AURORA])),
    });
    const opcao = () =>
      screen.findByRole("radio", { name: "Prospecção comercial" });
    await user.click(await opcao());
    ocupado = true;
    await user.click(screen.getByRole("button", { name: "Atualizar prévia" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("tente de novo");

    ocupado = false;
    await user.click(screen.getByRole("button", { name: "Tentar de novo" }));
    expect(await opcao()).toBeChecked();
  });

  it("banco ocupado ao gerar: a mesma escolha vale na nova tentativa", async () => {
    espiarDownloads();
    let vez = 0;
    const { pedidos, user } = await pedirArquivo({
      [GERAR]: () =>
        vez++ === 0 ? recusa(503, "banco_ocupado", "x") : json(resultado()),
    });
    await user.click(marcar());
    await user.click(confirmar());
    expect(await within(dialogo()).findByRole("alert")).toHaveTextContent(
      "tente de novo",
    );
    expect(marcar()).toBeChecked();

    await user.click(confirmar());
    await screen.findByRole("heading", { name: "Arquivo gerado" });
    const [primeiro, segundo] = envios(pedidos, "/api/exportacoes");
    expect(segundo?.corpo).toEqual(primeiro?.corpo);
  });
});

describe("geração", () => {
  it("pede confirmação, diz que não envia e não grava ao cancelar", async () => {
    const { pedidos, user } = await pedirArquivo();

    expect(dialogo()).toHaveTextContent("não é enviado a ninguém");
    expect(marcar()).not.toBeChecked();
    await user.click(marcar());
    await user.click(
      within(dialogo()).getByRole("button", { name: "Cancelar" }),
    );
    await user.click(gerar());

    expect(marcar()).not.toBeChecked();
    expect(envios(pedidos, "/api/exportacoes")).toHaveLength(0);
  });

  it("envia só os incluídos, baixa com o BOM e diz quem saiu e mudou", async () => {
    const baixados = espiarDownloads();
    const lead = {
      alvo_tipo: "company",
      alvo_id: "c1",
      oferta_id: "oferta-1",
    };
    const outro = { ...lead, alvo_id: "c3" };
    const { pedidos, user } = await pedirArquivo(
      {
        [GERAR]: () =>
          json(
            resultado({
              diferenca: {
                sairam: [{ ...outro, motivo: "nao_acionavel" }],
                mudaram: [lead],
              },
            }),
          ),
      },
      [
        AURORA,
        BRISA,
        // Vale a oferta da lista aberta, não a que o item trouxer.
        item("c3", "Açougue Sintético Cedro", { oferta_id: "oferta-antiga" }),
      ],
    );
    await user.click(confirmar());

    const titulo = await screen.findByRole("heading", {
      name: "Arquivo gerado",
    });
    await waitFor(() => expect(titulo).toHaveFocus());
    const secao = screen.getByRole("region", { name: "Arquivo gerado" });
    expect(secao).toHaveTextContent("Saíram (1)");
    expect(secao).toHaveTextContent("Açougue Sintético Cedro");
    expect(secao).toHaveTextContent("Mudaram (1)");
    expect(secao).toHaveTextContent("Padaria Sintética Aurora");
    const pedido = envios(pedidos, "/api/exportacoes")[0]?.corpo as {
      leads: unknown[];
    };
    expect(pedido).toEqual({
      list_id: "l1",
      finalidade: "prospeccao_comercial",
      confirmado: true,
      marcar_entregue: false,
      leads: [
        { ...lead, assinatura: assinaturaDe("c1") },
        { ...outro, assinatura: assinaturaDe("c3") },
      ],
    });
    expect(chaves(pedido)).toEqual(camposDe("PedidoDeExportacao"));
    expect(chaves(pedido.leads[0])).toEqual(camposDe("LeadConfirmado"));
    expect(baixados.map((b) => b.nome)).toEqual(["exportacao-x1.csv"]);
    const recebido = await bytes(baixados[0]?.blob as Blob);
    expect(recebido.slice(0, 3)).toEqual([0xef, 0xbb, 0xbf]);
    expect(recebido).toEqual(Array.from(new TextEncoder().encode(CSV)));
  });

  async function pedirMarcando(marcados: number, falha: string | null) {
    const baixados = espiarDownloads();
    const { pedidos, user } = await pedirArquivo({
      [GERAR]: () =>
        json(resultado({ entrega: { pedida: true, marcados, falha } })),
    });
    await user.click(marcar());
    await user.click(confirmar());
    await screen.findByRole("heading", { name: "Arquivo gerado" });
    expect(envios(pedidos, "/api/exportacoes")[0]?.corpo).toMatchObject({
      marcar_entregue: true,
    });
    return baixados;
  }

  it("marcação que deu certo: diz quantos e não avisa de falha", async () => {
    await pedirMarcando(1, null);

    expect(document.body).toHaveTextContent("Marcados como entregues: 1 Lead.");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(document.body).not.toHaveTextContent("Registrar entrega");
  });

  it.each([
    [
      "lead_bloqueado",
      "um dos Leads do arquivo está bloqueado ou não pôde ser conferido",
    ],
    ["banco_ocupado", "o Sift estava ocupado"],
    ["vinculo_ausente", "um dos Leads do arquivo já não está na lista"],
    ["lista_inexistente", "o Sift não encontrou a lista"],
    ["listas_falharam", "o Sift não conseguiu gravar a entrega"],
    ["codigo_novo", "codigo_novo"],
  ])(
    "marcação recusada (%s): há arquivo, ninguém marcado, dá para marcar pela lista",
    async (falha, motivo) => {
      const baixados = await pedirMarcando(0, falha);

      expect(screen.getByRole("alert")).toHaveTextContent(
        `O arquivo foi gerado, mas nenhum Lead foi marcado como entregue: ${motivo}. Dá para marcar pela lista, em “Registrar entrega”.`,
      );
      expect(document.body).not.toHaveTextContent("Marcados como entregues");
      expect(baixados).toHaveLength(1);
    },
  );

  it("arquivo nulo: diz que ninguém passou e não baixa nada", async () => {
    const baixados = espiarDownloads();
    const { user } = await pedirArquivo({
      [GERAR]: () => json(resultado({ arquivo: null })),
    });
    await user.click(confirmar());

    await screen.findByRole("heading", { name: "Nenhum arquivo foi gerado" });
    expect(document.body).toHaveTextContent("Nenhum Lead passou");
    expect(baixados).toHaveLength(0);
  });

  it("diz quantos Leads foram no arquivo", async () => {
    espiarDownloads();
    const { user } = await pedirArquivo({
      [GERAR]: () => json(resultado({ exportacao: resumo({ incluidos: 2 }) })),
    });
    await user.click(confirmar());

    expect(
      await screen.findByRole("region", { name: "Arquivo gerado" }),
    ).toHaveTextContent(
      "exportacao-x1.csv foi baixado com 2 Leads. Ele não foi enviado a ninguém.",
    );
  });

  it.each([
    ["marcação sem falha", null, "Nenhum Lead foi marcado como entregue."],
    [
      "marcação recusada",
      "banco_ocupado",
      "Nenhum Lead foi marcado como entregue: o Sift estava ocupado.",
    ],
  ])(
    "ninguém passou, %s: diz que ninguém foi marcado, sem contar zero",
    async (_caso, falha, frase) => {
      const { user } = await pedirArquivo({
        [GERAR]: () =>
          json(
            resultado({
              arquivo: null,
              entrega: { pedida: true, marcados: 0, falha },
            }),
          ),
      });
      await user.click(marcar());
      await user.click(confirmar());

      const secao = await screen.findByRole("region", {
        name: "Nenhum arquivo foi gerado",
      });
      expect(secao).toHaveTextContent(frase);
      expect(secao).not.toHaveTextContent("0 Leads");
      expect(secao).not.toHaveTextContent("O arquivo foi gerado");
    },
  );

  it.each(Object.entries(RECUSAS))(
    "recusa %s: diz o que fazer e não baixa",
    async (codigo, texto) => {
      const baixados = espiarDownloads();
      const { user } = await pedirArquivo({
        [GERAR]: () => recusa(422, codigo, "Mensagem do servidor."),
      });
      await user.click(confirmar());

      expect(await within(dialogo()).findByRole("alert")).toHaveTextContent(
        texto,
      );
      expect(dialogo()).not.toHaveTextContent("pode ter sido gravada");
      expect(baixados).toHaveLength(0);
    },
  );

  it("código desconhecido mostra o texto do servidor", async () => {
    const { user } = await pedirArquivo({
      [GERAR]: () => recusa(409, "codigo_novo", "Recusa sintética."),
    });
    await user.click(confirmar());

    expect(await within(dialogo()).findByRole("alert")).toHaveTextContent(
      "Recusa sintética.",
    );
    expect(dialogo()).not.toHaveTextContent("pode ter sido gravada");
  });

  it("sem resposta: avisa que pode ter gravado", async () => {
    const { user } = await pedirArquivo({
      [GERAR]: () => Promise.reject(new TypeError("sem rede")),
    });
    await user.click(confirmar());

    expect(await within(dialogo()).findByRole("alert")).toHaveTextContent(
      "A exportação pode ter sido gravada: confira o histórico antes de gerar de novo.",
    );
    await user.click(
      within(dialogo()).getByRole("button", { name: "Cancelar" }),
    );
    expect(gerar()).toBeInTheDocument();
  });

  it("dois cliques em confirmar pedem um arquivo só", async () => {
    espiarDownloads();
    const resposta = adiavel<Response>();
    const { pedidos, user } = await pedirArquivo({
      [GERAR]: () => resposta.promessa,
    });
    const botao = confirmar();
    await user.click(botao);
    await user.click(botao);
    expect(botao).toHaveTextContent("Enviando…");
    expect(botao).toHaveAttribute("aria-disabled", "true");
    resposta.resolver(json(resultado()));

    await screen.findByRole("heading", { name: "Arquivo gerado" });
    expect(envios(pedidos, "/api/exportacoes")).toHaveLength(1);
  });
});

describe("depois de gerar", () => {
  const COM_CONTATO = item("c1", "Padaria Sintética Aurora", {
    celulas: {
      telefones: "(11) 5555-0101",
      emails: "pessoa@empresa.example",
    },
  });
  const BLOQUEADA = fora("c1", "Padaria Sintética Aurora", "bloqueado");
  const bloqueadaNoMeio = resultado({
    arquivo: null,
    exportacao: resumo({ incluidos: 0, excluidos: 1 }),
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
  });

  it.each([
    ["Arquivo gerado", resultado()],
    ["Nenhum arquivo foi gerado", bloqueadaNoMeio],
  ])(
    "%s: a prévia usada sai da tela, e Gerar CSV só volta com uma nova",
    async (titulo, gerado) => {
      espiarDownloads();
      let vez = 0;
      const { pedidos, user } = abrir({
        [PREVIA]: () => json(previa([vez++ === 0 ? COM_CONTATO : BLOQUEADA])),
        [GERAR]: () => json(gerado),
      });
      await user.click(
        await screen.findByRole("radio", { name: "Prospecção comercial" }),
      );
      // Antes de gerar, a prévia está completa.
      expect(document.body).toHaveTextContent("(11) 5555-0101");
      expect(document.body).toHaveTextContent("pessoa@empresa.example");

      await user.click(gerar());
      await user.click(confirmar());
      await screen.findByRole("heading", { name: titulo });

      expect(screen.queryByRole("region", { name: "Prévia" })).toBeNull();
      expect(screen.queryByRole("button", { name: "Gerar CSV" })).toBeNull();
      expect(screen.queryByRole("radio")).toBeNull();
      expect(document.body).not.toHaveTextContent("5555-0101");
      expect(document.body).not.toHaveTextContent("pessoa@empresa.example");
      expect(envios(pedidos, "/api/exportacoes/previa")).toHaveLength(1);

      await user.click(
        screen.getByRole("button", { name: "Fazer nova prévia" }),
      );

      expect(
        await screen.findByRole("region", { name: "Prévia" }),
      ).toHaveTextContent("Ficam fora (1)");
      expect(screen.queryByRole("heading", { name: titulo })).toBeNull();
      expect(
        screen.getByRole("heading", { name: "Exportar lista" }),
      ).toHaveFocus();
      expect(gerar()).toBeInTheDocument();
      expect(
        screen.getByRole("radio", { name: "Prospecção comercial" }),
      ).toBeChecked();
      expect(envios(pedidos, "/api/exportacoes/previa")).toHaveLength(2);
    },
  );

  it("pelo teclado: gera e chega por Tab ao botão da nova prévia", async () => {
    espiarDownloads();
    const { pedidos, user } = abrir();
    (
      await screen.findByRole("radio", { name: "Prospecção comercial" })
    ).focus();
    await user.keyboard(" ");
    gerar().focus();
    await user.keyboard("{Enter}");
    await user.tab({ shift: true });
    expect(confirmar()).toHaveFocus();
    await user.keyboard("{Enter}");
    const titulo = await screen.findByRole("heading", {
      name: "Arquivo gerado",
    });
    await waitFor(() => expect(titulo).toHaveFocus());

    await user.tab();
    expect(
      screen.getByRole("button", { name: "Fazer nova prévia" }),
    ).toHaveFocus();
    await user.keyboard("{Enter}");

    await screen.findByRole("region", { name: "Prévia" });
    expect(envios(pedidos, "/api/exportacoes/previa")).toHaveLength(2);
  });
});

it("a tela da lista leva à exportação dela", async () => {
  servirListas();
  renderComRota(<Lista />, { rota: "/listas/l1", caminho: "/listas/:id" });

  expect(
    await screen.findByRole("link", { name: "Exportar CSV" }),
  ).toHaveAttribute("href", "/listas/l1/exportar");
});
