// O pedido HTTP que as rotas de prospecção e de investigação dividem. O texto do servidor
// nunca é usado: o erro sai pelo código de `detail.codigo`, com uma frase fixa da tela.

export type Buscar = (entrada: string, init?: RequestInit) => Promise<Response>;

export const objeto = (valor: unknown): valor is Record<string, unknown> =>
  typeof valor === "object" && valor !== null && !Array.isArray(valor);

/** O código de `detail.codigo`, ou nada se o corpo do erro não é o do contrato. */
async function codigoDaResposta(resposta: Response): Promise<unknown> {
  const corpo: unknown = await resposta.json().catch(() => null);
  return objeto(corpo) && objeto(corpo.detail) ? corpo.detail.codigo : null;
}

export interface ErrosDoPedido {
  /** O erro de um código que o servidor mandou; pode não ser um código do contrato. */
  doServidor: (codigo: unknown) => Error;
  /** O erro que só o cliente conhece. */
  doCliente: (codigo: "sem_resposta" | "resposta_inesperada") => Error;
}

/**
 * Monta a função que faz um pedido e devolve o corpo de uma resposta com um dos status de
 * sucesso. Nenhum pedido é repetido sozinho.
 */
export function criarPedir(
  base: string,
  { doServidor, doCliente }: ErrosDoPedido,
  buscar: Buscar = (entrada, init) => fetch(entrada, init),
) {
  return async function pedir(
    metodo: "GET" | "POST",
    caminho: string,
    sucessos: readonly number[],
    corpo?: unknown,
  ): Promise<unknown> {
    let resposta: Response;
    try {
      resposta = await buscar(`${base}${caminho}`, {
        method: metodo,
        ...(corpo !== undefined && {
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(corpo),
        }),
      });
    } catch {
      throw doCliente("sem_resposta");
    }
    if (!sucessos.includes(resposta.status))
      throw resposta.ok
        ? doCliente("resposta_inesperada")
        : doServidor(await codigoDaResposta(resposta));
    return resposta.json().catch(() => {
      throw doCliente("resposta_inesperada");
    });
  };
}
