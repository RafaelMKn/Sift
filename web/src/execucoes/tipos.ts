// Espelho do contrato de execução: docs/engenharia/execucao.md (#145, parte 1
// da #34). Só entra aqui o que o contrato define; o que a #40 pede e o contrato
// não tem (acionáveis, inelegíveis, bloqueados, novos/reutilizados/atualizados,
// meta e orçamento da execução, fonte do evento) fica fora e vai para a #148.
// O teste `contrato.test.ts` compara estas listas com o documento.

export const ESTADOS_EXECUCAO = [
  "na_fila",
  "rodando",
  "pausando",
  "pausada",
  "cancelando",
  "cancelada",
  "concluida",
  "falhou",
] as const;
export type EstadoExecucao = (typeof ESTADOS_EXECUCAO)[number];

export const ESTADOS_ITEM = [
  "pendente",
  "em_execucao",
  "concluido",
  "falhou",
  "cancelado",
] as const;
export type EstadoItem = (typeof ESTADOS_ITEM)[number];

/** Estados sem saída: a execução acabou e `terminada_em` vale. */
export const ESTADOS_TERMINAIS: readonly EstadoExecucao[] = [
  "cancelada",
  "concluida",
  "falhou",
];

/** Os 14 pares permitidos da tabela "Máquina de estados da InvestigationRun". */
export const TRANSICOES: Readonly<
  Record<EstadoExecucao, readonly EstadoExecucao[]>
> = {
  na_fila: ["rodando", "pausada", "cancelada"],
  rodando: ["pausando", "cancelando", "concluida", "falhou"],
  pausando: ["pausada", "cancelando", "concluida", "falhou"],
  pausada: ["na_fila", "cancelada"],
  cancelando: ["cancelada"],
  cancelada: [],
  concluida: [],
  falhou: [],
};

export type TipoOrigem = "avulsa" | "prospeccao" | "migrada";
export type TipoExecucao = "prospecting_run" | "investigation_run";

/** InvestigationRun, sem o `workspace_id` (a fonte já é de um Workspace). */
export interface Execucao {
  investigation_run_id: string;
  estado: EstadoExecucao;
  tipo_origem: TipoOrigem;
  prospecting_run_id: string | null;
  criada_em: string;
  iniciada_em: string | null;
  terminada_em: string | null;
  /** 1 a 500 caracteres; só existe em estado terminal. */
  motivo: string | null;
}

/** WorkItem. `dono`, `lease_expira_em` e `checkpoint` são da fila (#146) e a tela não os usa. */
export interface ItemDeTrabalho {
  work_item_id: string;
  investigation_run_id: string;
  acao: string;
  recurso: string;
  escopo: string;
  estado: EstadoItem;
  tentativas: number;
  limite_tentativas: number;
  /** Objeto JSON de até 1 MiB, ou nulo. */
  resultado_parcial: Record<string, unknown> | null;
  criado_em: string;
  atualizado_em: string;
}

/** RunEvent. A sequência começa em 1 em cada execução e não tem buraco. */
export interface EventoDeExecucao {
  event_id: string;
  tipo_execucao: TipoExecucao;
  execucao_id: string;
  sequencia: number;
  ts: string;
  evento: string;
  carga: Record<string, unknown>;
}

/**
 * Nomes do QueryPlan (docs/engenharia/discovery.md): `meta`, `orcamento` e
 * `lidos`. O contrato de execução não liga a execução ao plano; a #148 define
 * de onde vem. Nulo quando a fonte não informa.
 */
export interface Orcamento {
  meta: number;
  orcamento: number;
  lidos: number;
}

export interface DetalheDaExecucao {
  execucao: Execucao;
  itens: ItemDeTrabalho[];
  orcamento: Orcamento | null;
}

export type AcaoDeControle = "pausar" | "cancelar" | "retomar" | "duplicar";

export type AcaoDeTransicao = Exclude<AcaoDeControle, "duplicar">;

/**
 * Cada pedido de controle e a transição que ele provoca (de, para). `pausando` e
 * `cancelando` são cooperativos: quem executa fecha em `pausada` ou `cancelada`
 * entre os itens, então o pedido não parte deles para o estado final.
 */
export const PEDIDOS: Readonly<
  Record<
    AcaoDeTransicao,
    ReadonlyArray<readonly [EstadoExecucao, EstadoExecucao]>
  >
> = {
  pausar: [
    ["na_fila", "pausada"],
    ["rodando", "pausando"],
  ],
  cancelar: [
    ["na_fila", "cancelada"],
    ["rodando", "cancelando"],
    ["pausando", "cancelando"],
    ["pausada", "cancelada"],
  ],
  retomar: [["pausada", "na_fila"]],
};

/** Estado novo que o pedido provoca a partir deste estado, ou nulo se ele não vale. */
export function destinoDoPedido(
  acao: AcaoDeTransicao,
  estado: EstadoExecucao,
): EstadoExecucao | null {
  return PEDIDOS[acao].find(([de]) => de === estado)?.[1] ?? null;
}

export function podeExecutar(
  acao: AcaoDeControle,
  estado: EstadoExecucao,
): boolean {
  return acao === "duplicar" || destinoDoPedido(acao, estado) !== null;
}

export function ehTerminal(estado: EstadoExecucao): boolean {
  return ESTADOS_TERMINAIS.includes(estado);
}
