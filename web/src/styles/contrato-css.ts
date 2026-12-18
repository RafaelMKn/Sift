import { parseSync } from "vite";

export interface Violacao {
  arquivo: string;
  linha: number;
  regra: string;
  trecho: string;
}

const COR_LITERAL = /#[\da-f]{3,8}\b|\b(?:rgba?|hsla?)\s*\(/gi;
// Cores também entram indiretamente em valores de imagem (gradientes) e filtro (drop-shadow).
const PROPRIEDADES_COM_COR = new Set([
  "color",
  "background",
  "background-image",
  "outline",
  "fill",
  "stroke",
  "box-shadow",
  "text-shadow",
  "text-decoration",
  "text-emphasis",
  "text-stroke",
  "column-rule",
  "caret",
  "filter",
  "backdrop-filter",
  "mask",
  "mask-image",
  "mask-border",
  "mask-border-source",
  "mask-box-image",
  "mask-box-image-source",
  "list-style",
  "list-style-image",
  "shape-outside",
  "content",
]);
const BORDA_COM_COR =
  /^border(?:-(?:top|right|bottom|left|block(?:-start|-end)?|inline(?:-start|-end)?|image(?:-source)?))?$/;
const DECLARACAO_CSS = /[{;]\s*([\w-]+)\s*:([^;{}]*)(?=[;}])/g;
const TEXTO_CSS =
  /"(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*'|\burl\(\s*(?:"(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*'|(?:\\[\s\S]|[^)\\])*)\s*\)/gi;
const PALAVRA_CSS = /[#\w-]+/g;
const FUNCAO_DE_COR = /(?<![#\w-])(?:oklch|oklab|lab|lch|hwb|color)\(/gi;
// <named-color> de CSS Color, sem os valores especiais admitidos pelo contrato.
const CORES_NOMEADAS = new Set(
  `
  aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown burlywood
  cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray
  darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen
  darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue
  firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew
  hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan
  lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray
  lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine mediumblue mediumorchid
  mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream
  mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen paleturquoise
  palevioletred papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red rosybrown royalblue saddlebrown
  salmon sandybrown seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue
  tan teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen
`
    .trim()
    .split(/\s+/),
);
const COR_HERDADA = /#(?:9b6afa|7c4df5)\b/gi;
const ROXO_ANTIGO = /^#(?:673ac7|572daf|5930ac)$/i;
const FONTE_HERDADA = /\bGeorgia\b/gi;
const MARCA_ANTIGA = /Appmax|Raio-X 360/gi;
const BREAKPOINT_ANTIGO =
  /@media[^{]*?\(\s*max-width\s*:\s*(?:860|560|1100)px\s*\)/gi;
const BREAKPOINT_VALOR = /max-width\s*:\s*(?:860|560|1100)px/i;
const DECLARACAO_DE_TEMPO =
  /(?<![\w-])(?:transition|animation)(?:-duration|-delay)?\s*:[^;}]*/gi;
const DURACAO_LITERAL = /(?<![\w.-])(?:\d+\.?\d*|\.\d+)m?s\b/gi;
const BLOCO_CSS = /\{([^{}]*)\}/g;
const OUTLINE_DESATIVADO =
  /(?:^|;)\s*(outline\s*:\s*(?:none|0)(?:\s*!\s*important)?)(?=\s*(?:;|$))/gi;
const SOMBRA_DE_FOCO =
  /^\s*box-shadow\s*:\s*var\(\s*--ds-glow-focus\s*\)(?:\s*!\s*important)?\s*$/i;
// Variáveis do vocabulário antigo (C1 do contrato); só os tokens --ds-* existem.
const VARIAVEIS_ANTIGAS = [
  "cta",
  "cta-strong",
  "brand",
  "p50",
  "p100",
  "p200",
  "p300",
  "p700",
  "p900",
  "ink",
  "ink-soft",
  "ink-muted",
  "heading",
  "body",
  "muted",
  "field",
  "gray-light",
  "line",
  "bg",
  "white",
  "pix",
  "ok",
  "ok-bg",
  "warn",
  "warn-bg",
  "err",
  "err-bg",
  "info",
  "info-bg",
  "display",
  "sans",
  "mono",
  "r-card",
  "r-panel",
  "r-box",
  "r-field",
  "shadow",
  "side-w",
];
const VARIAVEL_ANTIGA = new RegExp(
  `(?<![\\w-])--(?:${VARIAVEIS_ANTIGAS.join("|")})(?![\\w-])`,
  "g",
);
const BLOCOS_DE_TOKENS = [
  /^:root\s*\{[^}]*\}/m,
  /^:root\[data-theme="preto"\]\s*\{[^}]*\}/m,
];

/** Troca texto por espaços, preservando posições e quebras de linha. */
function apagar(texto: string): string {
  return texto.replace(/[^\n]/g, " ");
}

function semComentarios(texto: string): string {
  return texto.replace(/\/\*[\s\S]*?\*\//g, apagar);
}

function linhaDe(texto: string, indice: number): number {
  return texto.slice(0, indice).split("\n").length;
}

function intervalosDeTokens(
  nome: string,
  texto: string,
): Array<[number, number]> {
  if (!/(^|\/)global\.css$/.test(nome)) return [];
  return BLOCOS_DE_TOKENS.flatMap((re) => {
    const m = re.exec(texto);
    return m ? [[m.index, m.index + m[0].length] as [number, number]] : [];
  });
}

type ValorDeCor = { valor: string; inicio: number };

function aceitaCor(prop: string): boolean {
  if (prop.startsWith("--")) return true;
  const nome = prop.toLowerCase().replace(/^-(?:webkit|moz|ms|o)-/, "");
  return (
    nome.endsWith("-color") ||
    PROPRIEDADES_COM_COR.has(nome) ||
    BORDA_COM_COR.test(nome)
  );
}

function* valoresCss(texto: string): Generator<ValorDeCor> {
  for (const decl of texto
    .replace(TEXTO_CSS, apagar)
    .matchAll(DECLARACAO_CSS)) {
    if (!aceitaCor(decl[1])) continue;
    yield {
      valor: decl[2],
      inicio: decl.index + decl[0].length - decl[2].length,
    };
  }
}

type NoTsx = {
  type: string;
  start: number;
  name?: NoTsx | string;
  value?: NoTsx | string;
  expression?: NoTsx;
  properties?: NoTsx[];
  key?: NoTsx;
};

function* atributosTsx(no: unknown): Generator<NoTsx> {
  if (!no || typeof no !== "object") return;
  if ("type" in no && no.type === "JSXAttribute") {
    yield no as NoTsx;
    return;
  }
  for (const filho of Object.values(no)) yield* atributosTsx(filho);
}

function* valoresTsx(nome: string, texto: string): Generator<ValorDeCor> {
  const propriedade = (n?: NoTsx) =>
    n?.type === "Identifier" || n?.type === "JSXIdentifier" ? n.name : n?.value;
  for (const atributo of atributosTsx(parseSync(nome, texto).program)) {
    const chave = propriedade(atributo.name as NoTsx);
    const no = atributo.value as NoTsx | undefined;
    const valor = no?.type === "JSXExpressionContainer" ? no.expression : no;
    const pares =
      chave === "style" && valor?.type === "ObjectExpression"
        ? (valor.properties
            ?.filter((p) => p.type === "Property")
            .map((p) => [propriedade(p.key), p.value] as const) ?? [])
        : [[chave, valor] as const];
    for (const [prop, literal] of pares) {
      if (
        typeof prop !== "string" ||
        !literal ||
        typeof literal === "string" ||
        literal.type !== "Literal"
      )
        continue;
      if (!aceitaCor(prop.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`)))
        continue;
      if (typeof literal.value !== "string") continue;
      yield {
        valor: literal.value.replace(TEXTO_CSS, apagar),
        inicio: literal.start + 1,
      };
    }
  }
}

export function varrerCss(nome: string, texto: string): Violacao[] {
  const limpo = semComentarios(texto);
  const tokens = intervalosDeTokens(nome, limpo);
  const dentroDosTokens = (indice: number) =>
    tokens.some(([ini, fim]) => indice >= ini && indice < fim);
  const violacoes: Violacao[] = [];
  const registrar = (indice: number, regra: string, trecho: string) =>
    violacoes.push({
      arquivo: nome,
      linha: linhaDe(texto, indice),
      regra,
      trecho,
    });

  const herdadas = new Set(
    [...limpo.matchAll(COR_HERDADA)].map((m) => m.index),
  );
  for (const m of limpo.matchAll(COR_LITERAL)) {
    if (dentroDosTokens(m.index)) continue;
    if (ROXO_ANTIGO.test(m[0])) registrar(m.index, "cor-herdada", m[0]);
    else if (!herdadas.has(m.index)) registrar(m.index, "cor-literal", m[0]);
  }
  for (const m of limpo.matchAll(COR_HERDADA))
    registrar(m.index, "cor-herdada", m[0]);
  for (const m of limpo.matchAll(VARIAVEL_ANTIGA))
    registrar(m.index, "variavel-antiga", m[0]);
  for (const m of texto.matchAll(MARCA_ANTIGA))
    registrar(m.index, "marca", m[0]);
  for (const m of limpo.matchAll(BREAKPOINT_ANTIGO)) {
    // biome-ignore lint/style/noNonNullAssertion: o padrão sempre casa neste ponto
    registrar(m.index, "breakpoint-antigo", BREAKPOINT_VALOR.exec(m[0])![0]);
  }
  for (const decl of limpo.matchAll(DECLARACAO_DE_TEMPO)) {
    const semVar = decl[0].replace(/var\([^)]*\)/g, (v) =>
      " ".repeat(v.length),
    );
    for (const t of semVar.matchAll(DURACAO_LITERAL)) {
      if (parseFloat(t[0]) !== 0)
        registrar(decl.index + t.index, "duracao-literal", t[0]);
    }
  }
  const valores = nome.endsWith(".css")
    ? valoresCss(limpo)
    : nome.endsWith(".tsx")
      ? valoresTsx(nome, texto)
      : [];
  for (const { valor, inicio } of valores) {
    if (dentroDosTokens(inicio)) continue;
    for (const m of valor.matchAll(FUNCAO_DE_COR))
      registrar(inicio + m.index, "cor-literal", m[0]);
    for (const m of valor.matchAll(PALAVRA_CSS)) {
      if (CORES_NOMEADAS.has(m[0].toLowerCase()))
        registrar(inicio + m.index, "cor-literal", m[0]);
    }
  }
  if (nome.endsWith(".css")) {
    for (const m of limpo.matchAll(FONTE_HERDADA)) {
      if (!dentroDosTokens(m.index)) registrar(m.index, "fonte-herdada", m[0]);
    }
    for (const bloco of limpo.matchAll(BLOCO_CSS)) {
      // Uma sombra decorativa não substitui o anel de foco.
      const sombra = bloco[1]
        .split(";")
        .reverse()
        .find((d) => /^\s*box-shadow\s*:/i.test(d));
      if (sombra && SOMBRA_DE_FOCO.test(sombra)) continue;
      for (const m of bloco[1].matchAll(OUTLINE_DESATIVADO)) {
        registrar(
          bloco.index + 1 + m.index + m[0].indexOf(m[1]),
          "foco-sem-substituto",
          m[1],
        );
      }
    }
  }
  return violacoes.sort((a, b) => a.linha - b.linha);
}
