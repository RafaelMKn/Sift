import { useCarregar } from "../../hooks";
import type { InvestigacaoDoDossie } from "../dossie";
import { lerLimite } from "./fonte";

/**
 * A leitura de sites é uma só por instalação, então a prospecção mais nova da empresa
 * responde. Nulo quando não dá para saber: sem prospecção, lendo ou com erro.
 */
export function useLeituraAtiva(
  investigacoes: readonly InvestigacaoDoDossie[] = [],
): boolean | null {
  const prospeccao =
    investigacoes.find((i) => i.prospecting_run_id !== null)
      ?.prospecting_run_id ?? null;
  const { dados } = useCarregar(
    async () => (prospeccao === null ? null : lerLimite(prospeccao)),
    [prospeccao],
  );
  return dados?.leitura_ativa ?? null;
}
