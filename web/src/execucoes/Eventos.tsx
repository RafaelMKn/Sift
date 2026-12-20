import { agruparPorFonte } from "./funil";
import { instante } from "./rotulos";
import type { EventoDeExecucao } from "./tipos";

export const LIMITE_POR_FONTE = 20;

export function EventosPorFonte({
  eventos,
  disponivel = true,
}: {
  eventos: readonly EventoDeExecucao[];
  /** Falso quando a fonte não tem eventos: o bloco diz isso e não conta nada. */
  disponivel?: boolean;
}) {
  const grupos = agruparPorFonte(eventos);
  return (
    <section className="card exec-bloco" aria-labelledby="exec-eventos">
      <h2 id="exec-eventos">Eventos por fonte</h2>
      {!disponivel ? (
        <p className="muted">
          Ainda não disponível: a API de tarefas não registra eventos.
        </p>
      ) : grupos.length === 0 ? (
        <p className="muted">Nenhum evento registrado até agora.</p>
      ) : (
        grupos.map(({ fonte, eventos: lista }) => (
          <div key={fonte} className="exec-fonte">
            <h3>
              {fonte} <span className="muted num">({lista.length})</span>
            </h3>
            <ol className="exec-eventos">
              {lista.slice(-LIMITE_POR_FONTE).map((e) => (
                <li key={e.sequencia}>
                  <span className="mono">#{e.sequencia}</span> {e.evento}{" "}
                  <span className="muted">{instante(e.ts)}</span>
                </li>
              ))}
            </ol>
            {lista.length > LIMITE_POR_FONTE && (
              <p className="muted">
                Mostrando os {LIMITE_POR_FONTE} mais recentes de {lista.length}.
              </p>
            )}
          </div>
        ))
      )}
    </section>
  );
}
