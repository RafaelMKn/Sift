// Paridade com o `QueryPlan` (#182, L-005): a mesma tabela de casos é lida aqui,
// contra `validarPlano`, e em tests/discovery/test_discovery_paridade_web.py,
// contra o `QueryPlan` real. Aceitar ou recusar diferente quebra um dos dois.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { paraEntrada, VALORES_INICIAIS } from "./formulario";
import { validarPlano } from "./validacao";

interface Caso {
  nome: string;
  entrada: unknown;
  aceito: boolean;
  campo?: string;
  tambem?: string[];
  /** Issue do servidor: o `QueryPlan` de hoje aceita o que o cliente recusa. */
  servidor_aceita?: string;
  normalizado?: Record<string, unknown>;
}

const CASOS: Caso[] = JSON.parse(
  readFileSync(resolve("src", "prospeccao", "paridade-plano.json"), "utf8"),
);
const doLaudo = (nome: string) => {
  const caso = CASOS.find((c) => c.nome === nome);
  if (!caso) throw new Error(`caso ${nome} não está na tabela`);
  return caso;
};

describe("validarPlano dá o veredito do QueryPlan para cada caso da tabela", () => {
  it("a tabela tem casos aceitos e recusados e nomes únicos", () => {
    expect(CASOS.length).toBeGreaterThan(100);
    expect(new Set(CASOS.map((c) => c.nome)).size).toBe(CASOS.length);
    expect(CASOS.some((c) => c.aceito)).toBe(true);
    expect(CASOS.some((c) => !c.aceito)).toBe(true);
  });

  it.each(CASOS.map((c, i) => [`${String(i).padStart(3, "0")} ${c.nome}`, c]))(
    "%s",
    (_nome, caso) => {
      const resultado = validarPlano(caso.entrada);
      if (caso.aceito) {
        expect(resultado.ok).toBe(true);
        if (!resultado.ok) return;
        for (const [campo, esperado] of Object.entries(caso.normalizado ?? {}))
          expect(
            resultado.plano[campo as keyof typeof resultado.plano],
          ).toEqual(esperado);
        return;
      }
      expect(resultado.ok).toBe(false);
      if (resultado.ok) return;
      expect(Object.keys(resultado.erros).sort()).toEqual(
        [caso.campo, ...(caso.tambem ?? [])].sort(),
      );
    },
  );
});

const LISTAS = ["ufs", "municipios", "cnaes", "exclusoes"] as const;
const CONHECIDOS = new Set<string>([
  ...LISTAS,
  "texto",
  "meta",
  "orcamento",
  "escopo",
  "tipos_negocio",
]);
const textos = (v: unknown) => (v === undefined ? [] : v) as string[];
const itemDeFormulario = (x: unknown) =>
  typeof x === "string" && x !== "" && !/[\s,;]/u.test(x);
const inteiroOuAusente = (v: unknown) => v === undefined || Number.isInteger(v);

/** Entrada que o formulário consegue produzir: listas de itens sem separador e números inteiros. */
function cabeNoFormulario(e: Record<string, unknown>): boolean {
  const listas = LISTAS.every((campo) => {
    const v = textos(e[campo]);
    return Array.isArray(v) && v.every(itemDeFormulario);
  });
  const outros =
    (e.texto === undefined || typeof e.texto === "string") &&
    (e.escopo === undefined || e.escopo === "ambas") &&
    (e.tipos_negocio === undefined || Array.isArray(e.tipos_negocio));
  return (
    listas &&
    outros &&
    Object.keys(e).every((c) => CONHECIDOS.has(c)) &&
    inteiroOuAusente(e.meta) &&
    inteiroOuAusente(e.orcamento)
  );
}

function comoFormulario(entrada: unknown) {
  if (typeof entrada !== "object" || entrada === null || Array.isArray(entrada))
    return null;
  const e = entrada as Record<string, unknown>;
  if (!cabeNoFormulario(e)) return null;
  return {
    ...VALORES_INICIAIS,
    texto: (e.texto as string | undefined) ?? "",
    ufs: textos(e.ufs).join(" "),
    municipios: textos(e.municipios).join(" "),
    cnaes: textos(e.cnaes).join(" "),
    exclusoes: textos(e.exclusoes).join(" "),
    tipos_negocio: (e.tipos_negocio ?? []) as never[],
    meta: e.meta === undefined ? "" : String(e.meta),
    orcamento: e.orcamento === undefined ? "" : String(e.orcamento),
  };
}

describe("o caminho do formulário não muda o veredito (sem conversão de caixa nem de dígitos)", () => {
  const doFormulario = CASOS.flatMap((caso) => {
    const valores = comoFormulario(caso.entrada);
    return valores ? [[caso.nome, caso, valores] as const] : [];
  });

  it("a maior parte da tabela passa pelo formulário", () => {
    expect(doFormulario.length).toBeGreaterThan(60);
  });

  it.each(doFormulario)("%s", (_nome, caso, valores) => {
    const direto = validarPlano(caso.entrada);
    const pelaTela = validarPlano(paraEntrada(valores));
    expect(pelaTela.ok).toBe(direto.ok);
    if (!direto.ok && !pelaTela.ok)
      expect(Object.keys(pelaTela.erros).sort()).toEqual(
        Object.keys(direto.erros).sort(),
      );
  });

  it("CNAE com dígitos arabo-índicos digitado é recusado: o cliente só aceita 0-9 (#185)", () => {
    const valores = {
      ...VALORES_INICIAIS,
      texto: "loja",
      cnaes: "١٢٣٤٥٦٧",
      meta: "5",
      orcamento: "50",
    };
    const resultado = validarPlano(paraEntrada(valores));
    expect(resultado.ok).toBe(false);
    if (!resultado.ok) expect(Object.keys(resultado.erros)).toEqual(["cnaes"]);
  });

  it.each(["ß", "rj", "Rj", "ÉÉ"])(
    "UF %s digitada é recusada, sem virar maiúscula",
    (uf) => {
      const resultado = validarPlano(
        paraEntrada({
          ...VALORES_INICIAIS,
          ufs: uf,
          meta: "5",
          orcamento: "50",
        }),
      );
      expect(resultado.ok).toBe(false);
      if (!resultado.ok) expect(Object.keys(resultado.erros)).toEqual(["ufs"]);
    },
  );

  it("os casos do laudo estão na tabela", () => {
    const cnae = doLaudo("cnae com digitos arabe-indicos");
    expect([cnae.aceito, cnae.servidor_aceita]).toEqual([false, "#185"]);
    const eszett = doLaudo("uf eszett (vira SS so em maiusculas)");
    expect([eszett.aceito, eszett.servidor_aceita]).toEqual([false, undefined]);
  });
});
