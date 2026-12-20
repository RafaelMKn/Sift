import { describe, expect, it } from "vitest";
import { combinacoesDe, type ErrosDoPlano, validarPlano } from "./validacao";

const BASE = { meta: 5, orcamento: 50, texto: "loja" };
const mais = (extra: Record<string, unknown>) => ({ ...BASE, ...extra });
const siglas = (n: number) =>
  Array.from({ length: n }, (_, i) =>
    String.fromCharCode(65 + Math.floor(i / 26), 65 + (i % 26)),
  );
const numeros = (n: number, digitos: number) =>
  Array.from({ length: n }, (_, i) => String(i + 1).padStart(digitos, "0"));

function erros(entrada: unknown): ErrosDoPlano {
  const r = validarPlano(entrada);
  if (r.ok) throw new Error("o plano deveria ser recusado");
  return r.erros;
}

function aceito(entrada: unknown) {
  const r = validarPlano(entrada);
  if (!r.ok) throw new Error(`recusado: ${JSON.stringify(r.erros)}`);
  return r.plano;
}

describe("regras do QueryPlan (discovery.md): cada uma recusa no cliente", () => {
  it("aceita o plano mínimo e preenche os padrões do contrato", () => {
    expect(aceito(BASE)).toEqual({
      texto: "loja",
      ufs: [],
      municipios: [],
      cnaes: [],
      tipos_negocio: [],
      icp: null,
      oferta: null,
      meta: 5,
      orcamento: 50,
      escopo: "ambas",
      exclusoes: [],
    });
  });

  it("recusa o plano vazio (sem texto e sem filtro)", () => {
    const e = erros({ meta: 1, orcamento: 1 });
    expect(e.texto).toContain("plano vazio");
    expect(erros({ meta: 1, orcamento: 1, texto: "   " }).texto).toContain(
      "plano vazio",
    );
  });

  it.each([
    ["ufs", { ufs: ["RJ"] }],
    ["municipios", { municipios: ["9001"] }],
    ["cnaes", { cnaes: ["4781400"] }],
    ["tipos_negocio", { tipos_negocio: ["clinica"] }],
  ])("um filtro (%s) basta para o plano não ser vazio", (_nome, filtro) => {
    expect(aceito({ meta: 1, orcamento: 1, ...filtro })).toBeTruthy();
  });

  it.each([
    [0, false],
    [1, true],
    [10_000, true],
    [10_001, false],
    [-1, false],
    [1.5, false],
    ["5", false],
    [Number.NaN, false],
    [true, false],
    [null, false],
  ])("meta %j: aceita=%s", (meta, esperado) => {
    const r = validarPlano(mais({ meta, orcamento: 1_000_000 }));
    expect(r.ok).toBe(esperado);
    if (!r.ok) expect(r.erros.meta).toMatch(/^`meta` deve /);
  });

  it("meta de 10.000 diz o limite em português na mensagem", () => {
    expect(erros(mais({ meta: 10_001, orcamento: 1_000_000 })).meta).toBe(
      "`meta` deve estar entre 1 e 10.000.",
    );
  });

  it.each([
    [0, false],
    [5, true],
    [1_000_000, true],
    [1_000_001, false],
    [2.5, false],
    ["50", false],
  ])("orçamento %j: aceita=%s", (orcamento, esperado) => {
    expect(validarPlano(mais({ meta: 5, orcamento })).ok).toBe(esperado);
  });

  it("orçamento menor que a meta é recusado, e igual é aceito", () => {
    expect(erros(mais({ meta: 10, orcamento: 9 })).orcamento).toBe(
      "`orcamento` não pode ser menor que `meta`.",
    );
    expect(validarPlano(mais({ meta: 10, orcamento: 10 })).ok).toBe(true);
  });

  it("meta e orçamento são obrigatórios", () => {
    const e = erros({ texto: "loja" });
    expect(e.meta).toBe("`meta` é obrigatório.");
    expect(e.orcamento).toBe("`orcamento` é obrigatório.");
  });

  it("não compara orçamento com meta quando um dos dois já está recusado", () => {
    const e = erros(mais({ meta: 0, orcamento: 5 }));
    expect(Object.keys(e)).toEqual(["meta"]);
  });

  describe("texto", () => {
    it("aceita 200 caracteres e recusa 201", () => {
      expect(validarPlano(mais({ texto: "a".repeat(200) })).ok).toBe(true);
      expect(erros(mais({ texto: "a".repeat(201) })).texto).toBe(
        "`texto` passa de 200 caracteres.",
      );
    });

    it("conta caracteres, não unidades UTF-16", () => {
      expect(validarPlano(mais({ texto: "😀".repeat(200) })).ok).toBe(true);
      expect(validarPlano(mais({ texto: "😀".repeat(201) })).ok).toBe(false);
    });

    it("colapsa espaços e normaliza em NFC antes de contar", () => {
      const plano = aceito(
        mais({ texto: "  Cl\u0069\u0301nica \t\n  odonto  " }),
      );
      expect(plano.texto).toBe("Clínica odonto");
      // 249 caracteres digitados, 200 depois de colapsar os espaços: cabe.
      const folgado = `${"a".repeat(100)}${" ".repeat(50)}${"a".repeat(99)}`;
      expect(aceito(mais({ texto: folgado })).texto).toHaveLength(200);
    });

    it.each(["\u0007", "a\u0000b", "a\u200bb", "\u202e"])(
      "recusa caractere de controle %j",
      (texto) => {
        expect(erros(mais({ texto })).texto).toBe(
          "`texto` tem caractere de controle.",
        );
      },
    );

    it("recusa o que não é texto", () => {
      expect(erros(mais({ texto: 5 })).texto).toBe(
        "`texto` deve ser um texto.",
      );
    });
  });

  describe("listas", () => {
    it.each([
      ["ufs", ["RJ", "SP"], ["rj"], ["RJX"], ["R"], ["R1"]],
      ["municipios", ["9001", "AB12"], [""], ["a-b"], ["a".repeat(17)], ["é"]],
      [
        "cnaes",
        ["4781400"],
        ["478140"],
        ["47814001"],
        ["478140a"],
        [" 4781400"],
      ],
      [
        "tipos_negocio",
        ["clinica", "saas"],
        ["padaria"],
        ["Clinica"],
        [""],
        ["outro "],
      ],
    ])(
      "%s: aceita o formato do contrato e recusa o resto",
      (campo, bom, ...ruins) => {
        expect(validarPlano(mais({ [campo]: bom })).ok).toBe(true);
        for (const ruim of ruins)
          expect(erros(mais({ [campo]: ruim }))[campo as "ufs"]).toBe(
            `\`${campo}\` tem valor fora do formato.`,
          );
      },
    );

    it("aceita municípios de 16 caracteres e recusa 17", () => {
      expect(validarPlano(mais({ municipios: ["a".repeat(16)] })).ok).toBe(
        true,
      );
      expect(validarPlano(mais({ municipios: ["a".repeat(17)] })).ok).toBe(
        false,
      );
    });

    it.each([
      ["ufs", siglas(21), siglas(20)],
      ["municipios", numeros(21, 4), numeros(20, 4)],
      ["cnaes", numeros(21, 7), numeros(20, 7)],
    ])("%s: no máximo 20 valores", (campo, demais, certo) => {
      // Os filtros juntos têm no máximo 64 combinações; aqui só um filtro varia.
      expect(validarPlano(mais({ [campo]: certo })).ok).toBe(true);
      expect(erros(mais({ [campo]: demais }))[campo as "ufs"]).toBe(
        `\`${campo}\` passa de 20 valores.`,
      );
    });

    it("tipos_negocio não passa de 5 valores distintos; repetição não conta", () => {
      expect(
        validarPlano(
          mais({ tipos_negocio: ["saas", "saas", "outro", "clinica"] }),
        ).ok,
      ).toBe(true);
    });

    it("exclusões: até 1.000, no formato cnpj:<14> ou osm:<tipo>:<id>", () => {
      const cnpjs = (n: number) =>
        Array.from(
          { length: n },
          (_, i) => `cnpj:${String(i).padStart(14, "0")}`,
        );
      expect(validarPlano(mais({ exclusoes: cnpjs(1000) })).ok).toBe(true);
      expect(erros(mais({ exclusoes: cnpjs(1001) })).exclusoes).toBe(
        "`exclusoes` passa de 1.000 valores.",
      );
      for (const bom of [
        "cnpj:90000001000191",
        "osm:node:1",
        "osm:way:123456",
        "osm:relation:9223372036854775807",
      ])
        expect(validarPlano(mais({ exclusoes: [bom] })).ok).toBe(true);
      for (const ruim of [
        "cnpj:123",
        "cnpj:9000000100019",
        "cnpj:900000010001911",
        "osm:node:0",
        "osm:node:01",
        "osm:poi:1",
        `osm:node:${"1".repeat(20)}`,
        "90000001000191",
        "osm:node:",
      ])
        expect(erros(mais({ exclusoes: [ruim] })).exclusoes).toBe(
          "`exclusoes` tem valor fora do formato.",
        );
    });

    it("recusa o que não é lista ou tem item que não é texto", () => {
      expect(erros(mais({ ufs: "RJ" })).ufs).toBe("`ufs` deve ser uma lista.");
      expect(erros(mais({ ufs: ["RJ", 3] })).ufs).toBe(
        "`ufs` deve ter só textos.",
      );
      expect(erros(mais({ ufs: null })).ufs).toBe("`ufs` deve ser uma lista.");
    });

    it("tira repetição e ordena", () => {
      const plano = aceito(
        mais({ ufs: ["SP", "RJ", "SP"], municipios: ["9002", "9001"] }),
      );
      expect(plano.ufs).toEqual(["RJ", "SP"]);
      expect(plano.municipios).toEqual(["9001", "9002"]);
    });
  });

  describe("icp e oferta (referências opacas)", () => {
    it.each(["icp", "oferta"])(
      "%s: ausente e nulo valem como ausente",
      (campo) => {
        expect(aceito(mais({ [campo]: null }))[campo as "icp"]).toBeNull();
        expect(aceito(mais({}))[campo as "icp"]).toBeNull();
      },
    );

    it.each(["icp", "oferta"])(
      "%s: vazio, longo demais e controle são recusados",
      (campo) => {
        const c = campo as "icp";
        expect(erros(mais({ [campo]: "" }))[c]).toBe(
          `\`${campo}\` não pode ser vazio (use ausente).`,
        );
        expect(erros(mais({ [campo]: "   " }))[c]).toContain(
          "não pode ser vazio",
        );
        expect(erros(mais({ [campo]: "a".repeat(201) }))[c]).toBe(
          `\`${campo}\` passa de 200 caracteres.`,
        );
        expect(validarPlano(mais({ [campo]: "a".repeat(200) })).ok).toBe(true);
        expect(erros(mais({ [campo]: "a\u0000" }))[c]).toContain("controle");
        expect(erros(mais({ [campo]: 7 }))[c]).toBe(
          `\`${campo}\` deve ser um texto.`,
        );
      },
    );
  });

  it.each([
    ["novas", true],
    ["conhecidas", true],
    ["ambas", true],
    ["todas", false],
    ["", false],
    [3, false],
  ])("escopo %j: aceita=%s", (escopo, esperado) => {
    const r = validarPlano(mais({ escopo }));
    expect(r.ok).toBe(esperado);
    if (!r.ok)
      expect(r.erros.escopo).toBe(
        "`escopo` deve ser um de: novas, conhecidas, ambas.",
      );
  });

  describe("combinações de filtros", () => {
    it("o produto dos filtros conta 1 para filtro vazio", () => {
      expect(
        combinacoesDe({
          ufs: [],
          municipios: [],
          cnaes: [],
          tipos_negocio: [],
        }),
      ).toBe(1);
      expect(
        combinacoesDe({
          ufs: ["RJ", "SP"],
          municipios: ["9001", "9002", "9003"],
          cnaes: [],
          tipos_negocio: ["saas"],
        }),
      ).toBe(6);
    });

    it("aceita 64 combinações e recusa 65", () => {
      const exatas = { ufs: siglas(8), municipios: numeros(8, 4) };
      expect(validarPlano(mais(exatas)).ok).toBe(true);
      const e = erros(mais({ ufs: siglas(5), municipios: numeros(13, 4) }));
      expect(e.filtros).toBe("`filtros` somam mais de 64 combinações.");
    });

    it("os quatro filtros juntos entram na conta", () => {
      expect(
        validarPlano(
          mais({
            ufs: siglas(4),
            municipios: numeros(4, 4),
            cnaes: numeros(2, 7),
            tipos_negocio: ["clinica", "saas"],
          }),
        ).ok,
      ).toBe(true); // 4 x 4 x 2 x 2 = 64
      expect(
        validarPlano(
          mais({
            ufs: siglas(4),
            municipios: numeros(4, 4),
            cnaes: numeros(2, 7),
            tipos_negocio: ["clinica", "saas", "outro"],
          }),
        ).ok,
      ).toBe(false); // 96
    });
  });

  describe("formato do plano", () => {
    it.each([null, undefined, [], "plano", 7])(
      "recusa %j como plano",
      (entrada) => {
        expect(erros(entrada).plano).toBe("`plano` deve ser um objeto.");
      },
    );

    it("recusa campo desconhecido", () => {
      expect(erros(mais({ prioridade: 1 })).plano).toBe(
        "`plano` tem campos desconhecidos.",
      );
    });
  });

  it("junta os erros de todos os campos, não só o primeiro", () => {
    const e = erros({
      meta: 0,
      orcamento: "x",
      ufs: ["rj"],
      escopo: "z",
      icp: "",
    });
    expect(Object.keys(e).sort()).toEqual(
      ["escopo", "icp", "meta", "orcamento", "ufs"].sort(),
    );
  });

  it("a mensagem nunca repete o valor recebido", () => {
    const segredo = "VALOR-SENSIVEL-123";
    const e = erros({
      meta: segredo,
      orcamento: 5,
      texto: `${segredo}\u0000`,
      ufs: [segredo],
      escopo: segredo,
      exclusoes: [segredo],
      icp: segredo.repeat(20),
    });
    expect(JSON.stringify(e)).not.toContain(segredo);
  });
});
