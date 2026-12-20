import { ehCodigoDoServidor } from "./erros";
import { ErroFonte, type FonteDeProspeccao } from "./fonte";
import {
  CAMPOS_DA_PAGINA,
  CAMPOS_DA_PROSPECCAO,
  CAMPOS_DA_SELECAO,
  type PedidoDeCriacao,
  type PedidoDeDuplicacao,
} from "./tiposApi";

type Buscar = (entrada: string, init?: RequestInit) => Promise<Response>;

const BASE = "/api/prospeccoes";

const objeto = (valor: unknown): valor is Record<string, unknown> =>
  typeof valor === "object" && valor !== null && !Array.isArray(valor);

/** A resposta de sucesso é um objeto com os campos do esquema; senão é `resposta_inesperada`. */
function conferir<T>(corpo: unknown, campos: readonly string[]): T {
  if (!objeto(corpo) || !campos.every((c) => Object.hasOwn(corpo, c)))
    throw new ErroFonte("resposta_inesperada");
  return corpo as T;
}

/** O código do erro vem de `detail.codigo`; o texto do servidor nunca é usado. */
async function erroDaResposta(resposta: Response): Promise<ErroFonte> {
  const corpo: unknown = await resposta.json().catch(() => null);
  const codigo =
    objeto(corpo) && objeto(corpo.detail) ? corpo.detail.codigo : undefined;
  return new ErroFonte(
    ehCodigoDoServidor(codigo) ? codigo : "resposta_inesperada",
  );
}

/**
 * A fonte de verdade da tela: as rotas de `docs/engenharia/prospeccao.md`. O
 * `fetch` pode ser trocado nos testes, que registram cada chamada.
 */
export function criarFonteHttp(
  buscar: Buscar = (entrada, init) => fetch(entrada, init),
): FonteDeProspeccao {
  async function pedir(
    metodo: "GET" | "POST",
    caminho: string,
    sucessos: readonly number[],
    corpo?: unknown,
  ): Promise<unknown> {
    let resposta: Response;
    try {
      resposta = await buscar(`${BASE}${caminho}`, {
        method: metodo,
        ...(corpo !== undefined && {
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(corpo),
        }),
      });
    } catch {
      throw new ErroFonte("sem_resposta");
    }
    if (!sucessos.includes(resposta.status)) {
      if (resposta.ok) throw new ErroFonte("resposta_inesperada");
      throw await erroDaResposta(resposta);
    }
    return resposta.json().catch(() => {
      throw new ErroFonte("resposta_inesperada");
    });
  }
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
