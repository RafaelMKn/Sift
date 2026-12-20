import { createContext, type ReactNode, useContext } from "react";
import type { FonteDeExecucoes } from "./fonte";
import { criarFonteHttp } from "./fonteHttp";

export interface ConfigDoMonitor {
  fonte: FonteDeExecucoes;
  /** Intervalo inicial do polling, em ms (0 desliga). O usuário pode trocá-lo na tela. */
  intervaloPadraoMs: number;
}

export const INTERVALO_PADRAO_MS = 5000;

/**
 * As telas usam as rotas reais de tarefas. As fixtures só existem nos testes,
 * que entregam a própria fonte ao `MonitorProvider`.
 */
const PADRAO: ConfigDoMonitor = {
  fonte: criarFonteHttp(),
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
