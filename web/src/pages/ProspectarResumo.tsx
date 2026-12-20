import type { Aprovacao } from "../prospeccao/formulario";
import { ROTULO_ESCOPO, ROTULO_TIPO } from "../prospeccao/rotulos";
import type { QueryPlan } from "../prospeccao/tipos";

const lista = (itens: readonly string[]) =>
  itens.length ? itens.join(", ") : "—";

export const plural = (n: number, um: string, varios: string) =>
  `${n.toLocaleString("pt-BR")} ${n === 1 ? um : varios}`;

/** O plano em linhas de resumo: o que a pessoa digitou, já normalizado. */
export function ResumoDoPlano({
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
