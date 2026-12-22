import { describe, expect, it, vi } from "vitest";
import {
  criarServidorDeTarefas,
  eventoDaApi,
  itemDaApi,
  itensDaApi,
  resposta,
  SEM_DURAVEL,
  tarefa,
} from "../test/servidorDeTarefas";
import { ErroFonte } from "./fonte";
import { criarFonteHttp, MSG_SEM_REDE } from "./fonteHttp";
import { ESTADO_DESCONHECIDO, ESTADOS_EXECUCAO } from "./tipos";

function fonteCom(fetchImpl: typeof fetch) {
  return criarFonteHttp({ fetchImpl });
}

function fonteComResposta(status: number, corpo: unknown) {
  return fonteCom(vi.fn(async () => resposta(status, corpo)) as never);
}

async function erroDe(promessa: Promise<unknown>): Promise<ErroFonte> {
  try {
    await promessa;
  } catch (e) {
    if (e instanceof ErroFonte) return e;
    throw e;
  }
  throw new Error("era esperado um ErroFonte");
}

describe("rotas chamadas", () => {
  it("listar lê GET /api/tarefas e detalhar lê GET /api/tarefas/{id}", async () => {
    const servidor = criarServidorDeTarefas([tarefa("aaaa000001", "rodando")]);
    const fonte = fonteCom(servidor.fetch);
    expect(await fonte.listar()).toHaveLength(1);
    const detalhe = await fonte.detalhar("aaaa000001");
    expect(detalhe.execucao.estado).toBe("rodando");
    expect(servidor.chamadas).toEqual([
      { metodo: "GET", caminho: "/api/tarefas" },
      { metodo: "GET", caminho: "/api/tarefas/aaaa000001" },
    ]);
  });

  it.each([
    ["pausar", "rodando", "pausando"],
    ["cancelar", "pausada", "cancelada"],
    ["retomar", "pausada", "na_fila"],
  ] as const)(
    "%s usa POST /api/tarefas/{id}/%s e devolve o estado novo",
    async (acao, de, para) => {
      const servidor = criarServidorDeTarefas([tarefa("aaaa000001", de)]);
      const nova = await criarFonteHttp({ fetchImpl: servidor.fetch })[acao](
        "aaaa000001",
      );
      expect(nova.estado).toBe(para);
      expect(servidor.chamadas).toEqual([
        { metodo: "POST", caminho: `/api/tarefas/aaaa000001/${acao}` },
      ]);
    },
  );

  it("codifica o id no caminho em vez de deixá-lo abrir outra rota", async () => {
    const fetchFalso = vi.fn(async (_url: unknown) =>
      resposta(404, { detail: "x" }),
    );
    await erroDe(fonteCom(fetchFalso as never).detalhar("a/b?c"));
    expect(fetchFalso.mock.calls[0][0]).toBe("/api/tarefas/a%2Fb%3Fc");
  });

  it("o detalhe não traz itens, orçamento nem nada além de feitos e total", async () => {
    const servidor = criarServidorDeTarefas([tarefa("aaaa000001", "rodando")]);
    const detalhe = await fonteCom(servidor.fetch).detalhar("aaaa000001");
    expect(detalhe.itens).toBeNull();
    expect(detalhe.orcamento).toBeNull();
    expect(detalhe.progresso).toEqual({ feitos: 2, total: 5 });
  });
});

describe("estado_execucao", () => {
  it.each(ESTADOS_EXECUCAO)(
    "lê %s de estado_execucao, não do estado legado",
    async (estado) => {
      const servidor = criarServidorDeTarefas([tarefa("aaaa000001", estado)]);
      const [lida] = await fonteCom(servidor.fetch).listar();
      expect(lida.estado).toBe(estado);
    },
  );

  it("o estado legado sozinho não vale: sem estado_execucao o estado é desconhecido", async () => {
    const servidor = criarServidorDeTarefas([tarefa("aaaa000001", undefined)]);
    const [lida] = await fonteCom(servidor.fetch).listar();
    expect(lida.estado).toBe(ESTADO_DESCONHECIDO);
    expect(lida.estado_recebido).toBeNull();
  });

  it("um estado que o monitor não conhece vira desconhecido e guarda o texto", async () => {
    const servidor = criarServidorDeTarefas([
      tarefa("aaaa000001", "arquivada"),
    ]);
    const [lida] = await fonteCom(servidor.fetch).listar();
    expect(lida.estado).toBe(ESTADO_DESCONHECIDO);
    expect(lida.estado_recebido).toBe("arquivada");
  });

  it("estado_execucao que não é texto também vira desconhecido", async () => {
    const servidor = criarServidorDeTarefas([
      tarefa("aaaa000001", "rodando", { estado_execucao: 7 }),
    ]);
    const [lida] = await fonteCom(servidor.fetch).listar();
    expect(lida.estado).toBe(ESTADO_DESCONHECIDO);
    expect(lida.estado_recebido).toBeNull();
  });
});

describe("erros", () => {
  it("404 vira nao_encontrada com a mensagem do servidor", async () => {
    const erro = await erroDe(
      fonteComResposta(404, { detail: "Tarefa não encontrada" }).detalhar("x"),
    );
    expect(erro.codigo).toBe("nao_encontrada");
    expect(erro.message).toBe("Tarefa não encontrada");
  });

  it("404 sem corpo legível usa uma mensagem própria", async () => {
    const fonte = fonteCom(
      vi.fn(async () => new Response("<html>", { status: 404 })) as never,
    );
    const erro = await erroDe(fonte.pausar("x"));
    expect(erro.codigo).toBe("nao_encontrada");
    expect(erro.message).toBe("Execução não encontrada.");
  });

  it("409 vira transicao_invalida com o detail do servidor", async () => {
    const detail = "Não é possível retomar a tarefa: ela está rodando.";
    const erro = await erroDe(fonteComResposta(409, { detail }).retomar("x"));
    expect(erro.codigo).toBe("transicao_invalida");
    expect(erro.message).toBe(detail);
  });

  it.each([
    ["sem corpo", () => new Response("", { status: 409 })],
    ["detail que não é texto", () => resposta(409, { detail: [{ msg: "x" }] })],
    ["detail vazio", () => resposta(409, { detail: "  " })],
  ])(
    "409 %s cai numa mensagem própria, ainda transicao_invalida",
    async (_nome, fabricar) => {
      const erro = await erroDe(
        fonteCom(vi.fn(async () => fabricar()) as never).cancelar("x"),
      );
      expect(erro.codigo).toBe("transicao_invalida");
      expect(erro.message).toBe(
        "A execução não aceita esse pedido no estado atual.",
      );
    },
  );

  it("limita uma mensagem do servidor longa demais", async () => {
    const erro = await erroDe(
      fonteComResposta(409, { detail: "a".repeat(5000) }).pausar("x"),
    );
    expect(erro.message).toHaveLength(500);
  });

  it.each([
    [499, 499],
    [500, 500],
    [501, 500],
  ])(
    "mensagem de %i caracteres do servidor fica com %i (limite de 500 incluído)",
    async (tamanho, esperado) => {
      const detalhe = "b".repeat(tamanho);
      const erro = await erroDe(
        fonteComResposta(409, { detail: detalhe }).pausar("x"),
      );
      expect(erro.message).toHaveLength(esperado);
      expect(erro.message).toBe(detalhe.slice(0, 500));
    },
  );

  it.each([500, 502, 503, 400, 422])(
    "HTTP %i vira indisponivel",
    async (status) => {
      const erro = await erroDe(
        fonteComResposta(status, { detail: "interno" }).listar(),
      );
      expect(erro.codigo).toBe("indisponivel");
      expect(erro.message).toContain(String(status));
      expect(erro.message).not.toContain("interno");
    },
  );

  it("falha de rede vira indisponivel, em qualquer chamada", async () => {
    const fonte = fonteCom(
      vi.fn(async () => {
        throw new TypeError("Failed to fetch");
      }) as never,
    );
    for (const chamada of [
      () => fonte.listar(),
      () => fonte.detalhar("x"),
      () => fonte.pausar("x"),
      () => fonte.cancelar("x"),
      () => fonte.retomar("x"),
      () => fonte.duplicar("x"),
      () => fonte.eventos("x"),
      () => fonte.itens("x"),
    ]) {
      const erro = await erroDe(chamada());
      expect(erro.codigo).toBe("indisponivel");
      expect(erro.message).toBe(MSG_SEM_REDE);
    }
  });
});

describe("respostas fora do contrato", () => {
  it.each([
    [
      "lista que não é lista",
      () => fonteComResposta(200, { tarefas: [] }).listar(),
    ],
    [
      "corpo que não é JSON",
      () =>
        fonteCom(
          vi.fn(async () => new Response("ok", { status: 200 })) as never,
        ).listar(),
    ],
    [
      "tarefa sem id",
      () =>
        fonteComResposta(200, [{ criada_em: "2026-01-10T10:00:00Z" }]).listar(),
    ],
    [
      "tarefa sem criada_em",
      () => fonteComResposta(200, [{ id: "a" }]).listar(),
    ],
    ["item que não é objeto", () => fonteComResposta(200, [null]).listar()],
    [
      "motivo que não é texto",
      () =>
        fonteComResposta(200, [
          { id: "a", criada_em: "x", motivo: 3 },
        ]).listar(),
    ],
    [
      "detalhe de outra execução",
      () =>
        fonteComResposta(200, tarefa("outra00001", "rodando")).detalhar(
          "pedida0001",
        ),
    ],
    [
      "pausar respondido sobre outra execução",
      () =>
        fonteComResposta(200, tarefa("outra00001", "pausando")).pausar(
          "pedida0001",
        ),
    ],
  ])("%s vira indisponivel, sem estado parcial", async (_nome, chamar) => {
    expect((await erroDe(chamar())).codigo).toBe("indisponivel");
  });

  it("lista vazia é uma lista vazia, não erro", async () => {
    expect(await fonteComResposta(200, []).listar()).toEqual([]);
  });

  it("o mesmo id duas vezes na lista vale uma vez só, o primeiro", async () => {
    const servidor = criarServidorDeTarefas([
      tarefa("aaaa000001", "rodando"),
      tarefa("aaaa000001", "falhou"),
      tarefa("bbbb000002", "pausada"),
    ]);
    const lista = await fonteCom(servidor.fetch).listar();
    expect(lista.map((e) => [e.investigation_run_id, e.estado])).toEqual([
      ["aaaa000001", "rodando"],
      ["bbbb000002", "pausada"],
    ]);
  });

  it("campos opcionais ausentes viram nulos", async () => {
    const [lida] = await fonteComResposta(200, [
      { id: "a", criada_em: "2026-01-10T10:00:00Z" },
    ]).listar();
    expect(lida).toMatchObject({
      motivo: null,
      erro: null,
      iniciada_em: null,
      terminada_em: null,
      prospecting_run_id: null,
      tipo_origem: null,
    });
  });
});

describe("progresso (feitos e total)", () => {
  async function progressoDe(extra: Record<string, unknown>) {
    const servidor = criarServidorDeTarefas([
      tarefa("aaaa000001", "rodando", extra),
    ]);
    return (await fonteCom(servidor.fetch).detalhar("aaaa000001")).progresso;
  }

  it.each([
    [0, 0],
    [3, 5],
    [5, 5],
  ])("%i de %i vale, com os limites incluídos", async (feitos, total) => {
    expect(await progressoDe({ feitos, total })).toEqual({ feitos, total });
  });

  it.each([
    [6, 5],
    [-1, 5],
    [1.5, 5],
    [1, -5],
    ["2", 5],
    [null, 5],
    [undefined, undefined],
  ])(
    "feitos=%s total=%s não vale: a fonte não informa",
    async (feitos, total) => {
      expect(await progressoDe({ feitos, total })).toBeNull();
    },
  );
});

const ID = "aaaa000001";

/** Responde uma sequência fixa de corpos (o último se repete) e guarda as URLs pedidas. */
function fonteEmSequencia(...corpos: unknown[]) {
  const urls: string[] = [];
  const fonte = fonteCom(
    vi.fn(async (url: unknown) => {
      urls.push(String(url));
      return resposta(200, corpos[Math.min(urls.length, corpos.length) - 1]);
    }) as never,
  );
  return { fonte, urls };
}

describe("eventos", () => {
  const muitos = (n: number) =>
    Array.from({ length: n }, (_, i) => eventoDaApi(i + 1));

  it.each([
    [0, 1],
    [499, 1],
    [500, 1],
    [501, 2],
    [1001, 3],
  ])(
    "%i eventos chegam em ordem, sem repetição, em %i leitura(s)",
    async (total, leituras) => {
      const servidor = criarServidorDeTarefas([tarefa(ID, "rodando")], {
        eventos: { [ID]: muitos(total) },
      });
      const eventos = await fonteCom(servidor.fetch).eventos(ID);
      expect(eventos.map((e) => e.sequencia)).toEqual(
        muitos(total).map((e) => e.sequencia),
      );
      expect(servidor.lidos("eventos")).toHaveLength(leituras);
    },
  );

  it("pede só o que vem depois da última sequência", async () => {
    const servidor = criarServidorDeTarefas([tarefa(ID, "rodando")], {
      eventos: { [ID]: muitos(5) },
    });
    const eventos = await fonteCom(servidor.fetch).eventos(ID, 3);
    expect(eventos.map((e) => e.sequencia)).toEqual([4, 5]);
    expect(servidor.lidos("eventos")).toEqual(["depois=3&limite=500"]);
  });

  it("um evento de nome desconhecido passa com o nome recebido", async () => {
    const { fonte } = fonteEmSequencia({
      eventos: [eventoDaApi(1, "evento_do_futuro")],
      proximo: null,
    });
    expect((await fonte.eventos(ID))[0].evento).toBe("evento_do_futuro");
  });

  const pagina = (eventos: unknown, proximo: unknown = null) => ({
    eventos,
    proximo,
  });
  it.each([
    ["corpo que não é objeto", []],
    ["eventos que não é lista", pagina({})],
    ["proximo ausente", { eventos: [] }],
    ["proximo de outro tipo", pagina([eventoDaApi(1)], "1")],
    ["proximo numa página vazia", pagina([], 1)],
    ["proximo igual ao cursor pedido", pagina([eventoDaApi(1)], 0)],
    ["proximo além do último evento", pagina([eventoDaApi(1)], 9)],
    ["sequência fora de ordem", pagina([eventoDaApi(2), eventoDaApi(1)])],
    ["sequência repetida", pagina([eventoDaApi(1), eventoDaApi(1)])],
    ["sequência com buraco", pagina([eventoDaApi(1), eventoDaApi(3)])],
    ["evento nulo", pagina([null])],
    ["sequência em texto", pagina([{ ...eventoDaApi(1), sequencia: "1" }])],
    ["evento sem nome", pagina([{ ...eventoDaApi(1), evento: "" }])],
    ["evento sem ts", pagina([{ ...eventoDaApi(1), ts: null }])],
    ["carga que não é objeto", pagina([{ ...eventoDaApi(1), carga: [] }])],
  ])("%s vira erro, numa leitura só", async (_nome, corpo) => {
    const { fonte, urls } = fonteEmSequencia(corpo);
    expect((await erroDe(fonte.eventos(ID))).codigo).toBe("indisponivel");
    expect(urls).toHaveLength(1);
  });

  it("a mesma página devolvida de novo vira erro na segunda leitura, sem laço", async () => {
    const { fonte, urls } = fonteEmSequencia(pagina([eventoDaApi(1)], 1));
    expect((await erroDe(fonte.eventos(ID))).codigo).toBe("indisponivel");
    expect(urls).toHaveLength(2);
  });
});

describe("itens", () => {
  it("lê uma página só, sem filtro, e devolve o cursor da próxima", async () => {
    const servidor = criarServidorDeTarefas([tarefa(ID, "rodando")], {
      itens: { [ID]: itensDaApi(101) },
    });
    const fonte = fonteCom(servidor.fetch);
    const primeira = await fonte.itens(ID);
    expect(primeira.itens).toEqual(itensDaApi(100));
    expect(primeira.proximo).toBe(1000);
    const segunda = await fonte.itens(ID, { depois: 1000 });
    expect(segunda.itens).toEqual([itemDaApi(101)]);
    expect(segunda.proximo).toBeNull();
    expect(servidor.lidos("itens")).toEqual([
      "depois=0&limite=100",
      "depois=1000&limite=100",
    ]);
  });

  it("manda o filtro por estado para a API", async () => {
    const servidor = criarServidorDeTarefas([tarefa(ID, "rodando")], {
      itens: { [ID]: [itemDaApi(1), itemDaApi(2, "falhou")] },
    });
    const { itens } = await fonteCom(servidor.fetch).itens(ID, {
      estado: "falhou",
    });
    expect(itens).toEqual([itemDaApi(2, "falhou")]);
    expect(servidor.lidos("itens")).toEqual([
      "depois=0&limite=100&estado=falhou",
    ]);
  });

  const pagina = (itens: unknown, proximo: unknown = null) => ({
    itens,
    proximo,
  });
  const com = (campos: Record<string, unknown>) =>
    pagina([{ ...itemDaApi(1), ...campos }]);
  it.each([
    ["corpo nulo", null],
    ["itens que não é lista", pagina(null)],
    ["proximo ausente", { itens: [] }],
    ["proximo de outro tipo", pagina([itemDaApi(1)], "20")],
    ["proximo fracionário", pagina([itemDaApi(1)], 20.5)],
    ["proximo igual ao cursor pedido", pagina([itemDaApi(1)], 10)],
    ["proximo menor que o cursor", pagina([itemDaApi(1)], 9)],
    ["proximo numa página vazia", pagina([], 20)],
    ["item que não é objeto", pagina(["x"])],
    ["acao vazia", com({ acao: "" })],
    ["recurso de outro tipo", com({ recurso: 3 })],
    ["escopo ausente", com({ escopo: undefined })],
    ["estado desconhecido", com({ estado: "arquivado" })],
    ["estado diferente do filtro", com({ estado: "falhou" })],
    ["tentativas negativas", com({ tentativas: -1 })],
    ["limite_tentativas em texto", com({ limite_tentativas: "2" })],
    ["criado_em nulo", com({ criado_em: null })],
    ["atualizado_em ausente", com({ atualizado_em: undefined })],
  ])("%s vira erro", async (_nome, corpo) => {
    const { fonte } = fonteEmSequencia(corpo);
    const erro = await erroDe(
      fonte.itens(ID, { depois: 10, estado: "concluido" }),
    );
    expect(erro.codigo).toBe("indisponivel");
  });
});

describe("funil do detalhe", () => {
  const FUNIL = {
    pendente: 1,
    em_execucao: 1,
    concluido: 2,
    falhou: 0,
    cancelado: 1,
  };
  const funilDe = async (funil: unknown) =>
    (await fonteComResposta(200, tarefa(ID, "rodando", { funil })).detalhar(ID))
      .funil;

  it("traz os cinco estados como a API os mandou", async () => {
    expect(await funilDe(FUNIL)).toEqual(FUNIL);
  });

  it.each([[undefined], [null]])("%s é ausência, não zeros", async (valor) => {
    expect(await funilDe(valor)).toBeNull();
  });

  it.each([
    ["lista", []],
    ["vazio", {}],
    ["sem um dos estados", { ...FUNIL, falhou: undefined }],
    ["contagem negativa", { ...FUNIL, falhou: -1 }],
    ["contagem em texto", { ...FUNIL, falhou: "0" }],
    ["contagem fracionária", { ...FUNIL, falhou: 0.5 }],
  ])("%s é resposta inválida, não zeros", async (_nome, valor) => {
    expect((await erroDe(funilDe(valor))).codigo).toBe("indisponivel");
  });
});

describe("duplicar", () => {
  it("usa um POST e devolve a execução nova", async () => {
    const servidor = criarServidorDeTarefas([tarefa(ID, "concluida")]);
    const nova = await fonteCom(servidor.fetch).duplicar(ID);
    expect(nova.investigation_run_id).toBe(`${ID}-copia-1`);
    expect(nova.estado).toBe("na_fila");
    expect(servidor.chamadas).toEqual([
      { metodo: "POST", caminho: `/api/tarefas/${ID}/duplicar` },
    ]);
  });

  it("uma resposta com o id da origem é inválida: não há execução nova", async () => {
    const fonte = fonteComResposta(201, tarefa(ID, "na_fila"));
    expect((await erroDe(fonte.duplicar(ID))).codigo).toBe("indisponivel");
  });

  it.each([
    [404, "Tarefa não encontrada", "nao_encontrada"],
    [
      409,
      "Já existe um processamento da planilha em andamento",
      "transicao_invalida",
    ],
  ])("%i traz o detail do servidor", async (status, detail, codigo) => {
    const erro = await erroDe(
      fonteComResposta(status, { detail }).duplicar(ID),
    );
    expect(erro.codigo).toBe(codigo);
    expect(erro.message).toBe(detail);
  });
});

describe("execução durável desligada", () => {
  it("eventos, itens e duplicar devolvem o motivo do servidor", async () => {
    const servidor = criarServidorDeTarefas([tarefa(ID, undefined)], {
      duravel: false,
    });
    const fonte = fonteCom(servidor.fetch);
    for (const chamada of [
      () => fonte.eventos(ID),
      () => fonte.itens(ID),
      () => fonte.duplicar(ID),
    ]) {
      const erro = await erroDe(chamada());
      expect(erro.codigo).toBe("transicao_invalida");
      expect(erro.message).toBe(SEM_DURAVEL);
    }
  });

  it("409 sem detail numa leitura não fala em pedido recusado pelo estado", async () => {
    const erro = await erroDe(fonteComResposta(409, {}).eventos(ID));
    expect(erro.message).toBe("O servidor não oferece este dado agora.");
  });
});
