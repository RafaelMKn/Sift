import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { ROTULO_EVENTO } from "./rotulos";
import {
  ESTADOS_EXECUCAO,
  ESTADOS_ITEM,
  ESTADOS_TERMINAIS,
  type EstadoExecucao,
  PEDIDOS,
  TRANSICOES,
} from "./tipos";

const lerDoc = (nome: string) =>
  readFileSync(resolve("..", "docs", "engenharia", nome), "utf8");
const doc = lerDoc("execucao.md");

const codigos = (texto: string) =>
  [...texto.matchAll(/`([a-z_]+)`/g)].map((m) => m[1]);

/** Linhas da tabela "De | Para" da máquina de estados do documento. */
function tabelaDeTransicoes(): Array<[string[], string[]]> {
  const secao = doc
    .split("## Máquina de estados da InvestigationRun")[1]
    .split("\nRegras que decorrem")[0];
  return secao
    .split("\n")
    .filter((linha) => linha.startsWith("| `"))
    .map((linha) => linha.split("|").map((c) => c.trim()))
    .map(([, de, para]) => [codigos(de), codigos(para)]);
}

function estadosDoItem(): string[] {
  const secao = doc.split("### `work_item`")[1].split("### `run_event`")[0];
  const linha = secao.split("\n").find((l) => l.startsWith("- `estado`:"));
  return codigos((linha ?? "").replace("- `estado`:", ""));
}

describe("tipos conferem com docs/engenharia/execucao.md", () => {
  it("estados da execução: a lista do documento é a do código", () => {
    const doDoc = tabelaDeTransicoes().flatMap(([de]) => de);
    expect(doDoc.sort()).toEqual([...ESTADOS_EXECUCAO].sort());
  });

  it("estados do item de trabalho: a lista do documento é a do código", () => {
    expect(estadosDoItem().sort()).toEqual([...ESTADOS_ITEM].sort());
  });

  it("as transições do código são exatamente as 14 do documento", () => {
    const doDoc: Record<string, string[]> = {};
    for (const [de, para] of tabelaDeTransicoes())
      for (const estado of de)
        doDoc[estado] = para.filter((p) => p !== "nenhum");
    expect(doDoc).toEqual(
      Object.fromEntries(
        Object.entries(TRANSICOES).map(([de, para]) => [de, [...para]]),
      ),
    );
    expect(Object.values(TRANSICOES).flat()).toHaveLength(14);
  });

  it("os terminais do código são os estados sem saída", () => {
    const semSaida = ESTADOS_EXECUCAO.filter((e) => TRANSICOES[e].length === 0);
    expect([...ESTADOS_TERMINAIS].sort()).toEqual([...semSaida].sort());
  });

  it("todo pedido de controle é uma transição que o contrato permite", () => {
    for (const pares of Object.values(PEDIDOS))
      for (const [de, para] of pares)
        expect(TRANSICOES[de as EstadoExecucao]).toContain(para);
  });

  it("meta, orcamento e lidos são nomes do QueryPlan documentado", () => {
    const discovery = lerDoc("discovery.md");
    for (const nome of ["meta", "orcamento", "lidos"])
      expect(discovery).toContain(`\`${nome}\``);
  });
});

describe("campos do RunEvent e do WorkItem", () => {
  it("os campos usados existem no documento", () => {
    for (const campo of [
      "sequencia",
      "evento",
      "ts",
      "carga",
      "acao",
      "recurso",
      "escopo",
      "resultado_parcial",
      "tentativas",
      "limite_tentativas",
      "motivo",
      "terminada_em",
      "iniciada_em",
      "criada_em",
      "tipo_origem",
      "prospecting_run_id",
    ])
      expect(doc).toContain(`\`${campo}\``);
  });
});

describe("rotas de eventos, itens e funil", () => {
  it("os eventos com rótulo são os da tabela da carga em observabilidade.md", () => {
    const tabela = lerDoc("observabilidade.md")
      .split("## Carga que a API de tarefas expõe")[1]
      .split("\n## ")[0];
    const doDoc = tabela
      .split("\n")
      .filter((l) => l.startsWith("| `"))
      .map((l) => codigos(l.split("|")[1])[0]);
    expect(doDoc).toHaveLength(12);
    expect(doDoc.sort()).toEqual(Object.keys(ROTULO_EVENTO).sort());
  });

  it("o filtro dos itens e o funil usam os cinco estados do documento", () => {
    const secao = lerDoc("execucao-tarefas.md").split(
      "## Eventos, itens e duplicar",
    )[1];
    const linhaDe = (inicio: string) =>
      secao.split("\n").find((l) => l.startsWith(inicio)) ?? "";
    const filtro = linhaDe("**Itens.**").split("`estado` aceita")[1];
    expect(codigos(filtro.split(";")[0]).sort()).toEqual(
      [...ESTADOS_ITEM].sort(),
    );
    for (const estado of ESTADOS_ITEM)
      expect(linhaDe("**Funil.**")).toContain(`"${estado}"`);
  });
});
