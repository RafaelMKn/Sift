// O cliente das rotas da investigação (contrato da #325): caminho, corpo, leitura tolerante e
// uma frase por código de erro. O `fetch` é falso e os dados são sintéticos.
import { describe, expect, it, vi } from "vitest";
import {
  CODIGOS_DA_INVESTIGACAO,
  ErroDaInvestigacao,
  FRASES_DE_ERRO,
} from "./erros";
import { criarFonteDaInvestigacao } from "./http";
import type { PedidoDeInicio } from "./tipos";

const PEDIDO: PedidoDeInicio = {
  confirmacao_orcamento: { acoes: 8, bytes: 10_485_760, tokens: 0 },
  sites: [{ identidade: "osm:node-1", dominios: ["empresa.example"] }],
};

function com(status: number, corpo: unknown) {
  const buscar = vi.fn(
    async (_entrada: string, _init?: RequestInit) =>
      new Response(typeof corpo === "string" ? corpo : JSON.stringify(corpo), {
        status,
      }),
  );
  return { buscar, fonte: criarFonteDaInvestigacao(buscar) };
}

const codigoDe = async (pedido: Promise<unknown>) => {
  const erro = await pedido.then(
    () => null,
    (e: unknown) => e,
  );
  return erro instanceof ErroDaInvestigacao ? erro.codigo : erro;
};

describe("iniciar", () => {
  it("manda o corpo do contrato, com o id escapado no caminho", async () => {
    const { buscar, fonte } = com(201, { criada: true });
    await expect(fonte.iniciar("a/b", PEDIDO)).resolves.toEqual({
      criada: true,
      sites_gravados: null,
    });
    expect(buscar).toHaveBeenCalledTimes(1);
    const [caminho, init] = buscar.mock.calls[0];
    expect(caminho).toBe("/api/prospeccoes/a%2Fb/investigacao");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual(PEDIDO);
  });

  it.each([
    [201, { criada: true, sites_gravados: 1 }, true, 1],
    [200, { criada: false, sites_gravados: 0 }, false, 0],
    [200, { criada: false, sites_gravados: "2" }, false, null],
    [201, {}, true, null],
    [201, null, true, null],
  ])("%i com %j: criada é %s e sites gravados, %j", async (...caso) => {
    const [status, corpo, criada, sites_gravados] = caso;
    const { fonte } = com(status, corpo);
    await expect(fonte.iniciar("p", PEDIDO)).resolves.toEqual({
      criada,
      sites_gravados,
    });
  });

  it.each(Object.entries(CODIGOS_DA_INVESTIGACAO))(
    "%s (%i) tem frase própria, sem o texto do servidor",
    async (codigo, status) => {
      const { fonte, buscar } = com(status, {
        detail: { codigo, mensagem: "TEXTO-INTERNO" },
      });
      const erro = await fonte.iniciar("p", PEDIDO).catch((e: Error) => e);
      expect(erro).toBeInstanceOf(ErroDaInvestigacao);
      expect(erro).toHaveProperty(
        "message",
        FRASES_DE_ERRO[codigo as keyof typeof CODIGOS_DA_INVESTIGACAO],
      );
      expect(String(erro)).not.toMatch(/TEXTO-INTERNO|_/);
      expect(buscar).toHaveBeenCalledTimes(1);
    },
  );

  it.each([
    [404, { detail: "Not Found" }],
    [409, { detail: { codigo: "codigo_novo" } }],
    [422, { detail: [{ msg: "campo" }] }],
    [500, "<html>"],
    [204, { criada: true }],
  ])("%i com %j é resposta que a tela não conhece", async (status, corpo) => {
    const buscar = async () =>
      status === 204
        ? new Response(null, { status })
        : new Response(JSON.stringify(corpo), { status });
    const fonte = criarFonteDaInvestigacao(buscar);
    expect(await codigoDe(fonte.iniciar("p", PEDIDO))).toBe(
      "resposta_inesperada",
    );
  });

  it("um código que só o cliente usa, vindo do servidor, não vira falta de rede", async () => {
    const { fonte } = com(500, { detail: { codigo: "sem_resposta" } });
    expect(await codigoDe(fonte.iniciar("p", PEDIDO))).toBe(
      "resposta_inesperada",
    );
    const semRede = criarFonteDaInvestigacao(() =>
      Promise.reject(new TypeError("rede")),
    );
    expect(await codigoDe(semRede.iniciar("p", PEDIDO))).toBe("sem_resposta");
  });
});

describe("lerOrcamento", () => {
  const LIMITES = { acoes: 80, bytes: 104_857_600, tokens: 2_000_000 };
  const COMPLETO = {
    candidatos: 10,
    sugestao: LIMITES,
    ia_com_limite: true,
    confirmado: null,
    leitura_ativa: true,
  };

  it("lê o corpo do contrato, com o id escapado, antes e depois de confirmar", async () => {
    const { buscar, fonte } = com(200, COMPLETO);
    await expect(fonte.lerOrcamento("a/b")).resolves.toEqual(COMPLETO);
    expect(buscar.mock.calls[0][0]).toBe("/api/prospeccoes/a%2Fb/investigacao");
    expect(buscar.mock.calls[0][1]?.method ?? "GET").toBe("GET");
    const depois = { ...COMPLETO, confirmado: { ...LIMITES, acoes: 5 } };
    await expect(com(200, depois).fonte.lerOrcamento("p")).resolves.toEqual(
      depois,
    );
  });

  it.each([
    ["corpo vazio", {}],
    ["sugestão sem os tokens", { sugestao: { acoes: 8, bytes: 10 } }],
    ["sugestão sem ações", { sugestao: { ...LIMITES, acoes: 0 } }],
    ["sugestão sem dados", { sugestao: { ...LIMITES, bytes: 0 } }],
    ["número em texto", { sugestao: { ...LIMITES, acoes: "80" } }],
  ])("%s: não completa a sugestão", async (_, corpo) => {
    await expect(com(200, corpo).fonte.lerOrcamento("p")).resolves.toEqual({
      candidatos: null,
      sugestao: null,
      ia_com_limite: null,
      confirmado: null,
      leitura_ativa: false,
    });
  });

  it("confirmação sem um dos limites não parece falta de confirmação", async () => {
    const { fonte } = com(200, { ...COMPLETO, confirmado: { acoes: 8 } });
    await expect(fonte.lerOrcamento("p")).resolves.toMatchObject({
      confirmado: "incompleto",
    });
  });

  it.each([
    [404, "prospeccao_inexistente"],
    [409, "prospeccao_nao_selecionada"],
    [503, "investigacao_indisponivel"],
  ])("%i %s tem a frase dele", async (status, codigo) => {
    const { fonte } = com(status, { detail: { codigo } });
    expect(await codigoDe(fonte.lerOrcamento("p"))).toBe(codigo);
  });

  it("corpo que não é objeto é resposta que a tela não conhece", async () => {
    const { fonte } = com(200, []);
    expect(await codigoDe(fonte.lerOrcamento("p"))).toBe("resposta_inesperada");
  });
});

describe("listar", () => {
  it("pede 50 por página e manda o cursor como veio", async () => {
    const { buscar, fonte } = com(200, { itens: [], proximo: null, total: 0 });
    await fonte.listar("p", null);
    await fonte.listar("p", "a b&c");
    expect(buscar.mock.calls.map(([caminho]) => caminho)).toEqual([
      "/api/prospeccoes/p/investigacoes?limite=50",
      "/api/prospeccoes/p/investigacoes?limite=50&depois=a+b%26c",
    ]);
  });

  it("lê o item sem estado e conta o que veio sem id", async () => {
    const { fonte } = com(200, {
      itens: [
        { id: "a", estado_execucao: "rodando" },
        { id: "b" },
        { estado_execucao: "rodando" },
        null,
      ],
    });
    const pagina = await fonte.listar("p", null);
    expect(pagina.itens.map((i) => [i.investigation_run_id, i.estado])).toEqual(
      [
        ["a", "rodando"],
        ["b", "desconhecido"],
      ],
    );
    expect(pagina).toMatchObject({ ilegiveis: 2, proximo: null, total: null });
  });

  it.each([
    ["sem itens", {}],
    ["lista solta", []],
    ["cursor de outro tipo", { itens: [], proximo: 3 }],
    ["cursor que não anda", { itens: [], proximo: "c1" }],
  ])("%s é resposta que a tela não conhece", async (_, corpo) => {
    const { fonte } = com(200, corpo);
    expect(await codigoDe(fonte.listar("p", "c1"))).toBe("resposta_inesperada");
  });
});
