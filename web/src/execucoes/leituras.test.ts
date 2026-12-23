// Eventos, itens, funil e duplicar na fonte HTTP, contra o contrato de
// docs/engenharia/execucao-tarefas.md. Só dados sintéticos.
import { describe, expect, it, vi } from "vitest";
import {
  criarServidorDeTarefas,
  eventoDaApi,
  eventosDaApi,
  itemDaApi,
  resposta,
  tarefa,
} from "../test/servidorDeTarefas";
import { ErroDeEventosParcial, ErroFonte } from "./fonte";
import { criarFonteHttp } from "./fonteHttp";
import { lerFunil } from "./leituras";

const ID = "aaaa000001";

function fonteCom(corpos: unknown[]) {
  let n = 0;
  const fetchFalso = vi.fn(async (_url: unknown) =>
    resposta(200, corpos[Math.min(n++, corpos.length - 1)]),
  );
  return {
    fonte: criarFonteHttp({ fetchImpl: fetchFalso as never }),
    fetch: fetchFalso,
  };
}

const eventos = (id: string, lista: unknown, depois?: number) =>
  fonteCom([lista]).fonte.eventos?.(id, depois);

async function erroDe(promessa: Promise<unknown> | undefined) {
  return promessa?.then(
    () => {
      throw new Error("devia ter falhado");
    },
    (e: unknown) => e as ErroFonte,
  );
}

describe("eventos", () => {
  it("segue proximo até null, em ordem, pedindo só o que vem depois", async () => {
    const servidor = criarServidorDeTarefas([tarefa(ID, "rodando")], {
      eventos: { [ID]: eventosDaApi(1203) },
    });
    const fonte = criarFonteHttp({ fetchImpl: servidor.fetch });
    const todos = await fonte.eventos?.(ID);
    expect(todos?.map((e) => e.sequencia)).toEqual(
      Array.from({ length: 1203 }, (_, i) => i + 1),
    );
    expect(servidor.pedidosDe(ID, "eventos")).toEqual(
      [0, 500, 1000].map(
        (d) => `/api/tarefas/${ID}/eventos?depois=${d}&limite=500`,
      ),
    );
    await expect(fonte.eventos?.(ID, 1203)).resolves.toEqual([]);
  });

  it("uma página que termina exatamente no limite não gera outro pedido", async () => {
    const servidor = criarServidorDeTarefas([tarefa(ID, "rodando")], {
      eventos: { [ID]: eventosDaApi(500) },
    });
    const fonte = criarFonteHttp({ fetchImpl: servidor.fetch });
    await expect(fonte.eventos?.(ID)).resolves.toHaveLength(500);
    expect(servidor.pedidosDe(ID, "eventos")).toHaveLength(1);
  });

  it("proximo repetido não entra em laço: falha e guarda o trecho bom", async () => {
    const pagina = { eventos: [eventoDaApi(1), eventoDaApi(2)], proximo: 2 };
    const { fonte, fetch } = fonteCom([pagina]);
    const erro = await erroDe(fonte.eventos?.(ID));
    expect(erro).toBeInstanceOf(ErroDeEventosParcial);
    expect(
      (erro as ErroDeEventosParcial).lidos.map((e) => e.sequencia),
    ).toEqual([1, 2]);
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it.each([
    ["proximo atrás do último", { eventos: [eventoDaApi(1)], proximo: 0 }],
    ["proximo à frente do último", { eventos: [eventoDaApi(1)], proximo: 9 }],
    ["proximo ausente", { eventos: [eventoDaApi(1)] }],
    ["proximo com página vazia", { eventos: [], proximo: 5 }],
    ["sem a lista", { proximo: null }],
    ["corpo que não é objeto", [eventoDaApi(1)]],
    ["sequência que começa fora", { eventos: [eventoDaApi(2)], proximo: null }],
    [
      "sequência repetida",
      { eventos: [eventoDaApi(1), eventoDaApi(1)], proximo: null },
    ],
    [
      "sequência fora de ordem",
      { eventos: [eventoDaApi(2), eventoDaApi(1)], proximo: null },
    ],
    [
      "sequência em texto",
      { eventos: [{ ...eventoDaApi(1), sequencia: "1" }], proximo: null },
    ],
    [
      "evento sem nome",
      { eventos: [{ ...eventoDaApi(1), evento: "" }], proximo: null },
    ],
    [
      "carga que não é objeto",
      { eventos: [{ ...eventoDaApi(1), carga: [] }], proximo: null },
    ],
    ["item nulo", { eventos: [null], proximo: null }],
  ])("resposta inválida (%s) vira erro", async (_nome, corpo) => {
    await expect(eventos(ID, corpo)).rejects.toThrow(ErroFonte);
  });

  it("evento de nome desconhecido passa com o nome recebido", async () => {
    const lidos = await eventos(ID, {
      eventos: [eventoDaApi(1, "nome_que_nao_existe")],
      proximo: null,
    });
    expect(lidos?.[0].evento).toBe("nome_que_nao_existe");
  });
});

describe("itens", () => {
  const ler = (corpo: unknown, consulta = {}) =>
    fonteCom([corpo]).fonte.itens?.(ID, consulta);

  it("manda estado, cursor e limite e devolve só os campos da rota", async () => {
    const { fonte, fetch } = fonteCom([
      {
        itens: [itemDaApi(1, "falhou", { resultado_parcial: { a: 1 } })],
        proximo: 9,
      },
    ]);
    const pagina = await fonte.itens?.(ID, { estado: "falhou", depois: 3 });
    expect(fetch.mock.calls[0][0]).toBe(
      `/api/tarefas/${ID}/itens?depois=3&limite=50&estado=falhou`,
    );
    expect(pagina?.proximo).toBe(9);
    expect(pagina?.itens[0]).not.toHaveProperty("resultado_parcial");
    expect(pagina?.itens[0]).not.toHaveProperty("work_item_id");
  });

  it.each([
    [
      "estado desconhecido",
      { itens: [itemDaApi(1, "arquivado")], proximo: null },
    ],
    [
      "tentativas em texto",
      {
        itens: [itemDaApi(1, "falhou", { tentativas: "1" })],
        proximo: null,
      },
    ],
    [
      "sem data",
      { itens: [itemDaApi(1, "falhou", { criado_em: null })], proximo: null },
    ],
    ["sem a lista", { proximo: null }],
    ["proximo ausente", { itens: [] }],
    ["proximo com página vazia", { itens: [], proximo: 7 }],
    ["proximo em texto", { itens: [itemDaApi(1, "falhou")], proximo: "7" }],
  ])("resposta inválida (%s) vira erro", async (_nome, corpo) => {
    await expect(ler(corpo)).rejects.toThrow(ErroFonte);
  });

  it("recusa item de outro estado e cursor que não avança", async () => {
    await expect(
      ler(
        { itens: [itemDaApi(1, "pendente")], proximo: null },
        { estado: "falhou" },
      ),
    ).rejects.toThrow(ErroFonte);
    await expect(
      ler({ itens: [itemDaApi(1)], proximo: 4 }, { depois: 4 }),
    ).rejects.toThrow("repetiu o cursor");
  });
});

describe("funil", () => {
  const funil = {
    pendente: 1,
    em_execucao: 0,
    concluido: 2,
    falhou: 0,
    cancelado: 0,
  };

  it("lê os cinco estados como vieram", () => {
    expect(lerFunil(funil)).toEqual(funil);
  });

  it.each([
    ["nulo", null],
    ["texto", "1"],
    ["estado faltando", { ...funil, cancelado: undefined }],
    ["negativo", { ...funil, falhou: -1 }],
    ["fracionado", { ...funil, falhou: 0.5 }],
    ["texto no número", { ...funil, falhou: "0" }],
  ])("%s não vira zero: o funil não vale", (_nome, valor) => {
    expect(lerFunil(valor)).toBeNull();
  });

  it("no detalhe, ausente fica ausente e inválido é marcado", async () => {
    const semCampo = fonteCom([tarefa(ID, "rodando")]).fonte;
    const ausente = await semCampo.detalhar(ID);
    expect(ausente).not.toHaveProperty("funil");
    expect(ausente).not.toHaveProperty("funilInvalido");
    const errado = fonteCom([tarefa(ID, "rodando", { funil: {} })]).fonte;
    await expect(errado.detalhar(ID)).resolves.toMatchObject({
      funilInvalido: true,
    });
  });
});

describe("duplicar", () => {
  it("devolve a execução nova e recusa o id da origem", async () => {
    const nova = fonteCom([tarefa("bbbb000002", "na_fila")]).fonte;
    await expect(nova.duplicar?.(ID)).resolves.toMatchObject({
      investigation_run_id: "bbbb000002",
    });
    const mesma = fonteCom([tarefa(ID, "na_fila")]).fonte;
    await expect(mesma.duplicar?.(ID)).rejects.toThrow(ErroFonte);
  });
});
