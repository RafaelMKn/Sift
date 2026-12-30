import { useState } from "react";
import { AvisoDeErro } from "./Avisos";
import { calcularFunil, type Funil as DadosDoFunil } from "./funil";
import { ROTULO_ITEM } from "./rotulos";
import {
  ESTADOS_ITEM,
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

/** O campo `funil` como veio: nada é calculado nem derivado a partir dele. */
function PorEstado({ funil }: { funil: FunilPorEstado }) {
  return (
    <>
      <dl className="exec-funil">
        {ESTADOS_ITEM.map((estado) => (
          <div key={estado}>
            <dt>{ROTULO_ITEM[estado].texto}</dt>
            <dd className="num">{funil[estado]}</dd>
          </div>
        ))}
      </dl>
      <p className="muted">
        Itens de coleta e verificação por estado. O funil por fonte ainda não
        está disponível.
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

interface DadosDoBloco {
  itens: readonly ItemDeTrabalho[] | null;
  progresso?: Progresso | null;
  funil?: FunilPorEstado | null;
}

function ConteudoDoFunil({ itens, progresso, funil }: DadosDoBloco) {
  if (funil) return <PorEstado funil={funil} />;
  if (itens) return <Detalhado funil={calcularFunil(itens)} />;
  if (progresso) return <SoProgresso progresso={progresso} />;
  return (
    <p className="muted">Ainda não disponível: a fonte não informou itens.</p>
  );
}

/**
 * Com o `funil` da API, os cinco estados. Sem ele, só `feitos` e `total` (se a
 * fonte os informa) ou o aviso de que ainda não há dado: nenhum contador vira
 * zero. `funil` fora do contrato avisa e mantém o último que valeu.
 */
export function Funil({
  funil = null,
  funilInvalido = false,
  aoTentarDeNovo,
  ...dados
}: DadosDoBloco & {
  funilInvalido?: boolean;
  aoTentarDeNovo: () => void;
}) {
  const [ultimo, setUltimo] = useState(funil);
  // Guarda o último que valeu; uma resposta sem o campo (e sem erro) o esquece.
  if (!funilInvalido && funil !== ultimo) setUltimo(funil);
  return (
    <section className="card exec-bloco" aria-labelledby="exec-funil">
      <h2 id="exec-funil">Funil</h2>
      {funilInvalido && (
        <AvisoDeErro
          titulo="Não foi possível ler o funil."
          detalhe={`O servidor respondeu em um formato inesperado.${ultimo ? " Mostrando o último funil válido." : ""}`}
          aoTentarDeNovo={aoTentarDeNovo}
        />
      )}
      <ConteudoDoFunil {...dados} funil={funilInvalido ? ultimo : funil} />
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
