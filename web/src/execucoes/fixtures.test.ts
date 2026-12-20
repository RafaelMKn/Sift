import { describe, expect, it } from "vitest";
import { criarFonteDeFixtures, DADOS_PADRAO } from "./fixtures";
import { ErroFonte } from "./fonte";
import {
  type AcaoDeTransicao,
  ESTADO_DESCONHECIDO,
  type EstadoExecucao,
  type Execucao,
  TRANSICOES,
} from "./tipos";

/** Invariantes de execucao.md que valem para qualquer execução devolvida pela fonte. */
function invariantes(e: Execucao) {
  if (e.estado === ESTADO_DESCONHECIDO)
    throw new Error("fixture com estado desconhecido");
  const terminal = TRANSICOES[e.estado].length === 0;
  expect(e.terminada_em !== null).toBe(terminal);
  if (e.terminada_em !== null) expect(e.terminada_em >= e.criada_em).toBe(true);
  if (!terminal) expect(e.motivo).toBeNull();
}

describe("dados sintéticos", () => {
  it("usam só domínios reservados e nenhum e-mail", () => {
    const texto = JSON.stringify(DADOS_PADRAO);
    const hosts = [...texto.matchAll(/[a-z0-9-]+(?:\.[a-z0-9-]+)+/g)].map(
      (m) => m[0],
    );
    expect(hosts.length).toBeGreaterThan(0);
    for (const host of hosts) expect(host).toMatch(/\.test$/);
    expect(texto).not.toContain("@");
  });

  it("cada execução tem sequência de eventos contínua a partir de 1", () => {
    for (const run of new Set(DADOS_PADRAO.eventos.map((e) => e.execucao_id))) {
      const sequencias = DADOS_PADRAO.eventos
        .filter((e) => e.execucao_id === run)
        .map((e) => e.sequencia);
      expect(sequencias).toEqual(sequencias.map((_, i) => i + 1));
    }
  });

  it("terminada_em e motivo só existem nos estados terminais", () => {
    for (const e of DADOS_PADRAO.execucoes) invariantes(e);
  });
});

describe("fonte de fixtures", () => {
  it("pausa uma execução rodando em dois passos do contrato e registra o evento", async () => {
    const fonte = criarFonteDeFixtures();
    const antes = await fonte.eventos("ex-rodando");
    const depois = await fonte.pausar("ex-rodando");
    expect(depois.estado).toBe("pausando");
    const novos = await fonte.eventos("ex-rodando", antes.length);
    expect(novos.map((e) => e.sequencia)).toEqual([antes.length + 1]);
  });

  it("recusa transição fora do contrato sem mudar o estado", async () => {
    const fonte = criarFonteDeFixtures();
    await expect(fonte.retomar("ex-rodando")).rejects.toMatchObject({
      codigo: "transicao_invalida",
    });
    expect((await fonte.detalhar("ex-rodando")).execucao.estado).toBe(
      "rodando",
    );
  });

  it("recusa id desconhecido em todos os métodos de leitura e controle", async () => {
    const fonte = criarFonteDeFixtures();
    for (const chamada of [
      () => fonte.detalhar("nada"),
      () => fonte.eventos("nada"),
      () => fonte.pausar("nada"),
      () => fonte.duplicar("nada"),
    ])
      await expect(chamada()).rejects.toBeInstanceOf(ErroFonte);
  });

  it("duplicar cria uma execução nova na fila, sem alterar a original", async () => {
    const fonte = criarFonteDeFixtures();
    const nova = await fonte.duplicar("ex-concluida");
    expect(nova.estado).toBe("na_fila");
    expect(nova.investigation_run_id).not.toBe("ex-concluida");
    expect((await fonte.listar()).length).toBe(
      DADOS_PADRAO.execucoes.length + 1,
    );
    expect((await fonte.detalhar("ex-concluida")).execucao.estado).toBe(
      "concluida",
    );
  });

  it.each([
    ["ex-na-fila", "na_fila"],
    ["ex-pausada", "pausada"],
  ])(
    "cancelar %s (%s) termina a execução e grava o instante do término",
    async (id) => {
      const fonte = criarFonteDeFixtures();
      const antes = await fonte.eventos(id);
      const resposta = await fonte.cancelar(id);
      expect(resposta.estado).toBe("cancelada");
      expect(resposta.terminada_em).not.toBeNull();
      invariantes(resposta);

      // O instante é o do evento de cancelamento, e a releitura devolve o mesmo.
      const [cancelamento] = await fonte.eventos(id, antes.length);
      expect(cancelamento.evento).toBe("execucao_cancelada");
      expect(resposta.terminada_em).toBe(cancelamento.ts);
      const lida = (await fonte.detalhar(id)).execucao;
      expect(lida).toEqual(resposta);
      expect(await fonte.listar()).toContainEqual(resposta);
    },
  );

  it("cancelar uma execução rodando só termina quando ela chegar a cancelada", async () => {
    const fonte = criarFonteDeFixtures();
    const resposta = await fonte.cancelar("ex-rodando");
    expect(resposta.estado).toBe("cancelando");
    expect(resposta.terminada_em).toBeNull();
    invariantes(resposta);
  });

  it.each<[AcaoDeTransicao, string, EstadoExecucao]>([
    ["pausar", "ex-na-fila", "pausada"],
    ["pausar", "ex-rodando", "pausando"],
    ["retomar", "ex-pausada", "na_fila"],
    ["cancelar", "ex-na-fila", "cancelada"],
    ["cancelar", "ex-pausada", "cancelada"],
    ["cancelar", "ex-rodando", "cancelando"],
  ])(
    "depois de %s em %s (-> %s) as invariantes valem na resposta e na releitura",
    async (acao, id, destino) => {
      const fonte = criarFonteDeFixtures();
      const resposta = await fonte[acao](id);
      expect(resposta.estado).toBe(destino);
      invariantes(resposta);
      for (const e of await fonte.listar()) invariantes(e);
      invariantes((await fonte.detalhar(id)).execucao);
    },
  );

  it("cada fonte começa dos dados originais, sem vazar estado entre elas", async () => {
    const a = criarFonteDeFixtures();
    await a.pausar("ex-rodando");
    const b = criarFonteDeFixtures();
    expect((await b.detalhar("ex-rodando")).execucao.estado).toBe("rodando");
  });
});
