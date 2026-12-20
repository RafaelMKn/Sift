import { createContext, type ReactNode, useContext } from "react";
import type { FonteDeProspeccao } from "./fonte";
import { criarFonteHttp } from "./http";

export interface ConfigDaProspeccao {
  fonte: FonteDeProspeccao;
}

/**
 * O app usa a API real (`http.ts`). As fixtures (`fixtures.ts`) são só dos testes, que as
 * passam por `ProspeccaoProvider`.
 */
const PADRAO: ConfigDaProspeccao = { fonte: criarFonteHttp() };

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
