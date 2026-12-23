import type {
  DetalheDaExecucao,
  EstadoItem,
  EventoListado,
  Execucao,
  PaginaDeItens,
} from "./tipos";

export type CodigoErroFonte =
  | "nao_encontrada"
  | "transicao_invalida"
  /** O servidor respondeu 4xx a um `duplicar`: nada foi criado. */
  | "recusada"
  | "indisponivel";

export class ErroFonte extends Error {
  readonly codigo: CodigoErroFonte;
  constructor(codigo: CodigoErroFonte, mensagem: string) {
    super(mensagem);
    this.name = "ErroFonte";
    this.codigo = codigo;
  }
}

/** A leitura de eventos parou no meio: `lidos` é o trecho bom que veio antes da falha. */
export class ErroDeEventosParcial extends ErroFonte {
  readonly lidos: EventoListado[];
  constructor(causa: ErroFonte, lidos: EventoListado[]) {
    super(causa.codigo, causa.message);
    this.lidos = lidos;
  }
}

export interface ConsultaDeItens {
  /** Sem `estado`, vêm todos. */
  estado?: EstadoItem;
  /** Cursor devolvido em `proximo`; 0 ou ausente começa do início. */
  depois?: number;
}

/**
 * Interface de dados do monitor. As telas só falam com ela. Pausar, cancelar e
 * retomar devolvem a execução já no novo estado. `eventos`, `itens` e `duplicar`
 * são opcionais: a tela esconde o que a fonte não oferece em vez de inventar.
 */
export interface FonteDeExecucoes {
  listar(): Promise<Execucao[]>;
  detalhar(id: string): Promise<DetalheDaExecucao>;
  /** Eventos com `sequencia` maior que `depoisDe`, em ordem de sequência. */
  eventos?(id: string, depoisDe?: number): Promise<EventoListado[]>;
  /** Uma página de itens, em ordem de criação. */
  itens?(id: string, consulta?: ConsultaDeItens): Promise<PaginaDeItens>;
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
