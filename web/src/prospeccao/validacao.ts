// Validação do plano no cliente, com as mesmas regras de `QueryPlan` em
// src/raio_x/discovery/plano.py. Ela dá a resposta rápida por campo; não
// substitui a do servidor, que continua sendo a que vale. A mensagem diz o
// campo e a regra, nunca o valor recebido (como o contrato).

import {
  CAMPOS_DO_PLANO,
  type CampoDoPlano,
  ESCOPOS,
  type Escopo,
  FILTROS,
  LIMITES,
  type QueryPlan,
  TIPOS_NEGOCIO,
  type TipoNegocio,
} from "./tipos";

/** `filtros` é o limite de combinações; `plano` é o formato do objeto todo. */
export type CampoComErro = CampoDoPlano | "filtros" | "plano";
export type ErrosDoPlano = Partial<Record<CampoComErro, string>>;

export type ResultadoDaValidacao =
  | { ok: true; plano: QueryPlan }
  | { ok: false; erros: ErrosDoPlano };

class Recusa extends Error {}

/**
 * Os formatos do contrato, com a âncora que o `fullmatch` do Python faz sozinho.
 * O `\d` do `re` do Python, em texto, é qualquer dígito Unicode (categoria Nd);
 * aqui é `\p{Nd}` com a flag `u`. Trocar por `[0-9]` recusaria o que o servidor aceita.
 */
export const PADROES = {
  cnae: /^\p{Nd}{7}$/u,
  uf: /^[A-Z]{2}$/,
  municipio: /^[0-9A-Za-z]{1,16}$/,
  exclusao:
    /^(?:cnpj:\p{Nd}{14}|osm:(?:node|way|relation):[1-9]\p{Nd}{0,18})$/u,
};
// Os espaços de `str.split()` do Python; `\s` do JS difere em \x1c-\x1f, \x85 e \ufeff.
const ESPACOS =
  // biome-ignore lint/suspicious/noControlCharactersInRegex: são os espaços de `str.split()` do Python, que incluem \x1c-\x1f
  /[\t\n\v\f\r\x1c-\x20\x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/gu;
const CONTROLE = /\p{C}/u;

const numero = (n: number) => n.toLocaleString("pt-BR");
const tamanho = (texto: string) => [...texto].length;

function recusar(motivo: string): never {
  throw new Recusa(motivo);
}

function textoNormalizado(valor: unknown, maximo: number): string {
  if (typeof valor !== "string") recusar("deve ser um texto");
  const texto = valor
    .normalize("NFC")
    .split(ESPACOS)
    .filter((parte) => parte !== "")
    .join(" ");
  if (tamanho(texto) > maximo) recusar(`passa de ${numero(maximo)} caracteres`);
  if (CONTROLE.test(texto)) recusar("tem caractere de controle");
  return texto;
}

function referencia(valor: unknown): string | null {
  if (valor === null || valor === undefined) return null;
  const texto = textoNormalizado(valor, LIMITES.referencia);
  if (!texto) recusar("não pode ser vazio (use ausente)");
  return texto;
}

/** Ordem por ponto de código, como o `sorted` do Python; `.sort()` do JS ordena por unidade UTF-16. */
const porPontoDeCodigo = (a: string, b: string) => {
  const [x, y] = [[...a], [...b]];
  for (let i = 0; i < Math.min(x.length, y.length); i++) {
    const diferenca = (x[i]?.codePointAt(0) ?? 0) - (y[i]?.codePointAt(0) ?? 0);
    if (diferenca !== 0) return diferenca;
  }
  return x.length - y.length;
};

function conjunto(
  valor: unknown,
  aceita: (v: string) => boolean,
  maximo: number = LIMITES.valores,
): string[] {
  if (!Array.isArray(valor)) recusar("deve ser uma lista");
  if (!valor.every((v) => typeof v === "string")) recusar("deve ter só textos");
  const itens = [...new Set<string>(valor)].sort(porPontoDeCodigo);
  if (itens.length > maximo) recusar(`passa de ${numero(maximo)} valores`);
  if (!itens.every(aceita)) recusar("tem valor fora do formato");
  return itens;
}

function inteiro(valor: unknown, maximo: number): number {
  if (typeof valor !== "number" || !Number.isInteger(valor))
    recusar("deve ser um inteiro");
  if (valor < 1 || valor > maximo)
    recusar(`deve estar entre 1 e ${numero(maximo)}`);
  return valor;
}

function escopo(valor: unknown): Escopo {
  if (
    typeof valor !== "string" ||
    !(ESCOPOS as readonly string[]).includes(valor)
  )
    recusar(`deve ser um de: ${ESCOPOS.join(", ")}`);
  return valor as Escopo;
}

const NORMALIZADORES: {
  [C in CampoDoPlano]: (valor: unknown) => QueryPlan[C];
} = {
  texto: (v) => textoNormalizado(v, LIMITES.texto),
  ufs: (v) => conjunto(v, (x) => PADROES.uf.test(x)),
  municipios: (v) => conjunto(v, (x) => PADROES.municipio.test(x)),
  cnaes: (v) => conjunto(v, (x) => PADROES.cnae.test(x)),
  tipos_negocio: (v) =>
    conjunto(v, (x) =>
      (TIPOS_NEGOCIO as readonly string[]).includes(x),
    ) as TipoNegocio[],
  icp: referencia,
  oferta: referencia,
  meta: (v) => inteiro(v, LIMITES.meta),
  orcamento: (v) => inteiro(v, LIMITES.orcamento),
  escopo,
  exclusoes: (v) =>
    conjunto(v, (x) => PADROES.exclusao.test(x), LIMITES.exclusoes),
};

const PADRAO: Record<CampoDoPlano, unknown> = {
  texto: "",
  ufs: [],
  municipios: [],
  cnaes: [],
  tipos_negocio: [],
  icp: null,
  oferta: null,
  meta: undefined,
  orcamento: undefined,
  escopo: "ambas",
  exclusoes: [],
};
const OBRIGATORIOS: readonly CampoDoPlano[] = ["meta", "orcamento"];

/** Quantas consultas por página o produto dos filtros pede ao catálogo. */
export function combinacoesDe(
  plano: Pick<QueryPlan, (typeof FILTROS)[number]>,
): number {
  return FILTROS.reduce((total, f) => total * Math.max(1, plano[f].length), 1);
}

function mensagem(campo: CampoComErro, motivo: string): string {
  return `\`${campo}\` ${motivo}.`;
}

function normalizarCampos(dados: Record<string, unknown>) {
  const plano: Record<string, unknown> = {};
  const erros: ErrosDoPlano = {};
  for (const campo of CAMPOS_DO_PLANO) {
    if (!(campo in dados) && OBRIGATORIOS.includes(campo)) {
      erros[campo] = mensagem(campo, "é obrigatório");
      continue;
    }
    try {
      plano[campo] = NORMALIZADORES[campo](
        campo in dados ? dados[campo] : PADRAO[campo],
      );
    } catch (e) {
      if (!(e instanceof Recusa)) throw e;
      erros[campo] = mensagem(campo, e.message);
    }
  }
  return { plano, erros };
}

function regrasEntreCampos(
  plano: Record<string, unknown>,
  erros: ErrosDoPlano,
) {
  const p = plano as unknown as QueryPlan;
  if ("meta" in plano && "orcamento" in plano && p.orcamento < p.meta)
    erros.orcamento = mensagem("orcamento", "não pode ser menor que `meta`");
  const filtros = FILTROS.every((f) => f in plano);
  if (!filtros || !("texto" in plano)) return;
  if (!(p.texto || FILTROS.some((f) => p[f].length)))
    erros.texto = mensagem(
      "texto",
      "ou algum filtro é obrigatório (plano vazio)",
    );
  else if (combinacoesDe(p) > LIMITES.combinacoes)
    erros.filtros = mensagem(
      "filtros",
      `somam mais de ${LIMITES.combinacoes} combinações`,
    );
}

/**
 * Valida e normaliza (texto em NFC e sem espaços repetidos, listas sem repetição e
 * em ordem). Devolve todos os erros por campo, não só o primeiro.
 */
export function validarPlano(entrada: unknown): ResultadoDaValidacao {
  if (typeof entrada !== "object" || entrada === null || Array.isArray(entrada))
    return {
      ok: false,
      erros: { plano: mensagem("plano", "deve ser um objeto") },
    };
  const dados = entrada as Record<string, unknown>;
  const conhecidos: readonly string[] = CAMPOS_DO_PLANO;
  if (Object.keys(dados).some((c) => !conhecidos.includes(c)))
    return {
      ok: false,
      erros: { plano: mensagem("plano", "tem campos desconhecidos") },
    };
  const { plano, erros } = normalizarCampos(dados);
  regrasEntreCampos(plano, erros);
  return Object.keys(erros).length
    ? { ok: false, erros }
    : { ok: true, plano: plano as unknown as QueryPlan };
}
