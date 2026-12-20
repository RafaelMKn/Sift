import type { CandidatoResolvido, Contagens, QueryPlan, Recusa } from "./tipos";

export type CodigoErroFonte =
  | "plano_invalido"
  | "plano_desconhecido"
  | "cursor_invalido"
  | "selecao_invalida"
  | "orcamento_nao_confirmado"
  | "indisponivel";

export class ErroFonte extends Error {
  readonly codigo: CodigoErroFonte;
  constructor(codigo: CodigoErroFonte, mensagem: string) {
    super(mensagem);
    this.name = "ErroFonte";
    this.codigo = codigo;
  }
}

/** O plano aceito, já normalizado, e o hash que o identifica (`plano_sha256`). */
export interface PlanoCriado {
  plano_sha256: string;
  plano: QueryPlan;
}

/**
 * Uma página da prévia. `itens`, `proximo` e `total` são os da
 * `PaginaDeCandidatos`; o resto é da `Descoberta` e vale para a prévia inteira,
 * não só para a página. Os ambíguos não são paginados nem promovidos.
 */
export interface PreviaDoPlano {
  plano_sha256: string;
  itens: CandidatoResolvido[];
  proximo: string | null;
  total: number;
  ambiguos: CandidatoResolvido[];
  contagens: Contagens;
  recusas: Recusa[];
  avisos: string[];
  orcamento_esgotado: boolean;
}

export interface Selecao {
  plano_sha256: string;
  /** Identidades dos candidatos escolhidos (`cnpj:<14 dígitos>` ou `<fonte>:<chave>`). */
  identidades: string[];
}

/** O orçamento que o usuário confirmou para este plano. */
export interface ConfirmacaoDeOrcamento {
  plano_sha256: string;
  meta: number;
  orcamento: number;
}

/** Automática: a execução toma os candidatos da meta. Manual: só os escolhidos. */
export type SelecaoDoPedido =
  | { modo: "automatica" }
  | { modo: "manual"; identidades: string[] };

export interface PedidoDeInicio {
  plano_sha256: string;
  confirmacao: ConfirmacaoDeOrcamento;
  selecao: SelecaoDoPedido;
}

export interface ProspeccaoIniciada {
  prospecting_run_id: string;
  plano_sha256: string;
}

export interface PedidoDePagina {
  /** De 1 a 1.000, como `Descoberta.pagina`. */
  tamanho: number;
  /** O `proximo` da página anterior; ausente na primeira. */
  apos?: string | null;
}

/**
 * Interface de dados da tela de prospecção. A tela só fala com ela; a #154
 * liga a implementação real (plano, prévia e seleção). Os tipos de plano e de
 * candidato são os do contrato; o que está acima deles (criar, selecionar,
 * confirmar, iniciar) é proposta desta parte e fica listado no PR.
 */
export interface FonteDeProspeccao {
  criarPlano(plano: QueryPlan): Promise<PlanoCriado>;
  lerPrevia(
    plano_sha256: string,
    pagina: PedidoDePagina,
  ): Promise<PreviaDoPlano>;
  selecionar(plano_sha256: string, identidades: string[]): Promise<Selecao>;
  confirmarOrcamento(
    plano_sha256: string,
    orcamento: number,
  ): Promise<ConfirmacaoDeOrcamento>;
  iniciar(pedido: PedidoDeInicio): Promise<ProspeccaoIniciada>;
}
