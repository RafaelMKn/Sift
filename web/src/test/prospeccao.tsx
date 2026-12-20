import { render } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { vi } from "vitest";
import Prospectar from "../pages/Prospectar";
import { ProspeccaoProvider } from "../prospeccao/contexto";
import { criarFonteDeFixtures } from "../prospeccao/fixtures";
import type { FonteDeProspeccao } from "../prospeccao/fonte";
import { adiavel } from "./execucoes";
import { screen, type userEvent, within } from "./render";

export { adiavel };

/** Fonte de fixtures com cada método espionado, para trocar a resposta por teste. */
export function fonteEspionada() {
  const base = criarFonteDeFixtures();
  return {
    base,
    criarPlano: vi.fn(base.criarPlano),
    lerPrevia: vi.fn(base.lerPrevia),
    selecionar: vi.fn(base.selecionar),
    confirmarOrcamento: vi.fn(base.confirmarOrcamento),
    iniciar: vi.fn(base.iniciar),
  } satisfies FonteDeProspeccao & { base: typeof base };
}

export type FonteEspionada = ReturnType<typeof fonteEspionada>;

/** Segura `iniciar` até o teste liberar; ao liberar, aplica o pedido de verdade na fonte base. */
export function segurarInicio(fonte: FonteEspionada) {
  const espera = adiavel<void>();
  fonte.iniciar.mockImplementation(async (pedido) => {
    await espera.promessa;
    return fonte.base.iniciar(pedido);
  });
  return espera;
}

export function renderProspectar(fonte: FonteDeProspeccao) {
  return render(
    <ProspeccaoProvider fonte={fonte}>
      <MemoryRouter initialEntries={["/prospectar"]}>
        <Routes>
          <Route path="/prospectar" element={<Prospectar />} />
          <Route path="/execucoes" element={<h1>Execuções (rota)</h1>} />
        </Routes>
      </MemoryRouter>
    </ProspeccaoProvider>,
  );
}

export interface Preenchimento {
  texto?: string;
  ufs?: string;
  municipios?: string;
  cnaes?: string;
  meta?: string;
  orcamento?: string;
  exclusoes?: string;
  escopo?: RegExp | string;
  manual?: boolean;
}

const CAMPOS: [keyof Preenchimento, RegExp][] = [
  ["texto", /^Objetivo/],
  ["ufs", /^UFs/],
  ["municipios", /^Municípios/],
  ["cnaes", /^CNAEs/],
  ["meta", /^Meta de candidatos/],
  ["orcamento", /^Orçamento/],
  ["exclusoes", /^Exclusões/],
];

/** Plano que gera uma prévia de 2 páginas (8 candidatos e 2 ambíguos) na fixture padrão. */
export const PLANO_PADRAO: Preenchimento = {
  ufs: "RJ",
  meta: "8",
  orcamento: "100",
};

export async function preencher(
  usuario: ReturnType<typeof userEvent.setup>,
  dados: Preenchimento = PLANO_PADRAO,
) {
  for (const [campo, rotulo] of CAMPOS) {
    const valor = dados[campo];
    if (typeof valor === "string")
      await usuario.type(screen.getByLabelText(rotulo), valor);
  }
  if (dados.escopo)
    await usuario.click(screen.getByRole("radio", { name: dados.escopo }));
  if (dados.manual)
    await usuario.click(screen.getByRole("radio", { name: /^Manual/ }));
}

export async function revisar(
  usuario: ReturnType<typeof userEvent.setup>,
  dados: Preenchimento = PLANO_PADRAO,
) {
  await preencher(usuario, dados);
  await usuario.click(screen.getByRole("button", { name: "Revisar plano" }));
  await screen.findByRole("heading", { level: 2, name: "Revisão do plano" });
  await screen
    .findByRole("table", { name: /Candidatos da prévia|ambíguos/ })
    .catch(() => undefined);
}

export const tabelaDaPrevia = () =>
  screen.getByRole("table", { name: "Candidatos da prévia" });

export const linhasDaPrevia = () =>
  within(tabelaDaPrevia()).getAllByRole("row").slice(1);

/** As identidades (cnpj:… ou osm:…) da página que aparece. */
export function identidadesDaPagina(): string[] {
  return linhasDaPrevia().map(
    (l) => l.querySelector(".pq-id")?.textContent ?? "",
  );
}
