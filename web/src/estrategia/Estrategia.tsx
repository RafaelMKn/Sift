import { useCarregar } from "../hooks";
import { ClienteIdeal } from "./ClienteIdeal";
import { FormularioDePesos } from "./FormularioDePesos";
import { lerEstrategia } from "./fonte";
import { Limiar } from "./Limiar";
import "./Estrategia.css";

export default function Estrategia() {
  const { dados, erro, carregando, recarregar } = useCarregar(lerEstrategia);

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
      {erro && (
        <div role="alert" className="est-erro">
          <p>{erro}</p>
          <button className="btn ghost" type="button" onClick={recarregar}>
            Tentar de novo
          </button>
        </div>
      )}
      {dados && (
        <div className="est-grade">
          <Limiar estrategia={dados} recarregar={recarregar} />
          <FormularioDePesos estrategia={dados} recarregar={recarregar} />
          <ClienteIdeal icp={dados.icp} recarregar={recarregar} />
        </div>
      )}
    </div>
  );
}
