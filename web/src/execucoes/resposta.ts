// O que toda leitura de resposta da API usa.
import { ErroFonte } from "./fonte";

const MSG_RESPOSTA_INVALIDA = "O servidor respondeu em um formato inesperado.";

export type Objeto = Record<string, unknown>;

export function ehObjeto(valor: unknown): valor is Objeto {
  return typeof valor === "object" && valor !== null && !Array.isArray(valor);
}

export function invalida(): never {
  throw new ErroFonte("indisponivel", MSG_RESPOSTA_INVALIDA);
}

/** Inteiro de 0 em diante; qualquer outra coisa é nulo (nunca vira zero). */
export function contagem(valor: unknown): number | null {
  return typeof valor === "number" && Number.isSafeInteger(valor) && valor >= 0
    ? valor
    : null;
}
