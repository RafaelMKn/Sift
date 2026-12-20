import { useEffect, useRef } from "react";
import type { Prospeccao, ResultadoDaSelecao } from "../prospeccao/tiposApi";
import { ProspectarDuplicar } from "./ProspectarDuplicar";
import { plural } from "./ProspectarResumo";
import { ROTULO_DO_MODO } from "./ProspectarSelecao";

/** Quantas execuções criadas a tela lista; o resto vem na contagem. */
export const EXECUCOES_LISTADAS = 10;

/** O resultado da seleção: criada agora ou repetição idempotente (nada novo foi criado). */
export function ProspectarSelecionada({
  prospeccao,
  resultado,
  aoDuplicada,
  aoRecomecar,
}: {
  prospeccao: Prospeccao;
  resultado: ResultadoDaSelecao;
  aoDuplicada: (copia: Prospeccao) => void;
  aoRecomecar: () => void;
}) {
  const titulo = useRef<HTMLHeadingElement>(null);
  useEffect(() => titulo.current?.focus(), []);
  const { execucoes } = resultado;
  const total = plural(execucoes.length, "execução", "execuções");
  return (
    <section aria-labelledby="pq-selecionada" className="card pq-iniciada">
      <h2 id="pq-selecionada" ref={titulo} tabIndex={-1}>
        {resultado.criada ? "Seleção feita" : "Seleção já feita"}
      </h2>
      <p role="status">
        {resultado.criada
          ? `${total} na fila, uma para cada candidato selecionado, no modo ${ROTULO_DO_MODO[resultado.modo]}.`
          : `Esta seleção já tinha sido feita no modo ${ROTULO_DO_MODO[resultado.modo]}: as ${total} que ela criou continuam na fila e nenhuma execução nova foi criada.`}
      </p>
      <p className="muted">
        Prospecção <span className="mono">{resultado.prospecting_run_id}</span>.
        O início de cada execução é do executor, não desta tela.
      </p>
      <div className="pq-tabela">
        <table aria-label="Execuções criadas">
          <thead>
            <tr>
              <th scope="col">Candidato</th>
              <th scope="col">Execução</th>
            </tr>
          </thead>
          <tbody>
            {execucoes.slice(0, EXECUCOES_LISTADAS).map((e) => (
              <tr key={e.investigation_run_id}>
                <td className="mono">{e.identidade}</td>
                <td className="mono">{e.investigation_run_id}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {execucoes.length > EXECUCOES_LISTADAS && (
        <p className="muted">
          e mais{" "}
          {plural(
            execucoes.length - EXECUCOES_LISTADAS,
            "execução",
            "execuções",
          )}
          .
        </p>
      )}
      <div className="pq-acoes">
        <ProspectarDuplicar prospeccao={prospeccao} aoDuplicada={aoDuplicada} />
        <button type="button" className="btn ghost sm" onClick={aoRecomecar}>
          Nova prospecção
        </button>
      </div>
    </section>
  );
}
