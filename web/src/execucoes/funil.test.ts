import { describe, expect, it } from "vitest";
import { DADOS_PADRAO } from "./fixtures";
import {
  agruparPorFonte,
  calcularFunil,
  chaveDeIdempotencia,
  fonteDoEvento,
  informaFonte,
  itensUnicos,
  maiorSequencia,
  mesclarEventos,
  SEM_FONTE,
} from "./funil";
import type { EventoDeExecucao, ItemDeTrabalho } from "./tipos";

const itensDe = (run: string) =>
  DADOS_PADRAO.itens.filter((i) => i.investigation_run_id === run);
const eventosDe = (run: string) =>
  DADOS_PADRAO.eventos.filter((e) => e.execucao_id === run);

describe("funil", () => {
  it("conta registros únicos quando a fixture repete um item", () => {
    const itens = itensDe("ex-rodando");
    expect(itens).toHaveLength(5);
    expect(new Set(itens.map(chaveDeIdempotencia)).size).toBe(4);
    expect(calcularFunil(itens)).toEqual({
      encontrados: 5,
      unicos: 4,
      investigados: 1,
      emExecucao: 1,
      pendentes: 1,
      falhos: 1,
      cancelados: 0,
    });
  });

  it("os estados somam os únicos, nunca os encontrados", () => {
    for (const run of [
      "ex-rodando",
      "ex-pausada",
      "ex-concluida",
      "ex-falhou",
    ]) {
      const f = calcularFunil(itensDe(run));
      const soma =
        f.pendentes + f.emExecucao + f.investigados + f.falhos + f.cancelados;
      expect(soma).toBe(f.unicos);
    }
  });

  it("na repetição vale o registro atualizado por último, em qualquer ordem", () => {
    const [a, b] = [
      { ...itensDe("ex-rodando")[1], estado: "pendente" as const },
      {
        ...itensDe("ex-rodando")[1],
        work_item_id: "outro-id",
        estado: "concluido" as const,
        atualizado_em: "2026-01-10T11:00:00Z",
      },
    ];
    expect(itensUnicos([a, b])[0].estado).toBe("concluido");
    expect(itensUnicos([b, a])[0].estado).toBe("concluido");
  });

  it("a chave não confunde campos que se somam ao mesmo texto", () => {
    const base = itensDe("ex-rodando")[0];
    const um: ItemDeTrabalho = { ...base, acao: "a b", recurso: "c" };
    const outro: ItemDeTrabalho = { ...base, acao: "a", recurso: "b c" };
    expect(chaveDeIdempotencia(um)).not.toBe(chaveDeIdempotencia(outro));
  });

  it("execução sem itens zera tudo", () => {
    expect(calcularFunil([])).toEqual({
      encontrados: 0,
      unicos: 0,
      investigados: 0,
      emExecucao: 0,
      pendentes: 0,
      falhos: 0,
      cancelados: 0,
    });
  });
});

describe("informaFonte", () => {
  it("só diz que há fonte quando algum evento traz um texto", () => {
    const semFonte = eventosDe("ex-pausada");
    expect(informaFonte([])).toBe(false);
    expect(informaFonte(semFonte)).toBe(false);
    expect(informaFonte([...semFonte, ...eventosDe("ex-rodando")])).toBe(true);
  });
});

describe("eventos", () => {
  const e = (sequencia: number, carga = {}): EventoDeExecucao => ({
    ...eventosDe("ex-rodando")[0],
    sequencia,
    carga,
  });

  it("mescla sem perder nem repetir, ordenando pela sequência", () => {
    const junto = mesclarEventos([e(1), e(3)], [e(2), e(3), e(4)]);
    expect(junto.map((x) => x.sequencia)).toEqual([1, 2, 3, 4]);
    expect(maiorSequencia(junto)).toBe(4);
    expect(maiorSequencia([])).toBe(0);
  });

  it("agrupa pela fonte da carga e cai em 'sem fonte' quando não há texto", () => {
    expect(fonteDoEvento(e(1))).toBe(SEM_FONTE);
    expect(fonteDoEvento(e(1, { fonte: 3 }))).toBe(SEM_FONTE);
    expect(fonteDoEvento(e(1, { fonte: "  " }))).toBe(SEM_FONTE);
    const grupos = agruparPorFonte(eventosDe("ex-rodando"));
    expect(grupos.map((g) => [g.fonte, g.eventos.length])).toEqual([
      ["fonte-sintetica-a", 2],
      ["fonte-sintetica-b", 1],
      [SEM_FONTE, 1],
    ]);
  });
});
