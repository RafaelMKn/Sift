import { act, render } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { vi } from "vitest";
import { MonitorProvider } from "../execucoes/contexto";
import { criarFonteHttp as criarFonteDeTarefas } from "../execucoes/fonteHttp";
import ExecucoesDetalhe from "../pages/ExecucoesDetalhe";
import Investigacao from "../pages/Investigacao";
import InvestigacaoDaEmpresa from "../pages/InvestigacaoDaEmpresa";
import { ProspeccaoProvider } from "../prospeccao/contexto";
import { criarFonteHttp } from "../prospeccao/http";
import { criarFonteDaInvestigacao } from "../prospeccao/investigacao/http";
import { screen, userEvent, within } from "./render";
import {
  ROTA_DA_LISTA,
  type ServidorDaInvestigacao,
} from "./servidorDaInvestigacao";

export const rotaDe = (id: string) => `${ROTA_DA_LISTA}/${id}`;

/** As telas da investigação sobre o cliente HTTP de verdade, sem polling por padrão. */
export function abrirInvestigacao(
  servidor: ServidorDaInvestigacao,
  { rota = ROTA_DA_LISTA, intervaloPadraoMs = 0 } = {},
) {
  const buscar = (entrada: string, init?: RequestInit) =>
    servidor.fetch(entrada, init);
  return render(
    <MonitorProvider
      fonte={criarFonteDeTarefas({ fetchImpl: servidor.fetch })}
      intervaloPadraoMs={intervaloPadraoMs}
    >
      <ProspeccaoProvider
        fonte={criarFonteHttp(buscar)}
        investigacao={criarFonteDaInvestigacao(buscar)}
      >
        <MemoryRouter initialEntries={[rota]}>
          <Routes>
            <Route
              path="/prospectar/:id/investigacao"
              element={<Investigacao />}
            />
            <Route
              path="/prospectar/:id/investigacao/:execucao"
              element={<InvestigacaoDaEmpresa />}
            />
            <Route path="/execucoes/:id" element={<ExecucoesDetalhe />} />
          </Routes>
        </MemoryRouter>
      </ProspeccaoProvider>
    </MonitorProvider>,
  );
}

export const botao = (nome: string | RegExp) =>
  screen.getByRole("button", { name: nome });

export const acharTitulo = (nome: string | RegExp) =>
  screen.findByRole("heading", { name: nome });

/** Da tela aberta até a revisão, com o que já está preenchido. */
export async function revisarConfirmacao(usuario = userEvent.setup()) {
  await acharTitulo("Confirme o limite e os sites");
  await usuario.click(botao("Revisar antes de confirmar"));
  await acharTitulo("Revise e confirme");
  return usuario;
}

export const linhaDe = (nome: string | RegExp) => {
  const linha = screen.getByRole("link", { name: nome }).closest("li");
  if (linha === null) throw new Error("a empresa não está numa linha da lista");
  return within(linha);
};

/** Anda o relógio falso e deixa os pedidos voltarem. */
export async function passar(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

/** Liga o relógio falso só nos temporizadores, para o polling andar quando o teste mandar. */
export const relogioFalso = () =>
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
