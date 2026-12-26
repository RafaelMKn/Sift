import type {
  InicioDaInvestigacao,
  OrcamentoDaProspeccao,
  PaginaDeInvestigacoes,
  PedidoDeInicio,
} from "./tipos";

/** Empresas por pedido da lista. */
export const EMPRESAS_POR_PAGINA = 50;

/**
 * O que a tela da investigação usa da API. A leitura e os controles de uma empresa são das
 * tarefas (`execucoes/fonte.ts`), porque o contrato os põe em `/api/tarefas/{id}`.
 */
export interface FonteDaInvestigacao {
  /** `GET /api/prospeccoes/{id}/investigacao`: a sugestão e os limites já confirmados. */
  lerOrcamento(id: string): Promise<OrcamentoDaProspeccao>;
  /** `GET /api/prospeccoes/{id}/investigacoes`: uma página, por cursor opaco. */
  listar(id: string, depois: string | null): Promise<PaginaDeInvestigacoes>;
  /**
   * `POST /api/prospeccoes/{id}/investigacao`: confirma os limites e os sites. Repetir com os
   * limites confirmados grava só os sites novos; é assim que a tela informa um que faltava.
   */
  iniciar(id: string, pedido: PedidoDeInicio): Promise<InicioDaInvestigacao>;
}
