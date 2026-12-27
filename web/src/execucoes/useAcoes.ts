import { useState } from "react";
import type { FonteDeExecucoes } from "./fonte";
import { ErroFonte, mensagemDoErro } from "./fonte";
import type { AcaoDeControle, DetalheDaExecucao, EventoListado } from "./tipos";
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
  /** Verdadeiro no resultado de um `duplicar`: a tela leva o foco até ele. */
  duplicar?: boolean;
}

/**
 * Sem resposta (ou com uma que não dá para ler), a cópia pode ter sido criada:
 * o pedido não é repetido sozinho e a tela manda conferir a lista antes.
 */
function mensagemDaRecusa(acao: AcaoDeControle, erro: unknown): string {
  const texto = `Não foi possível ${VERBO[acao]}: ${mensagemDoErro(erro)}`;
  const incerto =
    acao === "duplicar" &&
    erro instanceof ErroFonte &&
    erro.codigo === "indisponivel";
  return incerto
    ? `${texto} Confira a lista de execuções antes de pedir de novo.`
    : texto;
}

/**
 * Liga os controles à fonte. O resultado do pedido entra na tela como o estado
 * mais novo (vence respostas de polling emitidas antes dele) e logo depois a
 * tela relê detalhe e eventos, sem descartar o que já chegou.
 */
export function useAcoes<T extends DetalheDaExecucao>(
  fonte: FonteDeExecucoes,
  id: string,
  detalhe: Recurso<T>,
  eventos: Recurso<EventoListado[]> | null,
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
        setResultado({
          erro: null,
          duplicada: nova.investigation_run_id,
          duplicar: true,
        });
      } else {
        const nova = await fonte[acao](id);
        detalhe.definir((antes) => antes && { ...antes, execucao: nova });
      }
    } catch (e) {
      setResultado({
        erro: mensagemDaRecusa(acao, e),
        duplicada: null,
        duplicar: acao === "duplicar",
      });
    }
    detalhe.recarregar();
    eventos?.recarregar();
  }

  return { resultado, pedir };
}
