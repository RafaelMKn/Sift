import { render } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { vi } from "vitest";
import Prospectar from "../pages/Prospectar";
import { ProspeccaoProvider } from "../prospeccao/contexto";
import { criarFonteDeFixtures } from "../prospeccao/fixtures";
import type { FonteDeProspeccao } from "../prospeccao/fonte";
import type { FonteDaInvestigacao } from "../prospeccao/investigacao/fonte";
import { adiavel } from "./execucoes";
import { screen, type userEvent, within } from "./render";

export { adiavel };

/** Fonte de fixtures com cada método espionado, para trocar a resposta por teste. */
export function fonteEspionada() {
  const base = criarFonteDeFixtures();
  return {
    base,
    criar: vi.fn(base.criar),
    ler: vi.fn(base.ler),
    lerPrevia: vi.fn(base.lerPrevia),
    selecionar: vi.fn(base.selecionar),
    duplicar: vi.fn(base.duplicar),
  } satisfies FonteDeProspeccao & { base: typeof base };
}

export type FonteEspionada = ReturnType<typeof fonteEspionada>;

/** Segura `selecionar` até o teste liberar; ao liberar, aplica o pedido de verdade na fonte base. */
export function segurarSelecao(fonte: FonteEspionada) {
  const espera = adiavel<void>();
  fonte.selecionar.mockImplementation(async (id, pedido) => {
    await espera.promessa;
    return fonte.base.selecionar(id, pedido);
  });
  return espera;
}

/** Depois de selecionar, a tela só lê o orçamento; aqui o leitor de sites está desligado. */
const investigacaoDesligada: FonteDaInvestigacao = {
  lerOrcamento: async () => ({
    candidatos: null,
    sugestao: null,
    ia_com_limite: null,
    confirmado: null,
    leitura_ativa: false,
  }),
  listar: () => Promise.reject(new Error("fora destes testes")),
  iniciar: () => Promise.reject(new Error("fora destes testes")),
};

export function renderProspectar(fonte: FonteDeProspeccao) {
  return render(
    <ProspeccaoProvider fonte={fonte} investigacao={investigacaoDesligada}>
      <MemoryRouter initialEntries={["/prospectar"]}>
        <Routes>
          <Route path="/prospectar" element={<Prospectar />} />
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

/** Preenche e envia o formulário: chega ao passo de revisão do plano e do orçamento (nada vai à fonte). */
export async function revisarPlano(
  usuario: ReturnType<typeof userEvent.setup>,
  dados: Preenchimento = PLANO_PADRAO,
) {
  await preencher(usuario, dados);
  await usuario.click(screen.getByRole("button", { name: "Revisar plano" }));
  await screen.findByRole("heading", { level: 2, name: "Revisão do plano" });
}

/** Confirma o orçamento e cria a prévia; espera a prévia aparecer. */
export async function criarPrevia(usuario: ReturnType<typeof userEvent.setup>) {
  await usuario.click(
    screen.getByRole("button", { name: /^Confirmar orçamento de/ }),
  );
  await usuario.click(screen.getByRole("button", { name: "Criar prévia" }));
  await screen.findByRole("heading", { level: 2, name: "Prospecção criada" });
  await screen
    .findByRole("table", { name: /Candidatos da prévia|ambíguos/ })
    .catch(() => undefined);
}

/** Do formulário até a prévia criada, com o orçamento confirmado. */
export async function revisar(
  usuario: ReturnType<typeof userEvent.setup>,
  dados: Preenchimento = PLANO_PADRAO,
) {
  await revisarPlano(usuario, dados);
  await criarPrevia(usuario);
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
