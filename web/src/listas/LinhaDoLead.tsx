/** A linha de um Lead, igual na lista de pesquisa e nos acionáveis. */
import { NomeDoAlvo, nomeEmTexto } from "./NomeDoAlvo";
import {
  type LeadComEntrega,
  type LeadDaPesquisa,
  MOTIVOS_DO_LEAD_BLOQUEADO,
} from "./tipos";

export type Acao = "entregar" | "retirar" | "bloquear";
export type Pedir = (acao: Acao, lead: LeadComEntrega) => void;

export const nomeDo = (l: LeadComEntrega) =>
  nomeEmTexto(l.alvo_tipo, l.alvo_id, l.empresa);

/** Só a lista de pesquisa diz quem está bloqueado; os prontos nunca estão. */
type LeadDaLinha = LeadComEntrega & Partial<LeadDaPesquisa>;

function Bloqueado({ lead }: { lead: LeadDaLinha }) {
  if (!lead.bloqueado) return null;
  return (
    <span className="listas-bloqueado">
      <span className="tag warn">Bloqueado</span>
      {lead.motivo_do_bloqueio && (
        <span className="listas-lugar">
          Não registre entrega:{" "}
          {MOTIVOS_DO_LEAD_BLOQUEADO[lead.motivo_do_bloqueio]}.
        </span>
      )}
    </span>
  );
}

export function Linha({
  lead,
  acoes,
  pedir,
  verBriefing,
}: {
  lead: LeadDaLinha;
  acoes: Acao[];
  pedir: Pedir;
  verBriefing?: () => void;
}) {
  const rotulos: Record<Acao, string> = {
    entregar: "Registrar entrega",
    retirar: "Retirar",
    bloquear: "Bloquear",
  };
  return (
    <li>
      <NomeDoAlvo
        tipo={lead.alvo_tipo}
        id={lead.alvo_id}
        empresa={lead.empresa}
      />
      {lead.ja_entregue && <span className="tag ok">Entregue</span>}
      <span className="listas-acoes">
        <Bloqueado lead={lead} />
        {verBriefing && (
          <button
            type="button"
            className="btn ghost sm"
            aria-label={`Ver briefing: ${nomeDo(lead)}`}
            onClick={verBriefing}
          >
            Ver briefing
          </button>
        )}
        {acoes
          .filter(
            (a) => a !== "entregar" || !(lead.ja_entregue || lead.bloqueado),
          )
          .map((a) => (
            <button
              key={a}
              type="button"
              className="btn ghost sm"
              aria-label={`${rotulos[a]}: ${nomeDo(lead)}`}
              onClick={() => pedir(a, lead)}
            >
              {rotulos[a]}
            </button>
          ))}
      </span>
    </li>
  );
}
