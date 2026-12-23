import { expect, it } from "vitest";
import {
  cnae,
  cnpj,
  dia,
  enderecoWeb,
  municipio,
  rotuloDaFonte,
  rotuloDaOrigemDoApelido,
  rotuloDoContato,
  rotuloDoRecurso,
  situacao,
} from "./rotulos";

it("formata só o que tem a forma esperada; o resto sai como veio", () => {
  expect(cnpj("15740317000131")).toBe("15.740.317/0001-31");
  expect(cnpj("15740317")).toBe("15.740.317");
  expect(cnpj("1574")).toBe("1574");
  expect(cnae("4781400")).toBe("4781-4/00");
  expect(cnae("47.81-4")).toBe("47.81-4");
  expect(municipio("6001")).toBe("Código 6001");
  expect(municipio("Niterói")).toBe("Niterói");
  expect(situacao("ativa")).toBe("Ativa");
});

it("dá nome à fonte conhecida e mostra a desconhecida como veio", () => {
  expect(rotuloDaFonte("rfb")).toBe("Receita Federal");
  expect(rotuloDaFonte("fonte_nova")).toBe("fonte_nova");
  expect(rotuloDaFonte(null)).toBe("Fonte não registrada");
  expect(rotuloDaFonte("https://www.example.com/contato?a=1#b")).toBe(
    "www.example.com/contato",
  );
  expect(rotuloDaFonte("https://www.example.com/")).toBe("www.example.com");
  expect(rotuloDaOrigemDoApelido("nome_fantasia")).toBe("Nome fantasia");
  expect(rotuloDaOrigemDoApelido("osm")).toBe("OpenStreetMap");
  expect(rotuloDoContato("email")).toBe("E-mail");
  expect(rotuloDoContato("outro")).toBe("outro");
  expect(rotuloDoRecurso("dominio")).toBe("Domínio");
  expect(rotuloDoRecurso("outro")).toBe("outro");
});

it("só http e https são endereço", () => {
  expect(enderecoWeb("HTTPS://example.com/a")?.href).toBe(
    "https://example.com/a",
  );
  for (const valor of [
    "javascript:alert(1)",
    "data:text/html,x",
    "//example.com",
    "example.com",
    "https://",
  ])
    expect(enderecoWeb(valor)).toBeNull();
});

it("a data é o dia em UTC, e uma data ilegível sai como veio", () => {
  expect(dia("2026-12-18T23:59:00+00:00")).toBe("18/12/2026");
  expect(dia("2026-12-18T23:59:00-03:00")).toBe("19/12/2026");
  expect(dia("ontem")).toBe("ontem");
});
