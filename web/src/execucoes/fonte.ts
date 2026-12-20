import type { DetalheDaExecucao, EventoDeExecucao, Execucao } from "./tipos";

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

/**
 * Interface de dados do monitor. As telas só falam com ela; a #148 liga a
 * implementação real. Pausar, cancelar e retomar devolvem a execução já no novo
 * estado; duplicar devolve a execução nova.
 */
export interface FonteDeExecucoes {
  listar(): Promise<Execucao[]>;
  detalhar(id: string): Promise<DetalheDaExecucao>;
  /** Eventos com `sequencia` maior que `depoisDe`, em ordem de sequência. */
  eventos(id: string, depoisDe?: number): Promise<EventoDeExecucao[]>;
  pausar(id: string): Promise<Execucao>;
  cancelar(id: string): Promise<Execucao>;
  retomar(id: string): Promise<Execucao>;
  duplicar(id: string): Promise<Execucao>;
}

export function mensagemDoErro(erro: unknown): string {
  return erro instanceof Error && erro.message
    ? erro.message
    : "Erro desconhecido.";
}
