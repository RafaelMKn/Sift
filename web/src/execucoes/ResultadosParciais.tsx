import { EstadoTag, ROTULO_ITEM } from "./rotulos";
import type { ItemDeTrabalho } from "./tipos";

export function ResultadosParciais({
  itens,
}: {
  /** Nulo quando a fonte não expõe o resultado parcial dos itens. */
  itens: readonly ItemDeTrabalho[] | null;
}) {
  const comResultado = (itens ?? []).filter(
    (i) => i.resultado_parcial !== null,
  );
  return (
    <section className="card exec-bloco" aria-labelledby="exec-parciais">
      <h2 id="exec-parciais">Resultados parciais</h2>
      {itens === null ? (
        <p className="muted">
          Ainda não disponível: a API de tarefas não expõe o resultado parcial
          dos itens.
        </p>
      ) : comResultado.length === 0 ? (
        <p className="muted">Nenhum item guardou resultado parcial.</p>
      ) : (
        <ul className="exec-parciais">
          {comResultado.map((i) => (
            <li key={i.work_item_id}>
              <details>
                <summary>
                  <span className="mono">{i.recurso}</span>{" "}
                  <EstadoTag rotulo={ROTULO_ITEM[i.estado]} />
                </summary>
                <pre className="mono">
                  {JSON.stringify(i.resultado_parcial, null, 2)}
                </pre>
              </details>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
