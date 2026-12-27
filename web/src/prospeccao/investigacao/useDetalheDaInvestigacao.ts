// A investigação de uma empresa, com o que decide se a tela continua consultando (issue 512).
import { useRef, useState } from "react";
import {
  analiseAindaMuda,
  criarEsperaPelaAnalise,
  type EsperaDaAnalise,
  type SituacaoDaAnalise,
  situacaoDaAnalise,
} from "../../execucoes/analise";
import type { DetalheDaExecucao } from "../../execucoes/tipos";
import { type Recurso, useRecurso } from "../../execucoes/useRecurso";
import { useProspeccao } from "../contexto";

export interface DetalheDaInvestigacao extends DetalheDaExecucao {
  esperaDaAnalise: EsperaDaAnalise;
}

export const situacaoDoDetalhe = ({
  execucao,
  investigacao,
  esperaDaAnalise,
}: DetalheDaInvestigacao): SituacaoDaAnalise =>
  situacaoDaAnalise(
    execucao.estado,
    investigacao?.analise ?? null,
    esperaDaAnalise,
  );

/**
 * O leitor de sites do servidor está ligado? Ligado vale até a tela fechar. Desligado ou sem
 * resposta é perguntado de novo na próxima leitura, e uma falha não derruba a tela: fica nulo,
 * e vale a espera.
 */
function useLeitorLigado() {
  const { investigacao: fonte } = useProspeccao();
  const ligado = useRef(false);
  return async (prospeccao: string): Promise<boolean | null> => {
    if (ligado.current) return true;
    try {
      ligado.current = (await fonte.lerOrcamento(prospeccao)).leitura_ativa;
      return ligado.current;
    } catch {
      return null;
    }
  };
}

/**
 * Consulta até a análise terminar, a investigação terminar sem concluir ou não haver análise. O
 * leitor só é perguntado quando a investigação concluiu e a análise ainda não veio.
 */
export function useDetalheDaInvestigacao(
  detalhar: () => Promise<DetalheDaExecucao>,
  prospeccao: string,
  intervaloMs: number,
): Recurso<DetalheDaInvestigacao> {
  const leitorLigado = useLeitorLigado();
  const [espera] = useState(criarEsperaPelaAnalise);
  return useRecurso<DetalheDaInvestigacao>(
    async () => {
      const detalhe = await detalhar();
      const { execucao, investigacao } = detalhe;
      const vencida = espera(
        execucao.investigation_run_id,
        execucao.estado,
        execucao.terminada_em,
      );
      const leituraAtiva =
        execucao.estado === "concluida" && !investigacao?.analise
          ? await leitorLigado(execucao.prospecting_run_id ?? prospeccao)
          : null;
      return { ...detalhe, esperaDaAnalise: { leituraAtiva, vencida } };
    },
    { intervaloMs, parar: (d) => !analiseAindaMuda(situacaoDoDetalhe(d)) },
  );
}
