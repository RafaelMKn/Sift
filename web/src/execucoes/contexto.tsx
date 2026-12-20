import { createContext, type ReactNode, useContext } from "react";
import { criarFonteDeFixtures } from "./fixtures";
import type { FonteDeExecucoes } from "./fonte";

export interface ConfigDoMonitor {
  fonte: FonteDeExecucoes;
  /** Intervalo inicial do polling, em ms (0 desliga). O usuário pode trocá-lo na tela. */
  intervaloPadraoMs: number;
}

export const INTERVALO_PADRAO_MS = 5000;

/**
 * Até a #148 ligar a fonte real, as telas usam as fixtures. É aqui, e só aqui,
 * que a implementação real entra no lugar delas.
 */
const PADRAO: ConfigDoMonitor = {
  fonte: criarFonteDeFixtures(),
  intervaloPadraoMs: INTERVALO_PADRAO_MS,
};

const Contexto = createContext<ConfigDoMonitor>(PADRAO);

export function MonitorProvider({
  fonte = PADRAO.fonte,
  intervaloPadraoMs = PADRAO.intervaloPadraoMs,
  children,
}: Partial<ConfigDoMonitor> & { children: ReactNode }) {
  return (
    <Contexto.Provider value={{ fonte, intervaloPadraoMs }}>
      {children}
    </Contexto.Provider>
  );
}

export function useMonitor(): ConfigDoMonitor {
  return useContext(Contexto);
}
