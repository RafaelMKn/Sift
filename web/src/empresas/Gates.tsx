// Gates e cobertura como o servidor os leu: a tela só traduz, não calcula.
import type { CoberturaDoAlvo, GatesDaOferta } from "./dossie";
import { GRUPOS } from "./rotulosDoDossie";
import {
  acaoDoGate,
  estadoDaQualificacao,
  motivoDeDesatualizacao,
  motivoDoGate,
  NOMES_DOS_GATES,
  resultadoDoGate,
  rotuloDoTipoDeNegocio,
} from "./rotulosDosGates";

type Dono = (id: string | null) => string;

type UmGate = GatesDaOferta["gates"][number];

// O gate é o gravado; o bloqueio é o de agora, em qualquer situação (issues 431 e
// 492). "Bloqueada" sem o sinal do servidor também vale: a situação já o diz.
export const comBloqueioNovo = (o: GatesDaOferta, g: UmGate) =>
  g.gate === "bloqueios" &&
  g.resultado === "passou" &&
  (o.bloqueio_ativo || o.estado === "blocked");

function Gate({ g, bloqueioNovo }: { g: UmGate; bloqueioNovo: boolean }) {
  const { texto, classe } = bloqueioNovo
    ? { texto: "Bloqueio novo", classe: "err" }
    : resultadoDoGate(g.resultado, g.codigo);
  return (
    <li data-gate={g.gate}>
      <p>
        <strong>{NOMES_DOS_GATES[g.gate] ?? "Gate não reconhecido"}</strong>{" "}
        <span className={`tag dot ${classe}`}>{texto}</span>
      </p>
      <p className="muted">
        {bloqueioNovo
          ? "Há um bloqueio criado depois da última avaliação. Ele vale até ser desfeito."
          : motivoDoGate(g.codigo)}
        {g.acao !== null && ` O que resolve: ${acaoDoGate(g.acao)}.`}
      </p>
    </li>
  );
}

// Com bloqueio ativo, a linha não diz que a empresa está pronta, e avisa dele se a
// avaliação gravada não o viu; sem bloqueio ativo, é a do servidor (issue 537).
function Situacao({ o }: { o: GatesDaOferta }) {
  const novo = o.bloqueio_ativo && o.gates.some((g) => comBloqueioNovo(o, g));
  const estado =
    o.bloqueio_ativo && o.estado === "actionable" ? "blocked" : o.estado;
  return (
    <p>
      Situação: {estadoDaQualificacao(estado)}
      {o.motivos_de_stale.length > 0 &&
        ` (${o.motivos_de_stale.map(motivoDeDesatualizacao).join("; ")})`}
      {novo && " · há um bloqueio novo"}
    </p>
  );
}

export function ListaDeGates({
  gates,
  dono,
}: {
  gates: readonly GatesDaOferta[] | null;
  dono: Dono;
}) {
  if (!gates?.length)
    return (
      <p className="muted">Nenhuma qualificação gravada para esta empresa.</p>
    );
  return (
    <ul className="emp-itens">
      {gates.map((o) => (
        <li
          key={JSON.stringify([o.oferta_id, o.establishment_id])}
          className="emp-analise"
        >
          <h3>
            {o.nome ?? o.oferta_id} · {dono(o.establishment_id)}
          </h3>
          <Situacao o={o} />
          <ul className="emp-itens">
            {o.gates.map((g) => (
              <Gate key={g.gate} g={g} bloqueioNovo={comBloqueioNovo(o, g)} />
            ))}
          </ul>
        </li>
      ))}
    </ul>
  );
}

const nomeDoGrupo = (grupo: string) =>
  GRUPOS.find(([id]) => id === grupo)?.[1] ?? "Outro grupo";

const medida = ({ cobertos, aplicaveis }: CoberturaDoAlvo["grupos"][number]) =>
  cobertos === null || aplicaveis === null
    ? "sem eixo aplicável"
    : `${cobertos} de ${aplicaveis} eixos cobertos`;

export function Cobertura({
  cobertura,
  dono,
}: {
  cobertura: readonly CoberturaDoAlvo[] | null;
  dono: Dono;
}) {
  if (!cobertura?.length)
    return (
      <p className="muted">
        Cobertura indisponível: o tipo de negócio não foi gravado.
      </p>
    );
  return (
    <>
      {cobertura.map((c) => (
        <div key={c.establishment_id ?? ""}>
          <h3>Cobertura · {dono(c.establishment_id)}</h3>
          {c.tipo_negocio === null ? (
            <p className="muted">
              Indisponível: o tipo de negócio não foi gravado.
            </p>
          ) : (
            <>
              <p className="muted">
                Tipo de negócio: {rotuloDoTipoDeNegocio(c.tipo_negocio)}
              </p>
              <dl className="emp-campos">
                {c.grupos.map((g) => (
                  <div key={g.grupo}>
                    <dt>{nomeDoGrupo(g.grupo)}</dt>
                    <dd>{medida(g)}</dd>
                  </div>
                ))}
              </dl>
            </>
          )}
        </div>
      ))}
    </>
  );
}
