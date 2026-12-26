import { ehCodigoDoServidor } from "./erros";
import { ErroFonte, type FonteDeProspeccao } from "./fonte";
import { type Buscar, criarPedir, type ErrosDoPedido, objeto } from "./pedir";
import {
  CAMPOS_DA_PAGINA,
  CAMPOS_DA_PROSPECCAO,
  CAMPOS_DA_SELECAO,
  type PedidoDeCriacao,
  type PedidoDeDuplicacao,
} from "./tiposApi";

const BASE = "/api/prospeccoes";

/** A resposta de sucesso é um objeto com os campos do esquema; senão é `resposta_inesperada`. */
function conferir<T>(corpo: unknown, campos: readonly string[]): T {
  if (!objeto(corpo) || !campos.every((c) => Object.hasOwn(corpo, c)))
    throw new ErroFonte("resposta_inesperada");
  return corpo as T;
}

const ERROS: ErrosDoPedido = {
  doServidor: (codigo) =>
    new ErroFonte(ehCodigoDoServidor(codigo) ? codigo : "resposta_inesperada"),
  doCliente: (codigo) => new ErroFonte(codigo),
};

/**
 * A fonte de verdade da tela: as rotas de `docs/engenharia/prospeccao.md`. O
 * `fetch` pode ser trocado nos testes, que registram cada chamada.
 */
export function criarFonteHttp(buscar?: Buscar): FonteDeProspeccao {
  const pedir = criarPedir(BASE, ERROS, buscar);
  const rota = (id: string) => `/${encodeURIComponent(id)}`;

  return {
    async criar(plano, confirmacao) {
      const pedido: PedidoDeCriacao = {
        plano,
        confirmacao_orcamento: confirmacao,
      };
      return conferir(
        await pedir("POST", "", [201], pedido),
        CAMPOS_DA_PROSPECCAO,
      );
    },
    async ler(id) {
      return conferir(
        await pedir("GET", rota(id), [200]),
        CAMPOS_DA_PROSPECCAO,
      );
    },
    async lerPrevia(id, { tamanho, apos }) {
      const consulta = new URLSearchParams({ tamanho: String(tamanho) });
      if (apos !== null && apos !== undefined) consulta.set("apos", apos);
      return conferir(
        await pedir("GET", `${rota(id)}/previa?${consulta}`, [200]),
        CAMPOS_DA_PAGINA,
      );
    },
    async selecionar(id, pedido) {
      return conferir(
        await pedir("POST", `${rota(id)}/selecao`, [200, 201], pedido),
        CAMPOS_DA_SELECAO,
      );
    },
    async duplicar(id, confirmacao) {
      const pedido: PedidoDeDuplicacao = { confirmacao_orcamento: confirmacao };
      return conferir(
        await pedir("POST", `${rota(id)}/duplicar`, [201], pedido),
        CAMPOS_DA_PROSPECCAO,
      );
    },
  };
}
