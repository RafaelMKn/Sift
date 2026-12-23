import { useEffect, useRef } from "react";
import { ErroDeEventosParcial, type FonteDeExecucoes } from "./fonte";
import { maiorSequencia, mesclarEventos } from "./funil";
import type { EventoListado } from "./tipos";
import { useRecurso } from "./useRecurso";

/**
 * Eventos com leitura incremental: cada ciclo pede só o que vem depois da maior
 * `sequencia` já recebida. Uma leitura que falha no meio guarda o trecho bom e
 * mostra o erro.
 */
export function useEventos(
  fonte: FonteDeExecucoes,
  id: string,
  intervaloMs: number,
  terminou: boolean,
) {
  const ultima = useRef(0);
  const parado = useRef(terminou);
  parado.current = terminou;

  async function buscar(): Promise<EventoListado[]> {
    try {
      return (await fonte.eventos?.(id, ultima.current)) ?? [];
    } catch (e) {
      if (e instanceof ErroDeEventosParcial) {
        ultima.current = maiorSequencia(e.lidos);
        eventos.definir((antes) => mesclarEventos(antes ?? [], e.lidos));
      }
      throw e;
    }
  }

  const eventos = useRecurso<EventoListado[]>(fonte.eventos ? buscar : null, {
    intervaloMs,
    parar: () => parado.current,
    combinar: (antes, novos) => {
      const todos = mesclarEventos(antes ?? [], novos);
      ultima.current = maiorSequencia(todos);
      return todos;
    },
  });

  // O último evento pode ter sido gravado depois da leitura anterior: ao saber
  // que a execução terminou, lê mais uma vez antes de o polling parar.
  const { recarregar } = eventos;
  const jaTerminou = useRef(terminou);
  useEffect(() => {
    if (terminou && !jaTerminou.current) recarregar();
    jaTerminou.current = terminou;
  }, [terminou, recarregar]);

  return eventos;
}
