import { useRef, useState } from "react";
import { useCarregar } from "../hooks";
import { comAsPalavras } from "./frases";
import { lerHistorico } from "./historico";

/** O histórico enviado e a oferta que está sendo analisada. */
export function useHistorico() {
  const leitura = useCarregar(() => comAsPalavras(lerHistorico()));
  // `undefined`: ninguém escolheu. `null` é uma escolha: as linhas sem oferta.
  const [escolhida, escolherOferta] = useState<string | null | undefined>();
  /** O que acabou de acontecer com o histórico, anunciado no cartão dele. */
  const [aviso, avisar] = useState("");
  const situacao = useRef<HTMLParagraphElement>(null);
  /** Avisa e leva o foco para o aviso: o que tinha o foco pode sumir (L-127). */
  const anunciar = (texto: string) => {
    avisar(texto);
    situacao.current?.focus();
  };
  const historico = leitura.dados?.historico ?? null;
  const ofertas = historico?.ofertas ?? [];
  // Sem escolha, ou com uma que o histórico não tem, vale a primeira oferta.
  const achada = ofertas.find((o) => o.oferta === escolhida) ?? ofertas[0];
  return {
    ...leitura,
    historico,
    ofertas,
    oferta: achada?.oferta ?? null,
    escolherOferta,
    aviso,
    avisar,
    anunciar,
    situacao,
  };
}

export type Vendas = ReturnType<typeof useHistorico>;
