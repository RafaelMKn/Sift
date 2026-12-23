// Leitura das respostas de eventos, itens e funil (docs/engenharia/execucao-tarefas.md,
// "Eventos, itens e duplicar"). O que foge do contrato é recusado, nunca completado.
import { ErroFonte } from "./fonte";
import { contagem, ehObjeto, invalida, type Objeto } from "./resposta";
import {
  ESTADOS_ITEM,
  type EstadoItem,
  type EventoListado,
  type FunilPorEstado,
  type ItemListado,
  type PaginaDeItens,
} from "./tipos";

function texto(valor: unknown): string {
  return typeof valor === "string" ? valor : invalida();
}

function textoPreenchido(valor: unknown): string {
  return texto(valor) || invalida();
}

function numero(valor: unknown): number {
  return contagem(valor) ?? invalida();
}

function lista(corpo: unknown, campo: string): [unknown[], Objeto] {
  if (!ehObjeto(corpo)) return invalida();
  const valor = corpo[campo];
  return Array.isArray(valor) ? [valor, corpo] : invalida();
}

function lerEvento(bruto: unknown, sequencia: number): EventoListado {
  // Sem buraco, sem repetição e em ordem: a sequência é a seguinte à anterior.
  if (!ehObjeto(bruto) || bruto.sequencia !== sequencia) return invalida();
  if (!ehObjeto(bruto.carga)) return invalida();
  return {
    sequencia,
    evento: textoPreenchido(bruto.evento),
    ts: textoPreenchido(bruto.ts),
    carga: bruto.carga,
  };
}

/**
 * Põe em `lidos` os eventos da página pedida com `depois`, um a um: se um deles
 * for inválido, os anteriores ficam. Devolve o `proximo`, que só vale se for a
 * sequência do último evento da página (assim o cursor sempre avança).
 */
export function lerPaginaDeEventos(
  corpo: unknown,
  depois: number,
  lidos: EventoListado[],
): number | null {
  const [brutos, objeto] = lista(corpo, "eventos");
  let sequencia = depois;
  for (const bruto of brutos) {
    sequencia += 1;
    lidos.push(lerEvento(bruto, sequencia));
  }
  const { proximo } = objeto;
  if (proximo === null) return null;
  if (brutos.length === 0 || proximo !== sequencia) return invalida();
  return sequencia;
}

function lerItem(bruto: unknown, estado?: EstadoItem): ItemListado {
  if (!ehObjeto(bruto)) return invalida();
  const recebido = bruto.estado as EstadoItem;
  if (!ESTADOS_ITEM.includes(recebido)) return invalida();
  if (estado && recebido !== estado) return invalida();
  return {
    acao: textoPreenchido(bruto.acao),
    recurso: texto(bruto.recurso),
    escopo: texto(bruto.escopo),
    estado: recebido,
    tentativas: numero(bruto.tentativas),
    limite_tentativas: numero(bruto.limite_tentativas),
    criado_em: textoPreenchido(bruto.criado_em),
    atualizado_em: textoPreenchido(bruto.atualizado_em),
  };
}

export function lerPaginaDeItens(
  corpo: unknown,
  { estado, depois = 0 }: { estado?: EstadoItem; depois?: number },
): PaginaDeItens {
  const [brutos, objeto] = lista(corpo, "itens");
  const itens = brutos.map((bruto) => lerItem(bruto, estado));
  if (objeto.proximo === null) return { itens, proximo: null };
  const proximo = numero(objeto.proximo);
  // Cursor que não avança pediria a mesma página para sempre.
  if (proximo <= depois || itens.length === 0)
    throw new ErroFonte(
      "indisponivel",
      "O servidor repetiu o cursor da página de itens.",
    );
  return { itens, proximo };
}

/** Os cinco estados, todos inteiros de 0 em diante; faltando um, o funil não vale. */
export function lerFunil(valor: unknown): FunilPorEstado | null {
  if (!ehObjeto(valor)) return null;
  const funil = {} as FunilPorEstado;
  for (const estado of ESTADOS_ITEM) {
    const total = contagem(valor[estado]);
    if (total === null) return null;
    funil[estado] = total;
  }
  return funil;
}
