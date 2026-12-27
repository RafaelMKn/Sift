// O que a tela da investigação pede e lê (contrato da #325). Os nomes são os do contrato:
// `confirmacao_orcamento`, `sites`, `identidade` e `dominios`.
import type { Investigacao } from "../../execucoes/investigacao";
import type { EstadoMonitorado } from "../../execucoes/tipos";

/** De um a três domínios por empresa. */
export const LIMITE_DE_SITES = 3;

/** Os limites que a pessoa confirma, somados para a prospecção inteira. */
export interface LimitesDaInvestigacao {
  acoes: number;
  bytes: number;
  tokens: number;
}

export interface SiteInformado {
  /** A `identidade` da empresa na prévia. */
  identidade: string;
  dominios: string[];
}

/** O corpo de `POST /api/prospeccoes/{id}/investigacao`. */
export interface PedidoDeInicio {
  confirmacao_orcamento: LimitesDaInvestigacao;
  sites: SiteInformado[];
}

/** O que a pessoa precisa ver antes de confirmar, e o que já confirmou. */
export interface OrcamentoDaProspeccao {
  /** Quantas empresas a sugestão conta; nulo quando a resposta não informa. */
  candidatos: number | null;
  /** Já multiplicada pelas empresas escolhidas; nula quando não veio inteira. */
  sugestao: LimitesDaInvestigacao | null;
  /** Falso quando o provedor de IA não aceita teto de saída, e então `tokens` vem zero. */
  ia_com_limite: boolean | null;
  /** Nulo antes da confirmação; "incompleto" se ela existe, mas falta um dos limites. */
  confirmado: LimitesDaInvestigacao | "incompleto" | null;
  /** O servidor lê os sites: confirmar inicia a leitura deles. */
  leitura_ativa: boolean;
}

export interface InicioDaInvestigacao {
  /** Fala só do limite: falso quando o pedido repetiu uma confirmação igual. */
  criada: boolean;
  /** Zero quando os sites do pedido já estavam gravados; nulo quando não informado. */
  sites_gravados: number | null;
}

/** Uma empresa da lista: a execução dela e o bloco `investigacao`. */
export interface InvestigacaoListada {
  investigation_run_id: string;
  estado: EstadoMonitorado;
  /** Quando terminou, como o servidor informa; conta a espera pela análise. */
  terminada_em: string | null;
  investigacao: Investigacao;
}

export interface PaginaDeInvestigacoes {
  itens: InvestigacaoListada[];
  /** O `depois` da página seguinte; nulo na última. */
  proximo: string | null;
  /** Nulo quando a resposta não informa. */
  total: number | null;
  /** Itens que vieram sem id: não há como mostrá-los, e a tela diz quantos são. */
  ilegiveis: number;
}
