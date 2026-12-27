import { useCallback, useEffect, useRef, useState } from "react";
import type { ErroDeListas } from "./fonte";

export interface Paginado<P> {
  dados: P | null;
  erro: ErroDeListas | null;
  pedindo: "inicio" | "mais" | null;
  carregarMais: () => void;
  recarregar: () => void;
}

/**
 * Uma leitura por páginas. `recarregar` volta à primeira sem apagar o que está na
 * tela; resposta de um pedido anterior é descartada, e o cursor só avança junto
 * com os itens dele.
 */
export function usePaginado<P extends { proxima: string | null }>(
  ler: (depois: string | null) => Promise<P>,
  juntar: (antes: P, mais: P) => P,
  /** Muda quando a pergunta muda (filtros): o que estava na tela sai na hora. */
  chave = "",
): Paginado<P> {
  const funcoes = useRef({ ler, juntar });
  funcoes.current = { ler, juntar };
  const [dados, setDados] = useState<P | null>(null);
  const [erro, setErro] = useState<ErroDeListas | null>(null);
  const [pedindo, setPedindo] = useState<Paginado<P>["pedindo"]>("inicio");
  const versao = useRef(0);

  const pedir = useCallback((depois: string | null) => {
    const minha = ++versao.current;
    setPedindo(depois === null ? "inicio" : "mais");
    setErro(null);
    funcoes.current
      .ler(depois)
      .then((pagina) => {
        if (minha !== versao.current) return;
        setDados((antes) =>
          depois === null || antes === null
            ? pagina
            : funcoes.current.juntar(antes, pagina),
        );
        setPedindo(null);
      })
      .catch((e: ErroDeListas) => {
        if (minha !== versao.current) return;
        // Falhou relendo do começo: o que estava na tela já não vale.
        if (depois === null) setDados(null);
        setErro(e);
        setPedindo(null);
      });
  }, []);

  const recarregar = useCallback(() => pedir(null), [pedir]);
  // biome-ignore lint/correctness/useExhaustiveDependencies: a chave nova pede a leitura de novo.
  useEffect(() => {
    setDados(null);
    recarregar();
    return () => {
      versao.current += 1;
    };
  }, [recarregar, chave]);

  const proxima = dados?.proxima ?? null;
  return {
    dados,
    erro,
    pedindo,
    recarregar,
    carregarMais: () => {
      if (proxima !== null && pedindo === null) pedir(proxima);
    },
  };
}

export const juntarItens = <T>(
  antes: { itens: T[]; proxima: string | null },
  mais: { itens: T[]; proxima: string | null },
) => ({ itens: [...antes.itens, ...mais.itens], proxima: mais.proxima });
