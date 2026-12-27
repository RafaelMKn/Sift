import { useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { useCarregar } from "../hooks";
import { useProspeccao } from "../prospeccao/contexto";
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
  const { investigacao } = useProspeccao();
  // Sem a resposta do servidor a tela não afirma se a leitura está ligada.
  const { dados: orcamento } = useCarregar(
    () => investigacao.lerOrcamento(resultado.prospecting_run_id),
    [investigacao, resultado.prospecting_run_id],
  );
  const total = plural(execucoes.length, "execução", "execuções");
  return (
    <section aria-labelledby="pq-selecionada" className="card pq-iniciada">
      <h2 id="pq-selecionada" ref={titulo} tabIndex={-1}>
        {resultado.criada ? "Seleção feita" : "Seleção já feita"}
      </h2>
      <p role="status">
        {resultado.criada
          ? `${total} na fila, uma para cada candidato selecionado, no modo ${ROTULO_DO_MODO[resultado.modo]}.`
          : `Seleção anterior no modo ${ROTULO_DO_MODO[resultado.modo]} com ${total}. Nenhuma execução nova foi criada.`}
      </p>
      <p className="muted">
        Prospecção <span className="mono">{resultado.prospecting_run_id}</span>.
      </p>
      {execucoes.length > 0 && (
        <div className="pq-acoes">
          <Link
            className="btn"
            to={`/prospectar/${encodeURIComponent(resultado.prospecting_run_id)}/investigacao`}
          >
            Revisar sites e orçamento
          </Link>
          {orcamento && (
            <p className="muted">
              {orcamento.leitura_ativa
                ? "A leitura de sites está ligada. Confirmar o limite e os sites inicia a leitura deles."
                : "O leitor de sites está desligado. Confirmar não inicia leituras reais."}
            </p>
          )}
        </div>
      )}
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
