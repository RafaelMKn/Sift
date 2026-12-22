// Leitura do que a API de tarefas devolve em `/eventos`, `/itens` e `funil`
// (docs/engenharia/execucao-tarefas.md, "Eventos, itens e duplicar"). Resposta
// fora do contrato vira erro: nada é completado, descartado nem trocado por zero.
import { ErroFonte, type PaginaDeItens } from "./fonte";
import {
  ESTADOS_ITEM,
  type EstadoItem,
  type EventoDeExecucao,
  type FunilPorEstado,
  type ItemDaExecucao,
} from "./tipos";

export type Objeto = Record<string, unknown>;

export function ehObjeto(valor: unknown): valor is Objeto {
  return typeof valor === "object" && valor !== null && !Array.isArray(valor);
}

export function invalida(): never {
  throw new ErroFonte(
    "indisponivel",
    "O servidor respondeu em um formato inesperado.",
  );
}

export function contagem(valor: unknown): number | null {
  return typeof valor === "number" && Number.isSafeInteger(valor) && valor >= 0
    ? valor
    : null;
}

function exigirContagem(valor: unknown): number {
  return contagem(valor) ?? invalida();
}

function exigirTexto(valor: unknown): string {
  return typeof valor === "string" && valor ? valor : invalida();
}

function exigirLista(valor: unknown): unknown[] {
  return Array.isArray(valor) ? valor : invalida();
}

function lerEvento(bruto: unknown, esperada: number): EventoDeExecucao {
  // A sequência não tem buraco: qualquer outra é repetição, desordem ou perda.
  if (!ehObjeto(bruto) || bruto.sequencia !== esperada) return invalida();
  if (!ehObjeto(bruto.carga)) return invalida();
  return {
    sequencia: esperada,
    evento: exigirTexto(bruto.evento),
    ts: exigirTexto(bruto.ts),
    carga: bruto.carga,
  };
}

/** Uma página de eventos pedida com `depois`. O cursor só pode ser a última sequência dela. */
export function lerPaginaDeEventos(
  corpo: unknown,
  depois: number,
): { eventos: EventoDeExecucao[]; proximo: number | null } {
  if (!ehObjeto(corpo)) return invalida();
  const eventos = exigirLista(corpo.eventos).map((e, i) =>
    lerEvento(e, depois + i + 1),
  );
  if (corpo.proximo === null) return { eventos, proximo: null };
  const ultima = depois + eventos.length;
  if (eventos.length === 0 || corpo.proximo !== ultima) return invalida();
  return { eventos, proximo: ultima };
}

function lerEstadoDoItem(valor: unknown): EstadoItem {
  return ESTADOS_ITEM.find((e) => e === valor) ?? invalida();
}

function lerItem(bruto: unknown): ItemDaExecucao {
  if (!ehObjeto(bruto)) return invalida();
  return {
    acao: exigirTexto(bruto.acao),
    recurso: exigirTexto(bruto.recurso),
    escopo: exigirTexto(bruto.escopo),
    estado: lerEstadoDoItem(bruto.estado),
    tentativas: exigirContagem(bruto.tentativas),
    limite_tentativas: exigirContagem(bruto.limite_tentativas),
    criado_em: exigirTexto(bruto.criado_em),
    atualizado_em: exigirTexto(bruto.atualizado_em),
  };
}

/** Uma página de itens. `proximo` é opaco; aqui só se confere que ele avança. */
export function lerPaginaDeItens(
  corpo: unknown,
  depois: number,
  estado?: EstadoItem,
): PaginaDeItens {
  if (!ehObjeto(corpo)) return invalida();
  const itens = exigirLista(corpo.itens).map(lerItem);
  if (estado && itens.some((i) => i.estado !== estado)) return invalida();
  if (corpo.proximo === null) return { itens, proximo: null };
  const proximo = exigirContagem(corpo.proximo);
  if (itens.length === 0 || proximo <= depois) return invalida();
  return { itens, proximo };
}

/** Os cinco estados, ou nulo quando a API não manda o campo (ausência não é zero). */
export function lerFunil(valor: unknown): FunilPorEstado | null {
  if (valor === undefined || valor === null) return null;
  if (!ehObjeto(valor)) return invalida();
  return {
    pendente: exigirContagem(valor.pendente),
    em_execucao: exigirContagem(valor.em_execucao),
    concluido: exigirContagem(valor.concluido),
    falhou: exigirContagem(valor.falhou),
    cancelado: exigirContagem(valor.cancelado),
  };
}
