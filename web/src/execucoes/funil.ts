import type {
  EstadoItem,
  EventoDeExecucao,
  ItemDaExecucao,
  ItemDeTrabalho,
} from "./tipos";

export interface Funil {
  /** Registros recebidos, com as repetições. */
  encontrados: number;
  /** Registros únicos pela chave de idempotência (acao, recurso, escopo). */
  unicos: number;
  pendentes: number;
  emExecucao: number;
  investigados: number;
  falhos: number;
  cancelados: number;
}

const CAMPO_POR_ESTADO: Record<EstadoItem, keyof Funil> = {
  pendente: "pendentes",
  em_execucao: "emExecucao",
  concluido: "investigados",
  falhou: "falhos",
  cancelado: "cancelados",
};

export function chaveDeIdempotencia(item: ItemDaExecucao): string {
  return JSON.stringify([item.acao, item.recurso, item.escopo]);
}

/** Na repetição vale o registro atualizado por último; empate fica com o que chegou depois. */
export function itensUnicos(itens: readonly ItemDeTrabalho[]) {
  const porChave = new Map<string, ItemDeTrabalho>();
  for (const item of itens) {
    const atual = porChave.get(chaveDeIdempotencia(item));
    if (!atual || item.atualizado_em >= atual.atualizado_em)
      porChave.set(chaveDeIdempotencia(item), item);
  }
  return [...porChave.values()];
}

export function calcularFunil(itens: readonly ItemDeTrabalho[]): Funil {
  const unicos = itensUnicos(itens);
  const funil: Funil = {
    encontrados: itens.length,
    unicos: unicos.length,
    pendentes: 0,
    emExecucao: 0,
    investigados: 0,
    falhos: 0,
    cancelados: 0,
  };
  for (const item of unicos) funil[CAMPO_POR_ESTADO[item.estado]] += 1;
  return funil;
}

/** Junta lotes de eventos sem perder nem repetir: a sequência é a identidade. */
export function mesclarEventos(
  anteriores: readonly EventoDeExecucao[],
  novos: readonly EventoDeExecucao[],
): EventoDeExecucao[] {
  const porSequencia = new Map<number, EventoDeExecucao>();
  for (const e of [...anteriores, ...novos]) porSequencia.set(e.sequencia, e);
  return [...porSequencia.values()].sort((a, b) => a.sequencia - b.sequencia);
}

export const SEM_FONTE = "Sem fonte informada";

/** O contrato não define a fonte do evento: lê `carga.fonte` quando for texto. */
export function fonteDoEvento(evento: EventoDeExecucao): string {
  const fonte = evento.carga.fonte;
  return typeof fonte === "string" && fonte.trim() ? fonte : SEM_FONTE;
}

/** Algum evento traz a fonte? Sem isso não há o que agrupar. */
export function informaFonte(eventos: readonly EventoDeExecucao[]): boolean {
  return eventos.some((e) => fonteDoEvento(e) !== SEM_FONTE);
}

export interface GrupoDeEventos {
  fonte: string;
  eventos: EventoDeExecucao[];
}

export function agruparPorFonte(
  eventos: readonly EventoDeExecucao[],
): GrupoDeEventos[] {
  const grupos = new Map<string, EventoDeExecucao[]>();
  for (const e of eventos) {
    const nome = fonteDoEvento(e);
    grupos.set(nome, [...(grupos.get(nome) ?? []), e]);
  }
  return [...grupos.entries()]
    .map(([fonte, lista]) => ({ fonte, eventos: lista }))
    .sort((a, b) => a.fonte.localeCompare(b.fonte, "pt-BR"));
}

export function maiorSequencia(eventos: readonly EventoDeExecucao[]): number {
  return eventos.reduce((m, e) => Math.max(m, e.sequencia), 0);
}
