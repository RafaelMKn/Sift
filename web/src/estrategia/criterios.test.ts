import { describe, expect, it } from "vitest";
import { fraseDoCriterio } from "./criterios";

describe("frase do critério (issue 560)", () => {
  it.each([
    ["uf:um_de:RJ", "Estado: RJ"],
    ["uf:comeca_com:R", "Estado começa com R"],
    ["uf:presente", "Tem estado informado"],
    ["municipio_codigo:um_de:9001", "Município (código): 9001"],
    ["municipio_codigo:comeca_com:90", "Município (código) começa com 90"],
    ["municipio_codigo:presente", "Tem município informado"],
    ["cnae_principal:um_de:6204000", "Atividade principal (CNAE): 6204000"],
    [
      "cnae_principal:comeca_com:62",
      "Atividade principal (CNAE) começa com 62",
    ],
    ["cnae_principal:presente", "Tem atividade principal informada"],
    [
      "tipo_negocio:um_de:ecommerce,saas",
      "Tipo de negócio: E-commerce ou SaaS",
    ],
    ["tipo_negocio:comeca_com:e", "Tipo de negócio começa com e"],
    ["tipo_negocio:presente", "Tem tipo de negócio informado"],
    ["perfil_social:um_de:instagram/loja", "Rede social: instagram/loja"],
    [
      "perfil_social:comeca_com:instagram/",
      "Rede social começa com instagram/",
    ],
    ["perfil_social:presente", "Tem rede social"],
    ["telefone:um_de:5511900000000", "Telefone: 5511900000000"],
    ["telefone:comeca_com:5521", "Telefone começa com 5521"],
    ["telefone:presente", "Tem telefone"],
    ["email:um_de:contato@loja.example", "E-mail: contato@loja.example"],
    ["email:comeca_com:contato@", "E-mail começa com contato@"],
    ["email:presente", "Tem e-mail"],
  ])("%s: %s", (criterio, frase) => {
    expect(fraseDoCriterio(criterio)).toBe(frase);
  });

  it.each([
    ["uf:um_de:ES,RJ,SP", "Estado: ES, RJ ou SP"],
    ["uf:um_de:ES,RJ", "Estado: ES ou RJ"],
    // Só os dois primeiros `:` separam, e `comeca_com` é um valor só.
    ["email:comeca_com:a:b", "E-mail começa com a:b"],
    ["uf:comeca_com:R,S", "Estado começa com R,S"],
  ])("%s: %s", (criterio, frase) => {
    expect(fraseDoCriterio(criterio)).toBe(frase);
  });

  it.each([
    "campo_novo:um_de:x",
    "uf:igual_a:RJ",
    "uf:um_de",
    "uf",
    "",
    "email:presente:",
    "email:presente:x",
    "uf:um_de:",
    "uf:um_de:RJ,",
    "uf:um_de:,RJ",
    "uf:um_de:RJ, SP",
    "uf:um_de:RJ ",
    "uf:um_de: RJ",
    "uf:comeca_com:",
    "uf:um_de:\u0085RJ",
    "uf:um_de:RJ\u001c",
    " uf:um_de:RJ",
    "constructor:presente",
    "toString:um_de:x",
    "__proto__:presente",
    "uf:constructor:RJ",
    "tipo_negocio:um_de:ecommerce,novo",
    "tipo_negocio:um_de:constructor",
    "tipo_negocio:comeca_com:loja",
  ])("fora da forma, sem frase: %j", (criterio) => {
    expect(fraseDoCriterio(criterio)).toBeNull();
  });
});
