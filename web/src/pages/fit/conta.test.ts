import { describe, expect, it } from "vitest";
import {
  LINHAS_DO_CONTRATO,
  registroDoFit,
  situacoesDaLinha,
} from "../../test/notaPorCriterio";
import {
  contaDaNota,
  contaDoRegistro,
  deCriteriosAntigos,
  evidenciasAParte,
} from "./conta";

describe("conta da nota (issue 589)", () => {
  it.each(LINHAS_DO_CONTRATO)("$caso", (linha) => {
    const conta = contaDaNota(
      linha.estado,
      linha.nota,
      situacoesDaLinha(linha),
    );
    expect(conta).toBe(linha.conta);
    expect(contaDoRegistro(registroDoFit("Automação", linha))).toBe(
      linha.conta,
    );
  });

  it("escreve o singular quando o produto tem um critério só", () => {
    expect(contaDaNota("pontuado", 10, ["atende"])).toBe(
      "nota 10 de 10 · atende 1 de 1 critério",
    );
  });

  it.each(["proibido", "revisao"])(
    "não mostra conta no estado %s",
    (estado) => {
      expect(contaDaNota(estado, 0, ["atende", "nao_atende"])).toBeNull();
    },
  );

  it("não mostra conta sem resultado por critério", () => {
    expect(contaDaNota("pontuado", 7, [])).toBeNull();
    expect(contaDaNota("sem_dados", null, [])).toBeNull();
  });

  it("chama de critérios antigos só a nota pontuada sem lista", () => {
    expect(deCriteriosAntigos("pontuado", 0)).toBe(true);
    expect(deCriteriosAntigos("pontuado", 1)).toBe(false);
    for (const estado of ["proibido", "revisao", "sem_dados"]) {
      expect(deCriteriosAntigos(estado, 0)).toBe(false);
    }
  });

  it("deixa à parte só a evidência que nenhum critério mostra", () => {
    const registro = registroDoFit("Automação", LINHAS_DO_CONTRATO[0]);
    const noCriterio = {
      trecho: "Trecho do critério 1",
      fonte: "https://empresa.example/pagina-1",
    };
    const solta = {
      trecho: "Trecho do critério 1",
      fonte: "https://empresa.example/outra",
    };
    expect(
      evidenciasAParte({ ...registro, evidencias: [noCriterio, solta] }),
    ).toEqual([solta]);
  });
});
