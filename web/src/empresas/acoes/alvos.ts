// O que dá para pedir de uma empresa (issue 492): Atualizar vale por investigação
// original, e Reanalisar, por prospecção.
import type {
  LimitesDaInvestigacao,
  OrcamentoDaProspeccao,
} from "../../prospeccao/investigacao/tipos";
import type { Dossie, InvestigacaoDoDossie } from "../dossie";
import { dia } from "../rotulos";

export interface Alvo {
  /** A investigação original, ou a prospecção. */
  chave: string;
  rotulo: string;
  prospeccao: string;
}

const nomeDe = ({ numero, data }: InvestigacaoDoDossie) =>
  `Investigação ${numero} · ${data === null ? "data não informada" : dia(data)}`;

const marcarMaisNovo = (alvos: Alvo[]) =>
  alvos.map((a, i) =>
    i === 0 && alvos.length > 1
      ? { ...a, rotulo: `${a.rotulo} (mais recente)` }
      : a,
  );

/** Uma por investigação original: é só ela que o servidor aceita atualizar. */
export function alvosDaAtualizacao(
  lista: readonly InvestigacaoDoDossie[],
): Alvo[] {
  // A lista vem da mais nova para a mais antiga. A original, se veio nela, dá o nome.
  const porOriginal = new Map<string, InvestigacaoDoDossie>();
  for (const i of lista) {
    const original = i.original_id;
    if (original === null) continue;
    if (!porOriginal.has(original) || i.investigation_run_id === original)
      porOriginal.set(original, i);
  }
  const ordenadas = [...porOriginal].sort(
    ([, a], [, b]) => b.numero - a.numero,
  );
  return marcarMaisNovo(
    ordenadas.flatMap(([chave, i]) =>
      i.prospecting_run_id === null
        ? []
        : [{ chave, prospeccao: i.prospecting_run_id, rotulo: nomeDe(i) }],
    ),
  );
}

export function alvosDaReanalise(
  lista: readonly InvestigacaoDoDossie[],
): Alvo[] {
  const porProspeccao = new Map<string, Alvo>();
  for (const i of lista) {
    const p = i.prospecting_run_id;
    if (p === null || porProspeccao.has(p)) continue;
    const rotulo = `Prospecção da ${nomeDe(i)}`;
    porProspeccao.set(p, { chave: p, prospeccao: p, rotulo });
  }
  return marcarMaisNovo([...porProspeccao.values()]);
}

/** Por que a empresa não tem o que atualizar nem reanalisar. */
export function motivoSemAcoes(dossie: Dossie): string {
  const { investigacoes, investigacoes_total: total } = dossie;
  const fim = "não há o que atualizar nem reanalisar.";
  if (total === 0) return `Esta empresa ainda não tem investigação: ${fim}`;
  if (
    total === investigacoes.length &&
    investigacoes.every((i) => i.tipo === "migrada")
  )
    return `Esta empresa só tem investigações migradas: ${fim}`;
  return `Nenhuma das investigações listadas veio de uma prospecção: ${fim}`;
}

/** Os limites de uma investigação: a sugestão da prospecção dividida pelas empresas. */
export function limitesDeUma({
  sugestao,
  candidatos,
}: OrcamentoDaProspeccao): LimitesDaInvestigacao | null {
  if (!sugestao || !candidatos) return null;
  const parte = (total: number) => Math.floor(total / candidatos);
  const limites = {
    acoes: parte(sugestao.acoes),
    bytes: parte(sugestao.bytes),
    tokens: parte(sugestao.tokens),
  };
  return limites.acoes > 0 && limites.bytes > 0 ? limites : null;
}
