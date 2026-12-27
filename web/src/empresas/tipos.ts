// Contrato das rotas `/api/empresas` (docs/engenharia/base-de-empresas.md), conferido
// na leitura por `leitores.ts` e contra docs/api/openapi.json em `contrato.test.ts`.

export const ESTADOS = [
  "presente",
  "ausente",
  "restrito",
  "conflitante",
  "desatualizado",
] as const;
export type Estado = (typeof ESTADOS)[number];

export interface Leitura {
  /** Nulo quando a fonte é restrita ou o contato está bloqueado. */
  valor: string | null;
  /** Código ou endereço da fonte; nulo quando o banco não a registra. */
  fonte: string | null;
  /** Quando a fonte foi lida; nulo quando só se sabe a data de gravação. */
  lido_em: string | null;
  gravado_em: string;
  desatualizada: boolean;
}

/** O nome sempre vem: é a única leitura que nunca é restrita. */
export type LeituraComValor = Leitura & { valor: string };

export interface Campo {
  estado: Estado;
  leituras: Leitura[];
}

export interface ResumoDaEmpresa {
  company_id: string;
  nome: LeituraComValor;
  cnpj_raiz: Campo;
  uf: Campo;
  municipio: Campo;
  situacao: Campo;
  origens: string[];
  total_de_unidades: number;
}

export interface OpcoesDeFiltro {
  ufs: string[];
  municipios: string[];
  situacoes: string[];
  origens: string[];
}

export interface PaginaDeEmpresas {
  itens: ResumoDaEmpresa[];
  /** Vai em `apos` para pedir a próxima página; nulo quando não há mais. */
  proximo: string | null;
  total: number;
  total_na_base: number;
  opcoes: OpcoesDeFiltro;
}

export interface Unidade {
  establishment_id: string;
  cnpj: Campo;
  endereco: Campo;
  uf: Campo;
  municipio: Campo;
  situacao: Campo;
}

export interface Apelido {
  nome: string;
  origem: string;
  gravado_em: string;
  /** Nulo quando é da empresa, e não de uma unidade. */
  establishment_id: string | null;
}

export interface Recurso {
  tipo: string;
  valor: string;
  fonte: string;
  lido_em: string | null;
  gravado_em: string;
}

export interface Contato {
  campo: string;
  estado: Estado;
  leitura: Leitura;
  establishment_id: string | null;
  /** Há contato bloqueado aqui; o valor não vem. */
  bloqueado: boolean;
}

export interface DetalheDaEmpresa extends ResumoDaEmpresa {
  razao_social: Campo;
  nome_fantasia: Campo;
  cnae_principal: Campo;
  unidades: Unidade[];
  apelidos: Apelido[];
  recursos: Recurso[];
  contatos: Contato[];
}

/** Os filtros da lista, com os nomes dos parâmetros da rota; vazio é "sem filtro". */
export const NOMES_DOS_FILTROS = [
  "q",
  "uf",
  "municipio",
  "situacao",
  "origem",
] as const;
export type Filtros = Record<(typeof NOMES_DOS_FILTROS)[number], string>;

export const SEM_FILTROS: Filtros = {
  q: "",
  uf: "",
  municipio: "",
  situacao: "",
  origem: "",
};
