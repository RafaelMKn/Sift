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

/** Texto sem espaços nas pontas; ausente, vazio ou de outro tipo é nulo. */
export const textoLimpo = (valor: unknown): string | null =>
  typeof valor === "string" && valor.trim() ? valor.trim() : null;

/** O valor, se for um dos da lista; senão, nulo. */
export const conhecido = <T extends string>(
  lista: readonly T[],
  valor: unknown,
): T | null =>
  (lista as readonly unknown[]).includes(valor) ? (valor as T) : null;
