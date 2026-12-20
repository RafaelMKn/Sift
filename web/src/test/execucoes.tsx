import { render } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { vi } from "vitest";
import { MonitorProvider } from "../execucoes/contexto";
import { criarFonteDeFixtures } from "../execucoes/fixtures";
import type { FonteDeExecucoes } from "../execucoes/fonte";
import Execucoes from "../pages/Execucoes";
import ExecucoesDetalhe from "../pages/ExecucoesDetalhe";

/** Fonte de fixtures com cada método espionado, para trocar a resposta por teste. */
export function fonteEspionada() {
  const base = criarFonteDeFixtures();
  return {
    base,
    listar: vi.fn(base.listar),
    detalhar: vi.fn(base.detalhar),
    eventos: vi.fn(base.eventos),
    pausar: vi.fn(base.pausar),
    cancelar: vi.fn(base.cancelar),
    retomar: vi.fn(base.retomar),
    duplicar: vi.fn(base.duplicar),
  } satisfies FonteDeExecucoes & { base: FonteDeExecucoes };
}

/** Segura um controle até o teste liberar; ao liberar, aplica o pedido de verdade na fonte base. */
export function segurar(
  fonte: ReturnType<typeof fonteEspionada>,
  controle: "pausar" | "cancelar" | "retomar" | "duplicar",
) {
  const espera = adiavel<void>();
  fonte[controle].mockImplementation(async (id: string) => {
    await espera.promessa;
    return fonte.base[controle](id);
  });
  return espera;
}

/** Promessa que o teste resolve ou rejeita quando quiser. */
export function adiavel<T>() {
  let resolver!: (valor: T) => void;
  let rejeitar!: (erro: unknown) => void;
  const promessa = new Promise<T>((ok, nok) => {
    resolver = ok;
    rejeitar = nok;
  });
  return { promessa, resolver, rejeitar };
}

/** As duas rotas do monitor, sem polling por padrão (intervalo 0). */
export function renderMonitor(
  fonte: FonteDeExecucoes,
  { rota = "/execucoes", intervaloPadraoMs = 0 } = {},
) {
  return render(
    <MonitorProvider fonte={fonte} intervaloPadraoMs={intervaloPadraoMs}>
      <MemoryRouter initialEntries={[rota]}>
        <Routes>
          <Route path="/execucoes" element={<Execucoes />} />
          <Route path="/execucoes/:id" element={<ExecucoesDetalhe />} />
        </Routes>
      </MemoryRouter>
    </MonitorProvider>,
  );
}
