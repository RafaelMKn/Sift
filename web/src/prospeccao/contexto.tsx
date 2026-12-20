import { createContext, type ReactNode, useContext } from "react";
import { criarFonteDeFixtures } from "./fixtures";
import type { FonteDeProspeccao } from "./fonte";

export interface ConfigDaProspeccao {
  fonte: FonteDeProspeccao;
}

/**
 * Até a #154 ligar a fonte real, a tela usa as fixtures. É aqui, e só aqui,
 * que a implementação real entra no lugar delas.
 */
const PADRAO: ConfigDaProspeccao = { fonte: criarFonteDeFixtures() };

const Contexto = createContext<ConfigDaProspeccao>(PADRAO);

export function ProspeccaoProvider({
  fonte = PADRAO.fonte,
  children,
}: Partial<ConfigDaProspeccao> & { children: ReactNode }) {
  return <Contexto.Provider value={{ fonte }}>{children}</Contexto.Provider>;
}

export function useProspeccao(): ConfigDaProspeccao {
  return useContext(Contexto);
}
