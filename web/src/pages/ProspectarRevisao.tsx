import { useEffect, useRef, useState } from "react";
import type { PlanoCriado, ProspeccaoIniciada } from "../prospeccao/fonte";
import type { Aprovacao } from "../prospeccao/formulario";
import { ROTULO_ESCOPO, ROTULO_TIPO } from "../prospeccao/rotulos";
import type { QueryPlan } from "../prospeccao/tipos";
import { ProspectarInicio } from "./ProspectarInicio";
import { ProspectarPrevia } from "./ProspectarPrevia";

const lista = (itens: readonly string[]) =>
  itens.length ? itens.join(", ") : "—";

function Resumo({
  plano,
  aprovacao,
}: {
  plano: QueryPlan;
  aprovacao: Aprovacao;
}) {
  const linhas: [string, string][] = [
    ["Objetivo", plano.texto || "—"],
    ["UFs", lista(plano.ufs)],
    ["Municípios", lista(plano.municipios)],
    ["CNAEs", lista(plano.cnaes)],
    ["Tipos de negócio", lista(plano.tipos_negocio.map((t) => ROTULO_TIPO[t]))],
    ["ICP (referência)", plano.icp ?? "—"],
    ["Oferta (referência)", plano.oferta ?? "—"],
    ["Meta (alvo)", `até ${plano.meta.toLocaleString("pt-BR")} candidatos`],
    [
      "Orçamento",
      `até ${plano.orcamento.toLocaleString("pt-BR")} registros lidos`,
    ],
    ["Escopo", ROTULO_ESCOPO[plano.escopo]],
    ["Exclusões", String(plano.exclusoes.length)],
    ["Aprovação", aprovacao === "manual" ? "Manual, na prévia" : "Automática"],
  ];
  return (
    <dl className="pq-resumo-plano">
      {linhas.map(([nome, valor]) => (
        <div key={nome}>
          <dt>{nome}</dt>
          <dd>{valor}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Revisão do plano criado: resumo, prévia paginada com seleção e o passo do orçamento. */
export function ProspectarRevisao({
  criado,
  aprovacao,
  aoEditar,
  aoIniciada,
}: {
  criado: PlanoCriado;
  aprovacao: Aprovacao;
  aoEditar: () => void;
  aoIniciada: (iniciada: ProspeccaoIniciada) => void;
}) {
  const [selecionados, setSelecionados] = useState<ReadonlySet<string>>(
    new Set(),
  );
  const titulo = useRef<HTMLHeadingElement>(null);
  const manual = aprovacao === "manual";
  const { plano_sha256: sha, plano } = criado;

  useEffect(() => titulo.current?.focus(), []);

  function alternar(identidade: string, marcado: boolean) {
    setSelecionados((antes) => {
      const depois = new Set(antes);
      if (marcado) depois.add(identidade);
      else depois.delete(identidade);
      return depois;
    });
  }

  return (
    <div className="pq-revisao">
      <section aria-labelledby="pq-plano" className="card pq-plano">
        <h2 id="pq-plano" ref={titulo} tabIndex={-1}>
          Revisão do plano
        </h2>
        <Resumo plano={plano} aprovacao={aprovacao} />
        <p className="muted">
          Plano <span className="mono">{sha.slice(0, 12)}</span>. A validação
          deste formulário não substitui a do servidor.
        </p>
        <div className="pq-acoes">
          <button type="button" className="btn ghost sm" onClick={aoEditar}>
            Editar plano
          </button>
        </div>
      </section>
      <ProspectarPrevia
        sha={sha}
        plano={plano}
        manual={manual}
        selecionados={selecionados}
        aoAlternar={alternar}
        aoEditar={aoEditar}
      />
      <ProspectarInicio
        sha={sha}
        plano={plano}
        manual={manual}
        selecionados={selecionados}
        aoIniciada={aoIniciada}
      />
    </div>
  );
}
