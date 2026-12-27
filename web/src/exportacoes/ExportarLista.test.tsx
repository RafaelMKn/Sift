// Da lista ao CSV: finalidade, prévia, confirmação e resultado (issue 332).
import { waitFor } from "@testing-library/react";
import { Link } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import Lista from "../pages/Lista";
import { json, recusa } from "../test/empresas";
import { adiavel } from "../test/execucoes";
import {
  bytes,
  CSV,
  espiarDownloads,
  fora,
  item,
  previa,
  resultado,
} from "../test/exportacoes";
import { envios, lista, servirListas } from "../test/listas";
import { renderComRota, screen, userEvent, within } from "../test/render";
import ExportarLista from "./ExportarLista";
import { RECUSAS } from "./fonte";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const AURORA = item("c1", "Padaria Sintética Aurora", {
  campos_omitidos: [{ campo: "telefones", motivo: "fonte_restrita" }],
});
const BRISA = fora("c2", "Mercado Sintético Brisa", "bloqueado");
const PREVIA = "POST /api/exportacoes/previa";
const GERAR = "POST /api/exportacoes";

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
      "Fica fora: Telefones (a fonte é restrita)",
    );
    expect(envios(pedidos, "/api/exportacoes/previa")[0]?.corpo).toEqual({
      list_id: "l1",
      leads: null,
    });
  });

  it.each([
    [[], "Esta lista não tem Leads para exportar."],
    [[BRISA], "Nenhum Lead desta lista pode sair agora."],
  ])("sem quem exportar, não gera (%#)", async (itens, texto) => {
    const { user } = abrir({}, itens);
    await user.click(
      await screen.findByRole("radio", { name: "Revisão interna" }),
    );

    expect(screen.getByRole("status")).toHaveTextContent(texto);
    await user.click(gerar());
    expect(screen.queryByRole("dialog")).toBeNull();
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

  it("Lead incluído sem assinatura é formato inesperado", async () => {
    abrir({}, [item("c1", "Sem assinatura", { assinatura: null })]);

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
    expect(envios(pedidos, "/api/exportacoes")[0]?.corpo).toEqual({
      list_id: "l1",
      finalidade: "prospeccao_comercial",
      confirmado: true,
      marcar_entregue: false,
      leads: [
        { ...lead, assinatura: "assinatura-c1" },
        { ...outro, assinatura: "assinatura-c3" },
      ],
    });
    expect(baixados.map((b) => b.nome)).toEqual(["sift-exportacao.csv"]);
    const recebido = await bytes(baixados[0]?.blob as Blob);
    expect(recebido.slice(0, 3)).toEqual([0xef, 0xbb, 0xbf]);
    expect(recebido).toEqual(Array.from(new TextEncoder().encode(CSV)));
  });

  it.each([
    [null, "Marcados como entregues: 1 Lead."],
    [
      "banco_ocupado",
      "O arquivo foi gerado, mas não foi possível marcar os Leads como entregues (banco_ocupado).",
    ],
  ])("marcar como entregue (falha: %s)", async (falha, texto) => {
    espiarDownloads();
    const marcados = falha === null ? 1 : 0;
    const { pedidos, user } = await pedirArquivo({
      [GERAR]: () =>
        json(resultado({ entrega: { pedida: true, marcados, falha } })),
    });
    await user.click(marcar());
    await user.click(confirmar());

    await screen.findByRole("heading", { name: "Arquivo gerado" });
    expect(document.body).toHaveTextContent(texto);
    expect(envios(pedidos, "/api/exportacoes")[0]?.corpo).toMatchObject({
      marcar_entregue: true,
    });
  });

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
  });

  it("sem resposta: avisa que pode ter gravado", async () => {
    const { user } = await pedirArquivo({
      [GERAR]: () => Promise.reject(new TypeError("sem rede")),
    });
    await user.click(confirmar());

    expect(await within(dialogo()).findByRole("alert")).toHaveTextContent(
      "confira o histórico antes de gerar de novo",
    );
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

it("a tela da lista leva à exportação dela", async () => {
  servirListas();
  renderComRota(<Lista />, { rota: "/listas/l1", caminho: "/listas/:id" });

  expect(
    await screen.findByRole("link", { name: "Exportar CSV" }),
  ).toHaveAttribute("href", "/listas/l1/exportar");
});
