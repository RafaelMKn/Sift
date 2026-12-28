// As investigações da empresa, com o que cada uma deixou de lado (issue 492).
import { motivoEmPalavras } from "../execucoes/investigacaoFrases";
import { instante, ROTULO_EXECUCAO } from "../execucoes/rotulos";
import type { Dossie, Evento, InvestigacaoDoDossie } from "./dossie";
import { dia } from "./rotulos";
import {
  rotuloDoDescarte,
  rotuloDoEvento,
  rotuloDoTipoDeInvestigacao,
} from "./rotulosDoDossie";

const ESTADOS: Record<string, { texto: string; classe: string }> =
  ROTULO_EXECUCAO;
const ESTADO_NAO_RECONHECIDO = {
  texto: "Estado não reconhecido",
  classe: "neutral",
};

function descarte({ descartes }: InvestigacaoDoDossie) {
  if (descartes.length === 0) return "não informado";
  return descartes
    .map((d) => `${rotuloDoDescarte(d.codigo)} (${d.quantidade})`)
    .join("; ");
}

function Eventos({ eventos }: { eventos: readonly Evento[] }) {
  if (eventos.length === 0)
    return <p className="muted">Nenhum evento registrado.</p>;
  return (
    <ol className="emp-linha-do-tempo">
      {eventos.map((e, i) => (
        // A lista é só de leitura e não muda de ordem.
        // biome-ignore lint/suspicious/noArrayIndexKey: eventos iguais no mesmo instante são possíveis
        <li key={i}>
          <time dateTime={e.quando}>{instante(e.quando, false)}</time> ·{" "}
          {rotuloDoEvento(e.evento)}
          {e.motivo !== null && ` · motivo: ${motivoEmPalavras(e.motivo)}`}
        </li>
      ))}
    </ol>
  );
}

function Investigacao({
  investigacao: i,
  eventos,
}: {
  investigacao: InvestigacaoDoDossie;
  eventos: readonly Evento[];
}) {
  const estado = ESTADOS[i.estado] ?? ESTADO_NAO_RECONHECIDO;
  return (
    <li className="emp-analise">
      <h3>
        Investigação {i.numero} · {rotuloDoTipoDeInvestigacao(i.tipo)}
      </h3>
      <p>
        <span className={`tag dot ${estado.classe}`}>{estado.texto}</span>{" "}
        <span className="muted">
          {i.data === null ? "data não informada" : dia(i.data)}
        </span>
      </p>
      <p>Descarte: {descarte(i)}</p>
      <Eventos eventos={eventos} />
    </li>
  );
}

const antigas = (n: number) =>
  n === 1
    ? "Há mais 1 investigação antiga que não aparece aqui."
    : `Há mais ${n} investigações antigas que não aparecem aqui.`;

export function LinhaDoTempo({ dossie }: { dossie: Dossie }) {
  const { investigacoes, investigacoes_total, linha_do_tempo } = dossie;
  const fora = investigacoes_total - investigacoes.length;
  return (
    <>
      <p className="muted">
        Uma investigação que falhou ou foi cancelada antes da análise pode não
        aparecer aqui. Descarte é uma pista que a investigação deixou de lado.
      </p>
      {investigacoes.length === 0 ? (
        <p className="muted">Nenhuma investigação registrada.</p>
      ) : (
        <ol className="emp-itens">
          {investigacoes.map((i) => (
            <Investigacao
              key={i.investigation_run_id}
              investigacao={i}
              eventos={linha_do_tempo.filter(
                (e) => e.investigacao === i.numero,
              )}
            />
          ))}
        </ol>
      )}
      {fora > 0 && <p className="muted">{antigas(fora)}</p>}
    </>
  );
}
