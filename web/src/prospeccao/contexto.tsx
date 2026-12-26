import { createContext, type ReactNode, useContext } from "react";
import type { FonteDeProspeccao } from "./fonte";
import { criarFonteHttp } from "./http";
import type { FonteDaInvestigacao } from "./investigacao/fonte";
import { criarFonteDaInvestigacao } from "./investigacao/http";

export interface ConfigDaProspeccao {
  fonte: FonteDeProspeccao;
  investigacao: FonteDaInvestigacao;
}

/**
 * O app usa a API real (`http.ts`). As fixtures (`fixtures.ts`) são só dos testes, que as
 * passam por `ProspeccaoProvider`.
 */
const PADRAO: ConfigDaProspeccao = {
  fonte: criarFonteHttp(),
  investigacao: criarFonteDaInvestigacao(),
};

const Contexto = createContext<ConfigDaProspeccao>(PADRAO);

export function ProspeccaoProvider({
  fonte = PADRAO.fonte,
  investigacao = PADRAO.investigacao,
  children,
}: Partial<ConfigDaProspeccao> & { children: ReactNode }) {
  return (
    <Contexto.Provider value={{ fonte, investigacao }}>
      {children}
    </Contexto.Provider>
  );
}

export function useProspeccao(): ConfigDaProspeccao {
  return useContext(Contexto);
}
