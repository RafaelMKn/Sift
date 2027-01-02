// A situação de cada critério sem depender de cor e para leitor de tela (issue 589, seção 2).
import { render, screen, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { criterioSintetico } from "../../test/notaPorCriterio";
import { doRegistro, ResultadosDosCriterios } from "./Criterios";

it("diz a situação em texto e em ícone próprio, fora da leitura só o desenho", () => {
  render(
    <ResultadosDosCriterios
      rotulo="Resultado por critério de Automação"
      resultados={doRegistro([
        criterioSintetico(1, "atende"),
        criterioSintetico(2, "nao_atende"),
        criterioSintetico(3, "sem_informacao"),
      ])}
    />,
  );
  const itens = within(
    screen.getByRole("list", { name: "Resultado por critério de Automação" }),
  ).getAllByRole("listitem");
  const desenhos = itens.map((item, i) => {
    const situacao = ["Atende", "Não atende", "Sem informação"][i];
    const marca = within(item).getByText(situacao as string);
    expect(marca.closest("[aria-hidden]")).toBeNull();
    const icone = marca.querySelector("svg");
    expect(icone).toHaveAttribute("aria-hidden", "true");
    return icone?.innerHTML;
  });
  expect(new Set(desenhos).size).toBe(3);
});

it("não mostra lista sem resultado", () => {
  render(<ResultadosDosCriterios rotulo="Resultado" resultados={[]} />);
  expect(screen.queryByRole("list")).not.toBeInTheDocument();
});

it("não põe trecho nem endereço no critério sem informação", () => {
  const comProva = criterioSintetico(1, "atende");
  render(
    <ResultadosDosCriterios
      rotulo="Resultado"
      resultados={doRegistro([
        { ...comProva, situacao: "sem_informacao", numero: 2 },
      ])}
    />,
  );
  expect(screen.queryByText(/Trecho do critério/)).not.toBeInTheDocument();
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
});
