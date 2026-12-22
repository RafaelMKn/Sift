import { useState } from "react";
import { AvisoDeErro } from "./Avisos";
import { agruparPorFonte, informaFonte } from "./funil";
import { instante, rotuloDoEvento, situacaoDaLeitura } from "./rotulos";
import type { EventoDeExecucao } from "./tipos";
import type { Recurso } from "./useRecurso";

export const LIMITE_DE_EVENTOS = 20;

/** O que a `carga` diz do evento: a ação do item ou o motivo da transição, se vierem em texto. */
function detalheDoEvento({ carga }: EventoDeExecucao): string {
  const partes = [carga.acao, carga.motivo].filter(
    (v) => typeof v === "string" && v,
  );
  return partes.length > 0 ? ` (${partes.join(", ")})` : "";
}

function ListaDeEventos({ eventos }: { eventos: readonly EventoDeExecucao[] }) {
  const [todos, setTodos] = useState(false);
  const visiveis = todos ? eventos : eventos.slice(-LIMITE_DE_EVENTOS);
  return (
    <>
      <ol className="exec-eventos">
        {visiveis.map((e) => (
          <li key={e.sequencia}>
            <span className="mono">#{e.sequencia}</span>{" "}
            {rotuloDoEvento(e.evento)}
            {detalheDoEvento(e)} <span className="muted">{instante(e.ts)}</span>
          </li>
        ))}
      </ol>
      {eventos.length > LIMITE_DE_EVENTOS && (
        <button
          type="button"
          className="btn ghost sm exec-mais"
          aria-expanded={todos}
          onClick={() => setTodos(!todos)}
        >
          {todos
            ? `Mostrar só os ${LIMITE_DE_EVENTOS} mais recentes`
            : `Mostrar todos os ${eventos.length} eventos`}
        </button>
      )}
    </>
  );
}

/** Só agrupa por fonte quando algum evento a informa; a API de tarefas não informa nenhuma. */
function Conteudo({ eventos }: { eventos: readonly EventoDeExecucao[] }) {
  if (eventos.length === 0) return null;
  if (!informaFonte(eventos)) return <ListaDeEventos eventos={eventos} />;
  return agruparPorFonte(eventos).map(({ fonte, eventos: lista }) => (
    <div key={fonte} className="exec-fonte">
      <h3>
        {fonte} <span className="muted num">({lista.length})</span>
      </h3>
      <ListaDeEventos eventos={lista} />
    </div>
  ));
}

export function Eventos({
  recurso,
  disponivel,
}: {
  recurso: Recurso<EventoDeExecucao[]>;
  /** Falso quando a fonte não tem eventos: o bloco diz isso e não conta nada. */
  disponivel: boolean;
}) {
  const eventos = recurso.dados ?? [];
  const situacao = situacaoDaLeitura(recurso, {
    carregando: "Carregando os eventos…",
    pronto: eventos.length === 0 ? "Nenhum evento registrado até agora." : "",
  });
  return (
    <>
      {situacao.erro && (
        <AvisoDeErro
          titulo="Não foi possível carregar os eventos."
          detalhe={`${situacao.erro} O resto da tela segue atualizado.`}
          aoTentarDeNovo={recurso.recarregar}
        />
      )}
      <section className="card exec-bloco" aria-labelledby="exec-eventos">
        <h2 id="exec-eventos">
          {informaFonte(eventos) ? "Eventos por fonte" : "Eventos"}
        </h2>
        <p className="muted" aria-live="polite">
          {disponivel
            ? situacao.texto
            : "Ainda não disponível: a fonte não informa eventos."}
        </p>
        <Conteudo eventos={eventos} />
      </section>
    </>
  );
}
