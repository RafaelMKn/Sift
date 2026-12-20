import { useState } from "react";
import type { FonteDeExecucoes } from "./fonte";
import { mensagemDoErro } from "./fonte";
import type {
  AcaoDeControle,
  DetalheDaExecucao,
  EventoDeExecucao,
} from "./tipos";
import type { Recurso } from "./useRecurso";

const VERBO: Record<AcaoDeControle, string> = {
  pausar: "pausar",
  cancelar: "cancelar",
  retomar: "retomar",
  duplicar: "duplicar",
};

export interface Resultado {
  erro: string | null;
  /** Id da execução criada por `duplicar`. */
  duplicada: string | null;
}

/**
 * Liga os controles à fonte. O resultado do pedido entra na tela como o estado
 * mais novo (vence respostas de polling emitidas antes dele) e logo depois a
 * tela relê detalhe e eventos, sem descartar o que já chegou.
 */
export function useAcoes(
  fonte: FonteDeExecucoes,
  id: string,
  detalhe: Recurso<DetalheDaExecucao>,
  eventos: Recurso<EventoDeExecucao[]>,
) {
  const [resultado, setResultado] = useState<Resultado>({
    erro: null,
    duplicada: null,
  });

  async function pedir(acao: AcaoDeControle) {
    setResultado({ erro: null, duplicada: null });
    try {
      const nova = await fonte[acao](id);
      if (acao === "duplicar")
        setResultado({ erro: null, duplicada: nova.investigation_run_id });
      else detalhe.definir((antes) => antes && { ...antes, execucao: nova });
    } catch (e) {
      setResultado({
        erro: `Não foi possível ${VERBO[acao]}: ${mensagemDoErro(e)}`,
        duplicada: null,
      });
    }
    detalhe.recarregar();
    eventos.recarregar();
  }

  return { resultado, pedir };
}
