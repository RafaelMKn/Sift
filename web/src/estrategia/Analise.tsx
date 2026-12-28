// As contagens e a proposta da oferta escolhida, lidas juntas de uma vez só (issue 333).
import { useState } from "react";
import { useCarregar } from "../hooks";
import { Contagens } from "./Contagens";
import { comAsPalavras } from "./frases";
import { lerProposta, type Proposta } from "./historico";
import { CartaoDaProposta, type UsarNoFormulario } from "./Proposta";
import type { Vendas } from "./useHistorico";

export function Analise({
  vendas,
  aoUsar,
}: {
  vendas: Vendas;
  aoUsar: UsarNoFormulario;
}) {
  const leitura = useCarregar(() => comAsPalavras(lerProposta(vendas.oferta)));
  // A resposta de um pedido de proposta já traz as contagens: vale no lugar da leitura.
  const [pedida, setPedida] = useState<Proposta | null>(null);
  const dados = pedida ?? leitura.dados;
  const reler = () => {
    setPedida(null);
    vendas.recarregar();
    leitura.recarregar();
  };
  return (
    <>
      <Contagens
        oferta={vendas.oferta}
        dados={dados}
        erro={leitura.erro}
        tentar={reler}
        minimo={vendas.dados?.parametros.minimo_amostra ?? 0}
      />
      {dados && (
        <CartaoDaProposta
          vendas={vendas}
          dados={dados}
          receber={setPedida}
          reler={reler}
          aoUsar={aoUsar}
        />
      )}
    </>
  );
}
