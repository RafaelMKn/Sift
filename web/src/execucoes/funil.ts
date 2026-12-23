import type { EstadoItem, EventoListado, ItemDeTrabalho } from "./tipos";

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

export function chaveDeIdempotencia(item: ItemDeTrabalho): string {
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
export function mesclarEventos<E extends EventoListado>(
  anteriores: readonly E[],
  novos: readonly E[],
): E[] {
  const porSequencia = new Map<number, E>();
  for (const e of [...anteriores, ...novos]) porSequencia.set(e.sequencia, e);
  return [...porSequencia.values()].sort((a, b) => a.sequencia - b.sequencia);
}

export function maiorSequencia(eventos: readonly EventoListado[]): number {
  return eventos.reduce((m, e) => Math.max(m, e.sequencia), 0);
}
