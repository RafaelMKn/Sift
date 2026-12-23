import { AvisoDeErro } from "./Avisos";
import { instante } from "./rotulos";
import type { EventoListado } from "./tipos";

export const LIMITE_DE_EVENTOS = 50;

function Lista({ eventos }: { eventos: readonly EventoListado[] }) {
  return (
    <>
      <ol className="exec-eventos" aria-labelledby="exec-eventos">
        {eventos.slice(-LIMITE_DE_EVENTOS).map((e) => (
          <li key={e.sequencia}>
            <span className="mono">#{e.sequencia}</span> {e.evento}{" "}
            <span className="muted">{instante(e.ts)}</span>
          </li>
        ))}
      </ol>
      {eventos.length > LIMITE_DE_EVENTOS && (
        <p className="muted">
          Mostrando os {LIMITE_DE_EVENTOS} mais recentes de {eventos.length}.
        </p>
      )}
    </>
  );
}

/** O que um leitor de tela ouve quando a lista muda. */
function anuncio(total: number): string {
  return total === 1 ? "1 evento carregado." : `${total} eventos carregados.`;
}

function Conteudo({
  eventos,
  erro,
}: {
  eventos: readonly EventoListado[] | null;
  erro: string | null;
}) {
  if (!eventos?.length) {
    if (erro) return null;
    return eventos ? (
      <p className="muted">Nenhum evento registrado até agora.</p>
    ) : (
      <p role="status" className="muted">
        Carregando os eventos…
      </p>
    );
  }
  return <Lista eventos={eventos} />;
}

/**
 * Os eventos da execução em ordem de sequência. A API não informa a fonte de
 * cada evento, então o bloco não os separa nem atribui fonte.
 */
export function Eventos({
  eventos,
  erro = null,
  aoTentarDeNovo,
  disponivel = true,
}: {
  /** Nulo enquanto a primeira leitura não volta. */
  eventos: readonly EventoListado[] | null;
  erro?: string | null;
  aoTentarDeNovo: () => void;
  /** Falso quando a fonte não tem eventos: o bloco diz isso e não conta nada. */
  disponivel?: boolean;
}) {
  return (
    <section className="card exec-bloco" aria-labelledby="exec-eventos">
      <h2 id="exec-eventos">Eventos</h2>
      {disponivel ? (
        <>
          {erro && (
            <AvisoDeErro
              titulo="Não foi possível carregar os eventos."
              detalhe={`${erro} O resto da tela segue atualizado.`}
              aoTentarDeNovo={aoTentarDeNovo}
            />
          )}
          <Conteudo eventos={eventos} erro={erro} />
          <p className="sr-only" aria-live="polite">
            {eventos?.length ? anuncio(eventos.length) : ""}
          </p>
        </>
      ) : (
        <p className="muted">
          Ainda não disponível: a fonte não informa eventos.
        </p>
      )}
    </section>
  );
}
