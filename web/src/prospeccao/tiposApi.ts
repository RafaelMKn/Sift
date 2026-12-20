// Espelho das respostas e dos pedidos das rotas de prospecção. Os nomes, o que é
// obrigatório e os códigos de resposta vêm de `docs/api/openapi.json`;
// `http.test.ts` compara cada tabela `CAMPOS_*` com o esquema. Os esquemas do
// OpenAPI deixam `plano`, `candidato`, `resolucao` e `contagens` como objeto livre:
// o formato deles é o do contrato da descoberta (`tipos.ts`).
import type {
  Candidato,
  Contagens,
  QueryPlan,
  Recusa,
  Resolucao,
} from "./tipos";

export const ESTADOS = ["previa_pronta", "selecionada"] as const;
export type EstadoDaProspeccao = (typeof ESTADOS)[number];

export const MODOS = ["automatica", "manual"] as const;
export type ModoDeSelecao = (typeof MODOS)[number];

/** As seleções manuais levam de 1 a 10.000 identidades (docs/engenharia/prospeccao.md). */
export const LIMITE_DA_SELECAO = 10_000;

/** `{meta, orcamento}` iguais aos do plano; sem isso a fonte não é lida. */
export interface ConfirmacaoDeOrcamento {
  meta: number;
  orcamento: number;
}

export interface Versao {
  adaptador: string;
  versao: string;
}

/** O plano como o servidor o guarda: normalizado e com `versao_plano`. */
export interface PlanoCongelado extends QueryPlan {
  versao_plano: number;
}

/** `ProspeccaoResposta`. */
export interface Prospeccao {
  prospecting_run_id: string;
  estado: EstadoDaProspeccao;
  plano_sha256: string;
  plano: PlanoCongelado;
  duplicada_de: string | null;
  versoes: Versao[];
  contagens: Contagens;
  recusas: Recusa[];
  avisos: string[];
  orcamento_esgotado: boolean;
  total: number;
  total_ambiguos: number;
  modo_selecao: ModoDeSelecao | null;
  total_selecionados: number | null;
  criada_em: string;
  selecionada_em: string | null;
}

/** `ItemDaPreviaResposta`. */
export interface ItemDaPrevia {
  identidade: string;
  candidato: Candidato;
  resolucao: Resolucao;
  selecionado: boolean;
  investigation_run_id: string | null;
}

/** `PaginaDaPreviaResposta`. `contagens`, `recusas` e `avisos` valem para a prévia inteira. */
export interface PaginaDaPrevia {
  prospecting_run_id: string;
  plano_sha256: string;
  estado: EstadoDaProspeccao;
  itens: ItemDaPrevia[];
  proximo: string | null;
  total: number;
  ambiguos: ItemDaPrevia[];
  total_ambiguos: number;
  contagens: Contagens;
  recusas: Recusa[];
  avisos: string[];
  orcamento_esgotado: boolean;
  versoes: Versao[];
}

/** `ExecucaoCriada`: a InvestigationRun na fila de cada escolhido. */
export interface ExecucaoCriada {
  identidade: string;
  investigation_run_id: string;
}

/** `SelecaoResposta`. `criada: false` é a repetição idempotente (HTTP 200). */
export interface ResultadoDaSelecao {
  prospecting_run_id: string;
  plano_sha256: string;
  modo: ModoDeSelecao;
  identidades: string[];
  execucoes: ExecucaoCriada[];
  criada: boolean;
}

/** `PedidoDeCriacao`. */
export interface PedidoDeCriacao {
  plano: QueryPlan;
  confirmacao_orcamento: ConfirmacaoDeOrcamento;
}

/** `PedidoDeSelecao`: a automática não leva `identidades`. */
export type PedidoDeSelecao =
  | { modo: "automatica" }
  | { modo: "manual"; identidades: string[] };

/** `PedidoDeDuplicacao`. */
export interface PedidoDeDuplicacao {
  confirmacao_orcamento: ConfirmacaoDeOrcamento;
}

type Campos<T> = Record<keyof T, true>;

/** Os campos de cada resposta, na ordem do tipo; o compilador acusa campo que falta ou sobra. */
export const CAMPOS_DA_PROSPECCAO = campos<Prospeccao>({
  prospecting_run_id: true,
  estado: true,
  plano_sha256: true,
  plano: true,
  duplicada_de: true,
  versoes: true,
  contagens: true,
  recusas: true,
  avisos: true,
  orcamento_esgotado: true,
  total: true,
  total_ambiguos: true,
  modo_selecao: true,
  total_selecionados: true,
  criada_em: true,
  selecionada_em: true,
});
export const CAMPOS_DO_ITEM = campos<ItemDaPrevia>({
  identidade: true,
  candidato: true,
  resolucao: true,
  selecionado: true,
  investigation_run_id: true,
});
export const CAMPOS_DA_PAGINA = campos<PaginaDaPrevia>({
  prospecting_run_id: true,
  plano_sha256: true,
  estado: true,
  itens: true,
  proximo: true,
  total: true,
  ambiguos: true,
  total_ambiguos: true,
  contagens: true,
  recusas: true,
  avisos: true,
  orcamento_esgotado: true,
  versoes: true,
});
export const CAMPOS_DA_EXECUCAO = campos<ExecucaoCriada>({
  identidade: true,
  investigation_run_id: true,
});
export const CAMPOS_DA_SELECAO = campos<ResultadoDaSelecao>({
  prospecting_run_id: true,
  plano_sha256: true,
  modo: true,
  identidades: true,
  execucoes: true,
  criada: true,
});
export const CAMPOS_DO_PEDIDO_DE_CRIACAO = campos<PedidoDeCriacao>({
  plano: true,
  confirmacao_orcamento: true,
});
export const CAMPOS_DO_PEDIDO_DE_DUPLICACAO = campos<PedidoDeDuplicacao>({
  confirmacao_orcamento: true,
});
/** Os campos que um pedido de seleção pode levar (o modo automático só usa `modo`). */
export const CAMPOS_DO_PEDIDO_DE_SELECAO = campos<{
  modo: true;
  identidades: true;
}>({ modo: true, identidades: true });

function campos<T>(tabela: Campos<T>): string[] {
  return Object.keys(tabela);
}
