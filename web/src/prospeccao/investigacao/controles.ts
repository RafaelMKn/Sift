import {
  type CodigoErroFonte,
  ErroFonte,
  type FonteDeExecucoes,
} from "../../execucoes/fonte";

const FRASES: Record<CodigoErroFonte, string> = {
  nao_encontrada: "Esta investigação não existe neste Workspace.",
  transicao_invalida:
    "A situação mudou antes do pedido. Confira a situação atual.",
  recusada: "O servidor recusou o pedido.",
  indisponivel:
    "O servidor não respondeu como esperado. Confira a conexão e tente de novo.",
};

async function comFrase<T>(pedido: Promise<T>): Promise<T> {
  try {
    return await pedido;
  } catch (e) {
    const codigo = e instanceof ErroFonte ? e.codigo : "indisponivel";
    throw new ErroFonte(codigo, FRASES[codigo]);
  }
}

/**
 * A leitura e os controles de uma tarefa, com frases da investigação no lugar do texto que o
 * servidor mandou: ele fala de "execução" e pode trazer nomes internos.
 */
export function controlesDaEmpresa(fonte: FonteDeExecucoes): FonteDeExecucoes {
  return {
    listar: () => comFrase(fonte.listar()),
    detalhar: (id) => comFrase(fonte.detalhar(id)),
    pausar: (id) => comFrase(fonte.pausar(id)),
    cancelar: (id) => comFrase(fonte.cancelar(id)),
    retomar: (id) => comFrase(fonte.retomar(id)),
  };
}
