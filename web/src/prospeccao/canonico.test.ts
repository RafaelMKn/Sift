import { describe, expect, it } from "vitest";
import { canonico, sha256Ascii, sha256DoPlano } from "./canonico";
import { validarPlano } from "./validacao";

// Valores produzidos por `QueryPlan(...).canonico()` e `.sha256` (Python), sobre
// o plano equivalente, no commit do contrato desta parte.
const CASOS = [
  {
    entrada: {
      meta: 5,
      orcamento: 50,
      texto: "Clínica  odontológica",
      ufs: ["RJ"],
      cnaes: ["8630504"],
      tipos_negocio: ["clinica"],
      icp: "icp-exemplo",
      escopo: "novas",
      exclusoes: ["cnpj:90000001000191"],
    },
    canonico:
      '{"cnaes":["8630504"],"escopo":"novas","exclusoes":["cnpj:90000001000191"],"icp":"icp-exemplo","meta":5,"municipios":[],"oferta":null,"orcamento":50,"texto":"Cl\\u00ednica odontol\\u00f3gica","tipos_negocio":["clinica"],"ufs":["RJ"],"versao_plano":1}',
    sha256: "a57186c9060c7124d5ebd05fca4460cb51ac2aa422521b80ebf512947d6c13a8",
  },
  {
    entrada: { meta: 1, orcamento: 1, texto: "loja" },
    canonico:
      '{"cnaes":[],"escopo":"ambas","exclusoes":[],"icp":null,"meta":1,"municipios":[],"oferta":null,"orcamento":1,"texto":"loja","tipos_negocio":[],"ufs":[],"versao_plano":1}',
    sha256: "49ca2b40752bd40d9305f4d308a466e1fed15702e00a67cee3eba7d8ebc6233b",
  },
  {
    entrada: {
      meta: 10,
      orcamento: 100,
      ufs: ["SP", "RJ", "RJ"],
      municipios: ["9002", "9001"],
      oferta: "oferta-exemplo",
      exclusoes: ["osm:node:123", "cnpj:90000002000100"],
    },
    canonico:
      '{"cnaes":[],"escopo":"ambas","exclusoes":["cnpj:90000002000100","osm:node:123"],"icp":null,"meta":10,"municipios":["9001","9002"],"oferta":"oferta-exemplo","orcamento":100,"texto":"","tipos_negocio":[],"ufs":["RJ","SP"],"versao_plano":1}',
    sha256: "510ff0ca345c5189c8142c32cb5dd787384cc46e5df6972977ea84d43c617947",
  },
];

describe("serialização canônica e hash do plano", () => {
  it.each(CASOS)(
    "dá o mesmo JSON e o mesmo SHA-256 que o QueryPlan do Python ($sha256)",
    ({ entrada, canonico: esperado, sha256 }) => {
      const resultado = validarPlano(entrada);
      if (!resultado.ok) throw new Error("plano de referência recusado");
      expect(canonico(resultado.plano)).toBe(esperado);
      expect(sha256DoPlano(resultado.plano)).toBe(sha256);
    },
  );

  it("o SHA-256 confere com os vetores conhecidos, também com mais de um bloco", () => {
    expect(sha256Ascii("")).toBe(
      "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    );
    expect(sha256Ascii("abc")).toBe(
      "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
    );
    expect(
      sha256Ascii("abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq"),
    ).toBe("248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1");
  });

  it("planos equivalentes têm o mesmo hash", () => {
    const a = validarPlano({
      meta: 3,
      orcamento: 9,
      ufs: ["SP", "RJ"],
      texto: "a  b",
    });
    const b = validarPlano({
      meta: 3,
      orcamento: 9,
      ufs: ["RJ", "SP", "RJ"],
      texto: "a b",
    });
    if (!a.ok || !b.ok) throw new Error("recusado");
    expect(sha256DoPlano(a.plano)).toBe(sha256DoPlano(b.plano));
  });
});
