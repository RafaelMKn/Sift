import { calcularFunil, type Funil as DadosDoFunil } from "./funil";
import type { ItemDeTrabalho, Orcamento, Progresso } from "./tipos";

const CAMPOS: ReadonlyArray<readonly [keyof DadosDoFunil, string]> = [
  ["encontrados", "Encontrados (com repetições)"],
  ["unicos", "Únicos"],
  ["investigados", "Investigados"],
  ["emExecucao", "Em execução"],
  ["pendentes", "Pendentes"],
  ["falhos", "Falharam"],
  ["cancelados", "Cancelados"],
];

function Detalhado({ funil }: { funil: DadosDoFunil }) {
  return (
    <>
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
    </>
  );
}

/** Só o que a API de tarefas informa: itens feitos e total. Nada de etapa nem de fonte. */
function SoProgresso({ progresso }: { progresso: Progresso }) {
  return (
    <>
      <dl className="exec-funil">
        <div>
          <dt>Feitos</dt>
          <dd className="num">{progresso.feitos}</dd>
        </div>
        <div>
          <dt>Total</dt>
          <dd className="num">{progresso.total}</dd>
        </div>
      </dl>
      {progresso.total > 0 && (
        <progress
          className="exec-progresso"
          max={progresso.total}
          value={progresso.feitos}
          aria-label="Itens feitos"
        />
      )}
      <p className="muted">
        O funil detalhado por etapa e por fonte ainda não está disponível.
      </p>
    </>
  );
}

/**
 * Com itens, o funil completo. Sem itens, só `feitos` e `total` (se a fonte os
 * informa) ou o aviso de que ainda não há dado: nenhum outro contador aparece.
 */
export function Funil({
  itens,
  progresso = null,
}: {
  itens: readonly ItemDeTrabalho[] | null;
  progresso?: Progresso | null;
}) {
  return (
    <section className="card exec-bloco" aria-labelledby="exec-funil">
      <h2 id="exec-funil">Funil</h2>
      {itens ? (
        <Detalhado funil={calcularFunil(itens)} />
      ) : progresso ? (
        <SoProgresso progresso={progresso} />
      ) : (
        <p className="muted">
          Ainda não disponível: a fonte não informou itens.
        </p>
      )}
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
        <p className="muted">
          Ainda não disponível: a fonte não informou meta nem orçamento.
        </p>
      )}
    </section>
  );
}
