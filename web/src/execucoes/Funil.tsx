import type { Funil as DadosDoFunil } from "./funil";
import type { Orcamento } from "./tipos";

const CAMPOS: ReadonlyArray<readonly [keyof DadosDoFunil, string]> = [
  ["encontrados", "Encontrados (com repetições)"],
  ["unicos", "Únicos"],
  ["investigados", "Investigados"],
  ["emExecucao", "Em execução"],
  ["pendentes", "Pendentes"],
  ["falhos", "Falharam"],
  ["cancelados", "Cancelados"],
];

export function Funil({ funil }: { funil: DadosDoFunil }) {
  return (
    <section className="card exec-bloco" aria-labelledby="exec-funil">
      <h2 id="exec-funil">Funil</h2>
      <dl className="exec-funil">
        {CAMPOS.map(([campo, rotulo]) => (
          <div key={campo}>
            <dt>{rotulo}</dt>
            <dd className="num">{funil[campo]}</dd>
          </div>
        ))}
      </dl>
      <p className="muted">
        Os números contam registros únicos pela chave acao, recurso e escopo; a
        repetição só entra em “Encontrados”.
      </p>
    </section>
  );
}

export function OrcamentoDaExecucao({
  orcamento,
}: {
  orcamento: Orcamento | null;
}) {
  return (
    <section className="card exec-bloco" aria-labelledby="exec-orcamento">
      <h2 id="exec-orcamento">Meta e orçamento</h2>
      {orcamento ? (
        <>
          <p>
            Meta: <strong className="num">{orcamento.meta}</strong>
          </p>
          <p>
            Orçamento gasto:{" "}
            <strong className="num">
              {orcamento.lidos} de {orcamento.orcamento}
            </strong>{" "}
            registros lidos
          </p>
          <progress
            className="exec-progresso"
            max={orcamento.orcamento}
            value={Math.min(orcamento.lidos, orcamento.orcamento)}
            aria-label="Orçamento gasto"
          />
        </>
      ) : (
        <p className="muted">A fonte não informou meta nem orçamento.</p>
      )}
    </section>
  );
}
