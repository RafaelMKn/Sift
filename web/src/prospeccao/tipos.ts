// Espelho do contrato da descoberta (docs/engenharia/discovery.md e
// src/raio_x/discovery/). Nomes, tipos e limites são os do contrato; o teste
// `contrato.test.ts` compara este arquivo com o documento e com o Python.
// Campo que o contrato não tem não entra aqui.

export const TIPOS_NEGOCIO = [
  "ecommerce",
  "b2b_servicos",
  "clinica",
  "saas",
  "outro",
] as const;
export type TipoNegocio = (typeof TIPOS_NEGOCIO)[number];

export const ESCOPOS = ["novas", "conhecidas", "ambas"] as const;
export type Escopo = (typeof ESCOPOS)[number];

export const LIMITES = {
  texto: 200,
  referencia: 200,
  valores: 20,
  exclusoes: 1000,
  combinacoes: 64,
  meta: 10_000,
  orcamento: 1_000_000,
  /** Tamanho de página aceito por `Descoberta.pagina`. */
  pagina: 1000,
} as const;

/** O QueryPlan. `meta` e `orcamento` são obrigatórios; o resto tem padrão. */
export interface QueryPlan {
  texto: string;
  ufs: string[];
  municipios: string[];
  cnaes: string[];
  tipos_negocio: TipoNegocio[];
  icp: string | null;
  oferta: string | null;
  meta: number;
  orcamento: number;
  escopo: Escopo;
  exclusoes: string[];
}

export type CampoDoPlano = keyof QueryPlan;

const CAMPOS: Record<CampoDoPlano, true> = {
  texto: true,
  ufs: true,
  municipios: true,
  cnaes: true,
  tipos_negocio: true,
  icp: true,
  oferta: true,
  meta: true,
  orcamento: true,
  escopo: true,
  exclusoes: true,
};
export const CAMPOS_DO_PLANO = Object.keys(CAMPOS) as CampoDoPlano[];

/** Filtros em lista: OU dentro do filtro, E entre filtros. */
export const FILTROS = ["ufs", "municipios", "cnaes", "tipos_negocio"] as const;

export interface Origem {
  fonte: string;
  chave: string;
}

export interface Candidato {
  fonte: string;
  chave: string;
  nome: string | null;
  cnpj: string | null;
  dominio: string | null;
  uf: string | null;
  municipio_codigo: string | null;
  municipio_nome: string | null;
  cnae_principal: string | null;
  tipo_negocio: string | null;
  latitude: number | null;
  longitude: number | null;
  origens: Origem[];
}

export const SITUACOES = ["nova", "conhecida", "ambigua"] as const;
export type Situacao = (typeof SITUACOES)[number];

export interface Resolucao {
  situacao: Situacao;
  criterio: string;
  company_ids: string[];
  establishment_id: string | null;
}

export interface CandidatoResolvido {
  candidato: Candidato;
  resolucao: Resolucao;
}

export interface Contagens {
  lidos: number;
  unicos: number;
  duplicados: number;
  excluidos: number;
  fora_do_escopo: number;
  recusados: number;
}

export interface Recusa {
  adaptador: string;
  codigo: string;
}

/** Identidade do candidato: o CNPJ, ou `<fonte>:<chave>`. Nome e domínio nunca entram. */
export function identidadeDe(candidato: Candidato): string {
  return candidato.cnpj
    ? `cnpj:${candidato.cnpj}`
    : `${candidato.fonte}:${candidato.chave}`;
}
