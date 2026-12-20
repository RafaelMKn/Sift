import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { criarFonteDeFixtures } from "./fixtures";
import {
  CAMPOS_DO_PLANO,
  ESCOPOS,
  FILTROS,
  LIMITES,
  SITUACOES,
  TIPOS_NEGOCIO,
} from "./tipos";
import { PADROES } from "./validacao";

const raiz = (...partes: string[]) => resolve("..", ...partes);
const ler = (...partes: string[]) => readFileSync(raiz(...partes), "utf8");
const doc = ler("docs", "engenharia", "discovery.md");
const prospeccao_md = ler("docs", "engenharia", "prospeccao.md");
const plano_py = ler("src", "raio_x", "discovery", "plano.py");
const modelo_py = ler("src", "raio_x", "catalogo", "modelo.py");
const descoberta_py = ler("src", "raio_x", "discovery", "descoberta.py");
const candidato_py = ler("src", "raio_x", "discovery", "candidato.py");
const resolucao_py = ler("src", "raio_x", "discovery", "resolucao.py");

const codigos = (texto: string) =>
  [...texto.matchAll(/`([^`]+)`/g)].map((m) => m[1]);

/** Campos de uma dataclass: linhas `nome: tipo` do corpo, antes do primeiro método e fora do docstring. */
function camposDaClasse(fonte: string, classe: string): string[] {
  const corpo = fonte.split(new RegExp(`^class ${classe}\\b.*$`, "m"))[1];
  const campos: string[] = [];
  let emDocstring = false;
  for (const linha of corpo.split("\n").slice(1)) {
    if (/^\S/.test(linha)) break;
    const aspas = (linha.match(/"""/g) ?? []).length;
    const dentro = emDocstring;
    if (aspas % 2 === 1) emDocstring = !emDocstring;
    if (dentro || aspas > 0) continue;
    if (/^ {4}(def |@)/.test(linha)) break;
    const achado = /^ {4}([a-z_0-9]+): /.exec(linha);
    if (achado) campos.push(achado[1]);
  }
  return campos;
}

const constante = (fonte: string, nome: string): number => {
  const achado = new RegExp(`^${nome} = ([\\d_]+)$`, "m").exec(fonte);
  if (!achado) throw new Error(`constante ${nome} não encontrada`);
  return Number(achado[1].replaceAll("_", ""));
};

const tupla = (fonte: string, nome: string): string[] => {
  const achado = new RegExp(`^${nome} = \\(([^)]*)\\)`, "m").exec(fonte);
  if (!achado) throw new Error(`tupla ${nome} não encontrada`);
  return [...achado[1].matchAll(/"([^"]+)"/g)].map((m) => m[1]);
};

/** O padrão como o cliente o escreve: `\d` do Python só vale como `[0-9]` com `re.ASCII` (#185). */
const padrao = (nome: string): string => {
  const achado = new RegExp(
    `^${nome} = re\\.compile\\(r"(.*?)"(, re\\.ASCII)?\\)$`,
    "m",
  ).exec(plano_py);
  if (!achado) throw new Error(`padrão ${nome} não encontrado`);
  const [, fonte, ascii] = achado;
  if (fonte.includes("\\d") && !ascii)
    throw new Error(
      `padrão ${nome} usa \\d sem re.ASCII: aceita dígito Unicode`,
    );
  return fonte.replaceAll("\\d", "[0-9]");
};

function tabelaDoPlano(): string[] {
  const secao = doc.split("\n## QueryPlan\n")[1].split("\n## ")[0];
  return secao
    .split("\n")
    .filter((l) => l.startsWith("| `"))
    .flatMap((l) => codigos(l.split("|")[1]));
}

describe("os tipos conferem com docs/engenharia/discovery.md", () => {
  it("a lista de campos do plano é a da tabela do documento", () => {
    expect([...CAMPOS_DO_PLANO].sort()).toEqual(tabelaDoPlano().sort());
    expect(CAMPOS_DO_PLANO).toHaveLength(11);
  });

  it("e a do QueryPlan em Python", () => {
    expect([...CAMPOS_DO_PLANO].sort()).toEqual(
      camposDaClasse(plano_py, "QueryPlan").sort(),
    );
  });

  it("os filtros em lista são os que o plano multiplica", () => {
    const match = /^_FILTROS = \(([^)]*)\)/m.exec(plano_py);
    expect([...FILTROS]).toEqual(
      [...(match?.[1] ?? "").matchAll(/"([^"]+)"/g)].map((m) => m[1]),
    );
  });

  it("os limites são os do Python", () => {
    expect(LIMITES).toEqual({
      texto: constante(plano_py, "MAX_TEXTO"),
      referencia: constante(plano_py, "MAX_REFERENCIA"),
      valores: constante(plano_py, "MAX_VALORES"),
      exclusoes: constante(plano_py, "MAX_EXCLUSOES"),
      combinacoes: constante(plano_py, "MAX_COMBINACOES"),
      meta: constante(plano_py, "MAX_META"),
      orcamento: constante(plano_py, "MAX_ORCAMENTO"),
      pagina: constante(descoberta_py, "MAX_PAGINA"),
    });
  });

  it("e aparecem no documento", () => {
    for (const trecho of [
      "até 200 caracteres",
      "de 1 a 10.000",
      "de 1 a 1.000.000",
      "no máximo 20 valores",
      "1.000 nas exclusões",
      "no máximo 64 combinações",
      "O tamanho vai de 1 a 1.000",
    ])
      expect(doc).toContain(trecho);
  });

  it("escopos, tipos de negócio e situações são os do código", () => {
    expect([...ESCOPOS]).toEqual(tupla(plano_py, "ESCOPOS"));
    expect([...TIPOS_NEGOCIO]).toEqual(tupla(modelo_py, "TIPOS_NEGOCIO"));
    expect([...SITUACOES]).toEqual(tupla(resolucao_py, "SITUACOES"));
    for (const e of ESCOPOS) expect(doc).toContain(`\`${e}\``);
  });

  it("os formatos de UF, município, CNAE e exclusão são os do Python, com dígito só ASCII", () => {
    // Sem `re.ASCII`, o `\d` do Python aceitaria dígito Unicode (#185): `padrao` falha.
    const ancorado = (nome: string) => `^${padrao(nome)}$`;
    expect(PADROES.cnae.source).toBe(ancorado("_CNAE"));
    expect(PADROES.uf.source).toBe(ancorado("_UF"));
    expect(PADROES.municipio.source).toBe(ancorado("_MUNICIPIO"));
    expect(PADROES.exclusao.source).toBe(`^(?:${padrao("_EXCLUSAO")})$`);
    for (const p of Object.values(PADROES)) expect(p.flags).toBe("");
  });

  it("as regras de recusa citadas no documento existem", () => {
    for (const trecho of [
      "Plano sem texto e sem filtro é recusado (plano vazio)",
      "não menor que `meta`",
      "`icp`, `oferta`",
    ])
      expect(doc).toContain(trecho);
  });
});

describe("candidato, resolução, contagens e prévia conferem com o contrato", () => {
  async function previa() {
    const fonte = criarFonteDeFixtures();
    const { prospecting_run_id } = await fonte.criar(
      {
        texto: "",
        ufs: ["RJ"],
        municipios: [],
        cnaes: [],
        tipos_negocio: [],
        icp: null,
        oferta: null,
        meta: 20,
        orcamento: 100,
        escopo: "ambas",
        exclusoes: [],
      },
      { meta: 20, orcamento: 100 },
    );
    return fonte.lerPrevia(prospecting_run_id, { tamanho: 100 });
  }

  it("os campos do candidato e da origem são os do Python", async () => {
    const { itens } = await previa();
    const candidato = itens[0].candidato;
    expect(Object.keys(candidato).sort()).toEqual(
      camposDaClasse(candidato_py, "Candidato").sort(),
    );
    expect(Object.keys(candidato.origens[0]).sort()).toEqual(
      camposDaClasse(candidato_py, "Origem").sort(),
    );
  });

  it("os campos da resolução e do candidato resolvido são os do Python", async () => {
    const { itens } = await previa();
    const { candidato, resolucao } = itens[0];
    expect(Object.keys({ candidato, resolucao }).sort()).toEqual(
      camposDaClasse(resolucao_py, "CandidatoResolvido").sort(),
    );
    expect(Object.keys(itens[0].resolucao).sort()).toEqual(
      camposDaClasse(resolucao_py, "Resolucao").sort(),
    );
  });

  it("contagens e recusas são as da descoberta", async () => {
    const { contagens, recusas } = await previa();
    expect(Object.keys(contagens).sort()).toEqual(
      camposDaClasse(descoberta_py, "Contagens").sort(),
    );
    expect(recusas.length).toBeGreaterThan(0);
    expect(Object.keys(recusas[0]).sort()).toEqual(
      camposDaClasse(descoberta_py, "Recusa").sort(),
    );
  });

  it("a prévia tem os campos da Descoberta e da PaginaDeCandidatos, mais os da prospecção que o documento da API define", async () => {
    const dePagina = camposDaClasse(descoberta_py, "PaginaDeCandidatos");
    const deDescoberta = camposDaClasse(descoberta_py, "Descoberta");
    const campos = Object.keys(await previa());
    const daApi = campos.filter(
      (c) => ![...dePagina, ...deDescoberta].includes(c),
    );
    for (const campo of daApi)
      expect(prospeccao_md, campo).toContain(`\`${campo}\``);
    for (const campo of ["itens", "proximo", "total", "contagens", "recusas"])
      expect(campos).toContain(campo);
  });

  it("os códigos de aviso e de recusa usados nas fixtures estão no documento", () => {
    for (const codigo of [
      "catalogo:osm_nao_consultado_com_cnae",
      "catalogo:filtro_nao_aplicado:texto",
      "registro_nao_normalizado",
      "cnpj_invalido",
      "orcamento_esgotado",
    ])
      expect(doc).toContain(codigo);
  });
});
