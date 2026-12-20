import type { CodigoDeErro } from "./erros";
import { MENSAGENS } from "./erros";
import type { QueryPlan } from "./tipos";
import type {
  ConfirmacaoDeOrcamento,
  PaginaDaPrevia,
  PedidoDeSelecao,
  Prospeccao,
  ResultadoDaSelecao,
} from "./tiposApi";

export type CodigoErroFonte = CodigoDeErro;

/** Erro da fonte: a mensagem é sempre a fixa do código (`erros.ts`), nunca a entrada. */
export class ErroFonte extends Error {
  readonly codigo: CodigoErroFonte;
  constructor(codigo: CodigoErroFonte) {
    super(MENSAGENS[codigo]);
    this.name = "ErroFonte";
    this.codigo = codigo;
  }
}

export interface PedidoDePagina {
  /** De 1 a 1.000, como `tamanho` da rota da prévia. */
  tamanho: number;
  /** O `proximo` da página anterior (cursor opaco); ausente na primeira. */
  apos?: string | null;
}

/**
 * Interface de dados da tela de prospecção, uma operação por rota de
 * `docs/engenharia/prospeccao.md`. A tela só fala com ela: o app usa a
 * implementação HTTP (`http.ts`) e os testes usam as fixtures.
 */
export interface FonteDeProspeccao {
  /** `POST /api/prospeccoes`: congela o plano e a prévia; sem a confirmação, a fonte nem é lida. */
  criar(
    plano: QueryPlan,
    confirmacao: ConfirmacaoDeOrcamento,
  ): Promise<Prospeccao>;
  /** `GET /api/prospeccoes/{id}`. */
  ler(id: string): Promise<Prospeccao>;
  /** `GET /api/prospeccoes/{id}/previa`: uma página, por cursor opaco. */
  lerPrevia(id: string, pagina: PedidoDePagina): Promise<PaginaDaPrevia>;
  /** `POST /api/prospeccoes/{id}/selecao`: manual e automática são a mesma operação. */
  selecionar(id: string, pedido: PedidoDeSelecao): Promise<ResultadoDaSelecao>;
  /** `POST /api/prospeccoes/{id}/duplicar`: outra prospecção do mesmo plano congelado. */
  duplicar(
    id: string,
    confirmacao: ConfirmacaoDeOrcamento,
  ): Promise<Prospeccao>;
}
