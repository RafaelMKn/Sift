import { useCallback, useEffect, useRef, useState } from "react";
import { mensagemDoErro } from "./fonte";
import type { ItemListado, PaginaDeItens } from "./tipos";

export interface ListaDeItens {
  itens: ItemListado[];
  /** Cursor da próxima página; nulo quando não há mais. */
  proximo: number | null;
  paginas: number;
}

type Pedido = "inicio" | "mais";

const chave = (i: ItemListado) => JSON.stringify([i.acao, i.recurso, i.escopo]);

/** Junta a página nova ao que já existe; o mesmo item não entra duas vezes. */
function juntar(lista: ListaDeItens, pagina: PaginaDeItens): ListaDeItens {
  const porChave = new Map(lista.itens.map((i) => [chave(i), i]));
  for (const item of pagina.itens) porChave.set(chave(item), item);
  return {
    itens: [...porChave.values()],
    proximo: pagina.proximo,
    paginas: lista.paginas + 1,
  };
}

/** O que fica para depois do pedido em voo: repetir o mesmo não soma, e "mais" não se perde. */
function proximoDaFila(
  emVoo: Pedido,
  fila: Pedido | null,
  pedido: Pedido,
): Pedido | null {
  return emVoo === pedido || fila === "mais" ? fila : pedido;
}

/**
 * A lista paginada de um filtro. Um pedido por vez, e itens, página e cursor
 * mudam juntos, só depois da resposta (falha mantém o que havia). O polling
 * relê a primeira página enquanto ela é a única; depois de "Carregar mais" a
 * lista só muda a pedido, para nunca reler todas as páginas. Quem troca de
 * filtro monta outra instância (`key`), e a resposta atrasada da antiga some.
 */
export function useItens(
  ler: (depois: number) => Promise<PaginaDeItens>,
  intervaloMs: number,
  terminou: boolean,
) {
  const [lista, setLista] = useState<ListaDeItens | null>(null);
  const [erro, setErro] = useState<{ texto: string; pedido: Pedido } | null>(
    null,
  );
  const [pedindoMais, setPedindoMais] = useState(false);
  const [rodada, setRodada] = useState(0);
  const atual = useRef<ListaDeItens | null>(null);
  const vivo = useRef(true);
  const emVoo = useRef<Pedido | null>(null);
  const fila = useRef<Pedido | null>(null);
  const lerRef = useRef(ler);
  lerRef.current = ler;

  const buscar = useCallback(async (pedido: Pedido) => {
    const depois = pedido === "mais" ? (atual.current?.proximo ?? null) : 0;
    if (depois === null) return;
    try {
      const pagina = await lerRef.current(depois);
      if (!vivo.current) return;
      atual.current =
        pedido === "mais" && atual.current
          ? juntar(atual.current, pagina)
          : { ...pagina, paginas: 1 };
      setLista(atual.current);
      setErro(null);
    } catch (e) {
      if (vivo.current) setErro({ texto: mensagemDoErro(e), pedido });
    }
  }, []);

  const pedir = useCallback(
    async (pedido: Pedido) => {
      if (pedido === "mais") setPedindoMais(true);
      if (emVoo.current) {
        fila.current = proximoDaFila(emVoo.current, fila.current, pedido);
        return;
      }
      let proximo: Pedido | null = pedido;
      while (proximo && vivo.current) {
        emVoo.current = proximo;
        await buscar(proximo);
        if (proximo === "mais" && vivo.current) setPedindoMais(false);
        proximo = fila.current;
        fila.current = null;
      }
      emVoo.current = null;
      if (vivo.current) setRodada((n) => n + 1);
    },
    [buscar],
  );

  useEffect(() => {
    vivo.current = true;
    void pedir("inicio");
    return () => {
      vivo.current = false;
    };
  }, [pedir]);

  const releSozinha = (lista?.paginas ?? 1) <= 1;

  // `rodada` reagenda o ciclo depois de cada leitura, com ou sem erro.
  useEffect(() => {
    if (!rodada || !intervaloMs || !releSozinha || terminou) return;
    const timer = setTimeout(() => void pedir("inicio"), intervaloMs);
    return () => clearTimeout(timer);
  }, [rodada, intervaloMs, releSozinha, terminou, pedir]);

  // Ao terminar, uma leitura final: o polling para logo em seguida.
  const jaTerminou = useRef(terminou);
  useEffect(() => {
    if (terminou && !jaTerminou.current && releSozinha) void pedir("inicio");
    jaTerminou.current = terminou;
  }, [terminou, releSozinha, pedir]);

  return { lista, erro, pedindoMais, pedir };
}
