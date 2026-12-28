/** O contrato das rotas `/api/exportacoes`, como está em `docs/api/openapi.json`. */
import type { EmpresaDoLead, TipoDeAlvo } from "../listas/tipos";

export const FINALIDADES = {
  prospeccao_comercial: "Prospecção comercial",
  revisao_interna: "Revisão interna",
} as const;
export type Finalidade = keyof typeof FINALIDADES;

export const MOTIVOS_DE_EXCLUSAO: Record<string, string> = {
  bloqueado: "Empresa, unidade ou contato bloqueado",
  nao_conferido: "Não foi possível conferir o bloqueio",
  sem_qualificacao: "Sem qualificação para a oferta desta lista",
  qualificacao_desatualizada: "A qualificação venceu ou está desatualizada",
  nao_acionavel: "Não passou em um dos critérios de abordagem",
};

/** Por que a marcação não foi feita, pelos códigos que vêm em `entrega.falha`. */
export const FALHAS_DA_MARCACAO: Record<string, string> = {
  lead_bloqueado:
    "um dos Leads do arquivo está bloqueado ou não pôde ser conferido",
  banco_ocupado: "o Sift estava ocupado",
  vinculo_ausente: "um dos Leads do arquivo já não está na lista",
  lista_inexistente: "o Sift não encontrou a lista",
  listas_falharam: "o Sift não conseguiu gravar a entrega",
};

export const MOTIVOS_DE_OMISSAO: Record<string, string> = {
  sem_origem_confirmada: "sem origem confirmada",
  fonte_restrita: "a fonte é restrita",
  desatualizado: "informação desatualizada",
  contato_no_texto: "o texto traz um contato não liberado",
  dado_vedado_no_texto:
    "o texto traz endereço, descrição ou perfil que não pode sair",
  sem_posicao: "sem posição no ranking",
  ranking_de_outra_qualificacao: "o ranking é de uma qualificação anterior",
};

export const COLUNAS: Record<string, string> = {
  alvo_tipo: "Tipo",
  alvo_id: "Identificador",
  oferta_id: "Oferta",
  nome: "Nome",
  cnpj: "CNPJ",
  segmento: "Segmento",
  telefones: "Telefones",
  emails: "E-mails",
  fit: "Fit",
  posicao: "Posição",
  versao_do_ranking: "Versão do ranking",
  hipotese: "Hipótese",
  pergunta: "Pergunta",
  data: "Data",
  evidencia: "Evidência",
  fonte: "Fonte",
  atribuicao: "Crédito das fontes",
  // Em `campos_omitidos`, o servidor nomeia o contato no singular.
  telefone: "Telefone",
  email: "E-mail",
};

/** Código que a tela ainda não conhece aparece como veio, sem inventar texto. */
export const rotulo = (rotulos: Record<string, string>, codigo: string) =>
  Object.hasOwn(rotulos, codigo) ? (rotulos[codigo] as string) : codigo;

export interface Lead {
  alvo_tipo: TipoDeAlvo;
  alvo_id: string;
  oferta_id: string;
}

export const chaveDo = (l: Lead) => `${l.alvo_tipo} ${l.alvo_id}`;

export interface CampoOmitido {
  campo: string;
  motivo: string;
}

export interface ItemGravado extends Lead {
  empresa: EmpresaDoLead;
  incluido: boolean;
  motivo: string | null;
  campos_omitidos: CampoOmitido[];
}

export interface Item extends ItemGravado {
  celulas: Record<string, string> | null;
  assinatura: string | null;
}

export interface Previa {
  list_id: string;
  colunas: string[];
  incluidos: number;
  excluidos: number;
  campos_omitidos: number;
  itens: Item[];
}

export interface Resumo {
  export_id: string;
  criado_em: string;
  criado_por: string;
  finalidade: Finalidade;
  versao_das_colunas: number;
  incluidos: number;
  excluidos: number;
  campos_omitidos: number;
}

export interface Detalhe extends Resumo {
  itens: ItemGravado[];
}

export interface Arquivo {
  nome: string;
  conteudo: string;
}

export interface Resultado {
  exportacao: Resumo;
  arquivo: Arquivo | null;
  diferenca: { sairam: (Lead & { motivo: string })[]; mudaram: Lead[] };
  entrega: { pedida: boolean; marcados: number; falha: string | null };
}

export interface PaginaDeExportacoes {
  itens: Resumo[];
  proxima: string | null;
}
