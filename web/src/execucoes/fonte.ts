import type {
  DetalheDaExecucao,
  EstadoItem,
  EventoDeExecucao,
  Execucao,
  ItemDaExecucao,
} from "./tipos";

export type CodigoErroFonte =
  | "nao_encontrada"
  | "transicao_invalida"
  | "indisponivel";

export class ErroFonte extends Error {
  readonly codigo: CodigoErroFonte;
  constructor(codigo: CodigoErroFonte, mensagem: string) {
    super(mensagem);
    this.name = "ErroFonte";
    this.codigo = codigo;
  }
}

export interface PaginaDeItens {
  itens: ItemDaExecucao[];
  /** Cursor opaco da próxima página: só serve para voltar em `depois`. Nulo na última. */
  proximo: number | null;
}

export interface FiltroDeItens {
  estado?: EstadoItem;
  /** O `proximo` da página anterior; sem ele, a leitura começa do início. */
  depois?: number;
}

/**
 * Interface de dados do monitor. As telas só falam com ela. Pausar, cancelar e
 * retomar devolvem a execução já no novo estado. `eventos`, `itens` e `duplicar`
 * são opcionais: a tela diz o que a fonte não oferece em vez de inventar.
 */
export interface FonteDeExecucoes {
  listar(): Promise<Execucao[]>;
  detalhar(id: string): Promise<DetalheDaExecucao>;
  /** Eventos com `sequencia` maior que `depoisDe`, em ordem de sequência. */
  eventos?(id: string, depoisDe?: number): Promise<EventoDeExecucao[]>;
  /** Uma página dos itens, em ordem de criação. */
  itens?(id: string, filtro?: FiltroDeItens): Promise<PaginaDeItens>;
  pausar(id: string): Promise<Execucao>;
  cancelar(id: string): Promise<Execucao>;
  retomar(id: string): Promise<Execucao>;
  /** Devolve a execução nova. */
  duplicar?(id: string): Promise<Execucao>;
}

export function mensagemDoErro(erro: unknown): string {
  return erro instanceof Error && erro.message
    ? erro.message
    : "Erro desconhecido.";
}
