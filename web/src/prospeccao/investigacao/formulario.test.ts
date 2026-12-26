// As contas do formulário (#357, critérios 1 e 2): cada domínio aceito tem um recusado que
// difere em um detalhe, e a mesma coisa vale para os limites.
import { describe, expect, it } from "vitest";
import { conferirDominio, FRASES_DO_SITE } from "./dominio";
import type { EmpresaEscolhida } from "./empresas";
import {
  BYTES_POR_MB,
  conferirLimites,
  conferirSites,
  conferirTodosOsSites,
  limitesIniciais,
  sitesIniciais,
} from "./formulario";

describe("critério 2: domínio", () => {
  it("a regra com curinga inclui a base, mas respeita a exceção", () => {
    const base = "kobe.jp";
    expect(conferirDominio(base).ok).toBe(false);
    expect(conferirDominio(`example.${base}`).ok).toBe(false);
    expect(conferirDominio(`example.loja.${base}`).ok).toBe(true);
    expect(conferirDominio(`city.${base}`).ok).toBe(true);
  });

  it.each([
    ["empresa.example", "empresa.example"],
    ["www.empresa.example", "www.empresa.example"],
    ["  EMPRESA.Example  ", "empresa.example"],
    ["empresa.example.", "empresa.example"],
    ["loja-1.empresa.example", "loja-1.empresa.example"],
    ["123.example", "123.example"],
    ["pão.example", "xn--po-sia.example"],
    ["１２３.example", "123.example"],
    ["İstanbul.example", "xn--istanbul-o0e.example"],
    [`${"a".repeat(63)}.example`, `${"a".repeat(63)}.example`],
  ])("aceita %j como %s", (valor, dominio) => {
    expect(conferirDominio(valor)).toEqual({ ok: true, dominio });
  });

  it.each([
    ["https://empresa.example", "endereco"],
    ["http:empresa.example", "endereco"],
    ["empresa.example/", "endereco"],
    ["empresa.example/contato", "endereco"],
    ["empresa.example:8080", "endereco"],
    ["empresa.example?x=1", "endereco"],
    ["empresa.example#a", "endereco"],
    ["pessoa:chave@empresa.example", "endereco"],
    ["pessoa@empresa.example", "email"],
    ["empresa .example", "espaco"],
    ["empresa.example outra.example", "espaco"],
    ["empresa", "final"],
    ["localhost", "final"],
    ["192.0.2.10", "ip"],
    ["3221225994", "ip"],
    ["[2001:db8::1]", "endereco"],
    ["-empresa.example", "invalido"],
    ["empresa-.example", "invalido"],
    ["empresa..example", "invalido"],
    [".example", "invalido"],
    ["empresa_1.example", "invalido"],
    ["empresa,example", "invalido"],
    ["empresa%2e.example", "invalido"],
    ["１９２.０.２.１０", "ip"],
    ["empresa。example", "invalido"],
    ["empresa\u0000.example", "invalido"],
    ["empresa\u200b.example", "invalido"],
    [`${"a".repeat(64)}.example`, "invalido"],
    [`${"a.".repeat(125)}example`, "invalido"],
  ] as const)(
    "recusa %j (%s), sem repetir o valor na frase",
    (valor, motivo) => {
      expect(conferirDominio(valor)).toEqual({
        ok: false,
        erro: FRASES_DO_SITE[motivo],
      });
      expect(FRASES_DO_SITE[motivo]).not.toContain(valor);
    },
  );
});

const empresa = (
  identidade: string,
  sugestao: EmpresaEscolhida["sugestao"] = null,
): EmpresaEscolhida => ({
  identidade,
  investigation_run_id: `inv-${identidade}`,
  nome: null,
  municipio: null,
  uf: null,
  sugestao,
});

describe("sites de cada empresa", () => {
  it("campo vazio não é erro, repetido conta uma vez", () => {
    expect(conferirSites(["", "a.example", " A.example ", ""])).toEqual({
      erros: [null, null, null, null],
      dominios: ["a.example"],
    });
  });

  it("conta quem fica sem site e quem mantém a sugestão", () => {
    const sugestao = { dominio: "b.example", doOpenStreetMap: true };
    const lista = [
      empresa("a"),
      empresa("b", sugestao),
      empresa("c", sugestao),
    ];
    const digitados = new Map(sitesIniciais(lista)).set("c", ["outra.example"]);
    expect(conferirTodosOsSites(lista, digitados)).toEqual({
      erros: new Map(),
      sites: [
        { identidade: "b", dominios: ["b.example"] },
        { identidade: "c", dominios: ["outra.example"] },
      ],
      semSite: 1,
      sugeridos: 1,
    });
  });
});

describe("limites: a pessoa confirma ou reduz", () => {
  const sugestao = { acoes: 8000, bytes: 10 * BYTES_POR_MB + 7, tokens: 200 };
  const com = (extra: Partial<ReturnType<typeof limitesIniciais>>) =>
    conferirLimites({ ...limitesIniciais(sugestao), ...extra }, sugestao);

  it("sem mexer, confirma a sugestão exata", () => {
    expect(com({})).toEqual({ ok: true, limites: sugestao });
  });

  it.each([
    [{ acoes: "1" }, { ...sugestao, acoes: 1 }],
    [{ acoes: "8.000" }, sugestao],
    [{ acoes: " 7999 " }, { ...sugestao, acoes: 7999 }],
    [{ dados: "9" }, { ...sugestao, bytes: 9 * BYTES_POR_MB }],
    [{ tokens: "0" }, { ...sugestao, tokens: 0 }],
  ])("aceita %j", (extra, limites) => {
    expect(com(extra)).toEqual({ ok: true, limites });
  });

  it.each([
    [{ acoes: "8001" }, "acoes", /O máximo é 8\.000/],
    [{ acoes: "0" }, "acoes", /de 1 a 8\.000/],
    [{ acoes: "" }, "acoes", /de 1 a 8\.000/],
    [{ acoes: "1,5" }, "acoes", /número inteiro/],
    [{ acoes: "80.00" }, "acoes", /número inteiro/],
    [{ acoes: "-1" }, "acoes", /número inteiro/],
    [{ acoes: "1e3" }, "acoes", /número inteiro/],
    [{ acoes: "１２" }, "acoes", /número inteiro/],
    [{ dados: "11" }, "dados", /O máximo é 10/],
    [{ dados: "0" }, "dados", /de 1 a 10/],
    [{ tokens: "201" }, "tokens", /O máximo é 200/],
    [{ tokens: "x" }, "tokens", /de 0 a 200/],
  ])("recusa %j", (extra, campo, frase) => {
    const conferido = com(extra);
    expect(conferido).toEqual({
      ok: false,
      erros: { [campo]: expect.stringMatching(frase) },
    });
  });
});
