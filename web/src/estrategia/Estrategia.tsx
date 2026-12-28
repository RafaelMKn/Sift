import { useState } from "react";
import { useCarregar } from "../hooks";
import { Analise } from "./Analise";
import { Falhou } from "./Avisos";
import { ClienteIdeal, type Sugestao } from "./ClienteIdeal";
import { FormularioDePesos } from "./FormularioDePesos";
import { lerEstrategia } from "./fonte";
import { HistoricoDeVendas } from "./HistoricoDeVendas";
import { Limiar } from "./Limiar";
import { TesteDaVersao } from "./TesteNoHistorico";
import { useHistorico } from "./useHistorico";
import "./Estrategia.css";

export default function Estrategia() {
  const { dados, erro, carregando, recarregar } = useCarregar(lerEstrategia);
  const vendas = useHistorico();
  const [sugestao, setSugestao] = useState<
    (Sugestao & { historico: string }) | null
  >(null);
  const { historico, oferta } = vendas;
  // Sem linha aceita não há o que contar nem testar.
  const analisado = vendas.ofertas.length > 0 ? historico : null;

  return (
    <div className="page estrategia">
      <div className="page-head">
        <div>
          <h1>Estratégia</h1>
          <p className="muted">
            Quem é o cliente ideal, a partir de que nota uma empresa passa e o
            que pesa na ordem da fila.
          </p>
        </div>
      </div>
      {!dados && carregando && <p role="status">Carregando a estratégia…</p>}
      {erro && <Falhou erro={erro} tentar={recarregar} />}
      {dados && (
        <div className="est-grade">
          <Limiar estrategia={dados} recarregar={recarregar} />
          <FormularioDePesos estrategia={dados} recarregar={recarregar} />
          <ClienteIdeal
            icp={dados.icp}
            recarregar={recarregar}
            // Proposta de um histórico que já não vale não entra (L-110).
            sugestao={sugestao?.historico === historico?.id ? sugestao : null}
            teste={
              analisado
                ? (versao) => (
                    <TesteDaVersao
                      key={JSON.stringify([analisado.id, oferta, versao])}
                      versao={versao}
                      oferta={oferta}
                    />
                  )
                : undefined
            }
          />
          <HistoricoDeVendas vendas={vendas} />
          {analisado && (
            <Analise
              key={JSON.stringify([analisado.id, oferta])}
              vendas={vendas}
              aoUsar={(criterios, origem) =>
                setSugestao({ historico: analisado.id, criterios, origem })
              }
            />
          )}
        </div>
      )}
    </div>
  );
}
