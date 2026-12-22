import { calcularFunil, type Funil as DadosDoFunil } from "./funil";
import {
  ESTADOS_ITEM,
  type EstadoItem,
  type FunilPorEstado,
  type ItemDeTrabalho,
  type Orcamento,
  type Progresso,
} from "./tipos";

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

const ROTULO_NO_FUNIL: Record<EstadoItem, string> = {
  pendente: "Pendentes",
  em_execucao: "Em execução",
  concluido: "Concluídos",
  falhou: "Falharam",
  cancelado: "Cancelados",
};

function BarraDeProgresso({ feitos, total }: Progresso) {
  if (total === 0) return null;
  return (
    <progress
      className="exec-progresso"
      max={total}
      value={feitos}
      aria-label="Itens feitos"
    />
  );
}

function SemFunilPorFonte() {
  return <p className="muted">Funil por fonte: ainda não disponível.</p>;
}

/** O campo `funil` como veio: nada é somado, estimado nem deduzido dele. */
function PorEstado({
  funil,
  progresso,
}: {
  funil: FunilPorEstado;
  progresso: Progresso | null;
}) {
  return (
    <>
      <dl className="exec-funil">
        {ESTADOS_ITEM.map((estado) => (
          <div key={estado}>
            <dt>{ROTULO_NO_FUNIL[estado]}</dt>
            <dd className="num">{funil[estado]}</dd>
          </div>
        ))}
      </dl>
      {progresso && (
        <>
          <BarraDeProgresso {...progresso} />
          <p className="num">
            {progresso.feitos} de {progresso.total} itens feitos
          </p>
        </>
      )}
      <SemFunilPorFonte />
    </>
  );
}

/** Sem o campo `funil`, só o que a API sempre informou: itens feitos e total. */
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
      <BarraDeProgresso {...progresso} />
      <p className="muted">O servidor não informou a contagem por estado.</p>
      <SemFunilPorFonte />
    </>
  );
}

/**
 * Com os itens completos, o funil calculado deles. Sem eles, a contagem por
 * estado que a fonte informa; sem ela, só `feitos` e `total`; sem nada, o aviso
 * de que ainda não há dado. Nenhum outro contador aparece.
 */
export function Funil({
  itens,
  funil = null,
  progresso = null,
}: {
  itens: readonly ItemDeTrabalho[] | null;
  funil?: FunilPorEstado | null;
  progresso?: Progresso | null;
}) {
  return (
    <section className="card exec-bloco" aria-labelledby="exec-funil">
      <h2 id="exec-funil">Funil</h2>
      {itens ? (
        <Detalhado funil={calcularFunil(itens)} />
      ) : funil ? (
        <PorEstado funil={funil} progresso={progresso} />
      ) : progresso ? (
        <SoProgresso progresso={progresso} />
      ) : (
        <p className="muted">
          Ainda não disponível: a fonte não informou contagens.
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
