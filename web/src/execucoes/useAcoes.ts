import { useState } from "react";
import type { FonteDeExecucoes } from "./fonte";
import { ErroFonte, mensagemDoErro } from "./fonte";
import type { AcaoDeControle, DetalheDaExecucao } from "./tipos";
import type { Recurso } from "./useRecurso";

const VERBO: Record<AcaoDeControle, string> = {
  pausar: "pausar",
  cancelar: "cancelar",
  retomar: "retomar",
  duplicar: "duplicar",
};

/**
 * Pausar, cancelar e retomar podem ser repetidos sem efeito novo; duplicar, não.
 * Sem uma resposta que confirme ou recuse, a cópia pode existir: a tela diz isso
 * em vez de sugerir que se tente de novo.
 */
function mensagemDaFalha(acao: AcaoDeControle, erro: unknown): string {
  const texto = `Não foi possível ${VERBO[acao]}: ${mensagemDoErro(erro)}`;
  const incerta =
    acao === "duplicar" &&
    erro instanceof ErroFonte &&
    erro.codigo === "indisponivel";
  return incerta
    ? `${texto} A cópia pode ter sido criada: confira a lista de execuções antes de repetir.`
    : texto;
}

export interface Resultado {
  erro: string | null;
  /** Id da execução criada por `duplicar`. */
  duplicada: string | null;
}

/**
 * Liga os controles à fonte. O resultado do pedido entra na tela como o estado
 * mais novo (vence respostas de polling emitidas antes dele) e logo depois a
 * tela se relê (`reler`), sem descartar o que já chegou.
 */
export function useAcoes(
  fonte: FonteDeExecucoes,
  id: string,
  detalhe: Recurso<DetalheDaExecucao>,
  reler: () => void,
) {
  const [resultado, setResultado] = useState<Resultado>({
    erro: null,
    duplicada: null,
  });

  async function pedir(acao: AcaoDeControle) {
    setResultado({ erro: null, duplicada: null });
    try {
      if (acao === "duplicar") {
        if (!fonte.duplicar)
          throw new ErroFonte("indisponivel", "Ainda não disponível.");
        const nova = await fonte.duplicar(id);
        setResultado({ erro: null, duplicada: nova.investigation_run_id });
      } else {
        const nova = await fonte[acao](id);
        detalhe.definir((antes) => antes && { ...antes, execucao: nova });
      }
    } catch (e) {
      setResultado({ erro: mensagemDaFalha(acao, e), duplicada: null });
    }
    reler();
  }

  return { resultado, pedir };
}
