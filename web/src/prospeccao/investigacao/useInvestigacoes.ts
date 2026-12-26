import { useRef, useState } from "react";
import { ehTerminal } from "../../execucoes/tipos";
import { type Recurso, useRecurso } from "../../execucoes/useRecurso";
import type { FonteDaInvestigacao } from "./fonte";
import type {
  InvestigacaoListada,
  OrcamentoDaProspeccao,
  PaginaDeInvestigacoes,
} from "./tipos";

interface PaginasLidas extends PaginaDeInvestigacoes {
  /** Quantas páginas a lista tem agora. */
  paginas: number;
}

/** A lista e o limite da prospecção, lidos juntos: uma falha mantém os dois como estavam. */
export interface SituacaoLida extends PaginasLidas {
  orcamento: OrcamentoDaProspeccao;
}

/** Lê as `paginas` primeiras páginas, em ordem, e as junta; um id repetido vale uma vez. */
async function lerPaginas(
  fonte: FonteDaInvestigacao,
  id: string,
  quantas: () => number,
): Promise<PaginasLidas> {
  const porId = new Map<string, InvestigacaoListada>();
  const vistos = new Set<string>();
  let depois: string | null = null;
  let ilegiveis = 0;
  let total: number | null = null;
  let paginas = 0;
  while (paginas < quantas()) {
    const pagina = await fonte.listar(id, depois);
    paginas += 1;
    for (const item of pagina.itens)
      if (!porId.has(item.investigation_run_id))
        porId.set(item.investigation_run_id, item);
    ilegiveis += pagina.ilegiveis;
    total = pagina.total ?? total;
    depois = pagina.proximo;
    if (depois === null) break;
    if (vistos.has(depois))
      throw new Error(
        "O servidor devolveu uma página repetida. Tente atualizar a lista mais tarde.",
      );
    vistos.add(depois);
  }
  const itens = [...porId.values()];
  return { itens, proximo: depois, total, ilegiveis, paginas };
}

export interface ListaDeInvestigacoes extends Recurso<SituacaoLida> {
  carregarMais: () => void;
  carregandoMais: boolean;
  /** Relê a lista até o fim, para achar a empresa que as páginas abertas não mostram. */
  recarregarTudo: () => void;
}

/**
 * A lista das empresas, com atualização automática. Cada leitura traz de novo todas as páginas
 * já abertas e publica tudo junto: "Carregar mais" só pede uma página além das que a lista tem.
 * Assim uma releitura nunca descarta a página que acabou de chegar (L-115), uma falha mantém a
 * lista anterior com o cursor dela (L-081) e dois cliques seguidos pedem a mesma página.
 */
export function useInvestigacoes(
  fonte: FonteDaInvestigacao,
  id: string,
  intervaloMs: number,
): ListaDeInvestigacoes {
  const pedidas = useRef(1);
  const [alvo, setAlvo] = useState(1);
  const ler = async (): Promise<SituacaoLida> => {
    const [paginas, orcamento] = await Promise.all([
      lerPaginas(fonte, id, () => pedidas.current),
      fonte.lerOrcamento(id),
    ]);
    return { ...paginas, orcamento };
  };
  const lista = useRecurso(ler, {
    intervaloMs,
    parar: (d) =>
      d.proximo === null &&
      d.itens.length > 0 &&
      d.itens.every((i) => ehTerminal(i.estado)),
  });
  const { dados, erro, recarregar } = lista;
  return {
    ...lista,
    carregandoMais: dados !== null && erro === null && alvo > dados.paginas,
    carregarMais() {
      if (dados === null || dados.proximo === null) return;
      pedidas.current = dados.paginas + 1;
      setAlvo(pedidas.current);
      recarregar();
    },
    recarregarTudo() {
      pedidas.current = Number.POSITIVE_INFINITY;
      recarregar();
    },
  };
}
