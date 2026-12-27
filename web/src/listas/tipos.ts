import type { Campo, LeituraComValor } from "../empresas/tipos";

/** O Beta só tem este escopo; a API o exige em cada Lead. */
export const ESCOPO = "padrao";
/** Teto de Leads por pedido em incluir, retirar e entregar. */
export const MAXIMO_DE_LEADS = 500;

export type TipoDeAlvo = "company" | "establishment";
export type TipoDeBloqueio = TipoDeAlvo | "dominio" | "telefone" | "email";

export const MOTIVOS_DE_ENTRADA = {
  selecao: "Selecionada na base",
  resultado_congelado: "Resultado congelado",
  inclusao_manual: "Inclusão manual",
} as const;

export const MOTIVOS_DE_SAIDA = {
  retirada_manual: "Retirada manual",
  correcao: "Correção",
} as const;

export const MOTIVOS_DO_BLOQUEIO = {
  pedido_do_contato: "Pedido do contato",
  reclamacao: "Reclamação",
  exigencia_legal: "Exigência legal",
  contato_errado: "Contato errado",
  decisao_do_operador: "Decisão do operador",
} as const;

/** Por que o servidor marca o Lead como bloqueado, em linguagem comum. */
export const MOTIVOS_DO_LEAD_BLOQUEADO = {
  bloqueio_ativo: "há um bloqueio de contato ativo",
  contato_nao_conferido:
    "o contato gravado não pôde ser conferido com os bloqueios",
} as const;

export const TIPOS_DE_BLOQUEIO: Record<TipoDeBloqueio, string> = {
  company: "Empresa",
  establishment: "Unidade",
  dominio: "Domínio",
  telefone: "Telefone",
  email: "E-mail",
};

export type MotivoDeEntrada = keyof typeof MOTIVOS_DE_ENTRADA;
export type MotivoDeSaida = keyof typeof MOTIVOS_DE_SAIDA;
export type MotivoDoHistorico = MotivoDeEntrada | MotivoDeSaida;
export type MotivoDoBloqueio = keyof typeof MOTIVOS_DO_BLOQUEIO;
export type MotivoDoLeadBloqueado = keyof typeof MOTIVOS_DO_LEAD_BLOQUEADO;

export interface EmpresaDoLead {
  company_id: string;
  nome: LeituraComValor;
  municipio: Campo;
  uf: Campo;
}

export interface Alvo {
  alvo_tipo: TipoDeAlvo;
  alvo_id: string;
  escopo: string;
}

export interface Lead extends Alvo {
  membership_id: string;
  /** Nulo enquanto o servidor não manda o nome (#461). */
  empresa: EmpresaDoLead | null;
}

export interface LeadComEntrega extends Lead {
  ja_entregue: boolean;
  /** Posição no ranking vigente da oferta; só os acionáveis a preenchem. */
  posicao?: number | null;
}

export interface LeadDaPesquisa extends LeadComEntrega {
  bloqueado: boolean;
  /** Nulo só quando `bloqueado` é falso. */
  motivo_do_bloqueio: MotivoDoLeadBloqueado | null;
}

/** Cada Lead que o servidor aponta ao recusar uma entrega. */
export interface LeadRecusado extends Alvo {
  motivo_do_bloqueio: MotivoDoLeadBloqueado;
}

export interface Evento extends Lead {
  presente: boolean;
  motivo: MotivoDoHistorico;
  em: string;
}

export interface Lista {
  list_id: string;
  oferta_id: string;
  nome: string;
  criada_em: string;
}

export interface Pagina<T> {
  itens: T[];
  proxima: string | null;
}

export interface Acionaveis {
  acionaveis: LeadComEntrega[];
  nao_conferidos: Lead[];
  proxima: string | null;
  /** Quantos acionáveis há ao todo, sem os não conferidos. */
  total?: number | null;
}

/** Os três filtros dos acionáveis; vazio quer dizer "sem filtro". */
export interface Filtros {
  uf: string;
  ja_entregue: "" | "true" | "false";
  q: string;
}

export const SEM_FILTRO: Filtros = { uf: "", ja_entregue: "", q: "" };

export interface ListaDeProspeccao extends Lista {
  /** Falso quando o mesmo pedido já tinha criado a lista. */
  criada: boolean;
  leads: number;
  /** Alvos da prospecção que ficaram de fora por não ter qualificação. */
  sem_qualificacao: number;
}

export interface Bloqueio {
  bloqueio_id: string;
  tipo: TipoDeBloqueio;
  valor: string;
  motivo: MotivoDoBloqueio;
  criado_em: string;
  criado_por: string;
  desfeito_em: string | null;
  desfeito_por: string | null;
  ativo: boolean;
  empresa: EmpresaDoLead | null;
}
