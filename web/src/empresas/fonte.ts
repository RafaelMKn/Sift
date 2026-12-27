// As duas rotas de leitura da base de empresas. Nenhum erro repete valor do pedido.
import { lerDetalhe, lerPagina } from "./leitores";
import {
  type DetalheDaEmpresa,
  type Filtros,
  NOMES_DOS_FILTROS,
  type PaginaDeEmpresas,
} from "./tipos";

export const EMPRESAS_POR_PAGINA = 25;

/** O que a tela precisa distinguir; os outros códigos do servidor valem `falha`. */
export type CodigoDoErro = "empresa_inexistente" | "cursor_invalido" | "falha";

export class ErroDeEmpresas extends Error {
  constructor(
    message: string,
    readonly codigo: CodigoDoErro = "falha",
  ) {
    super(message);
  }
}

export const MSG_SEM_REDE =
  "Não foi possível falar com o servidor. Confira a conexão e tente de novo.";
export const MSG_FORMATO = "O servidor respondeu em um formato inesperado.";

export function objetoOuVazio(valor: unknown): Record<string, unknown> {
  return typeof valor === "object" && valor !== null
    ? (valor as Record<string, unknown>)
    : {};
}

/** `{"detail": {"codigo", "mensagem"}}`; sem mensagem do servidor, só o número do erro. */
async function erroDaResposta(resposta: Response): Promise<ErroDeEmpresas> {
  const corpo: unknown = await resposta.json().catch(() => null);
  const { codigo, mensagem } = objetoOuVazio(objetoOuVazio(corpo).detail);
  const conhecido =
    codigo === "empresa_inexistente" || codigo === "cursor_invalido"
      ? codigo
      : "falha";
  return new ErroDeEmpresas(
    typeof mensagem === "string" && mensagem
      ? mensagem
      : `O servidor respondeu com erro (${resposta.status}).`,
    conhecido,
  );
}

export const corpoDoEnvio = (envio: unknown): RequestInit => ({
  method: "POST",
  headers: {
    Accept: "application/json",
    "Content-Type": "application/json",
  },
  body: JSON.stringify(envio),
});

export async function pedir<T>(
  caminho: string,
  ler: (corpo: unknown) => T,
  envio?: unknown,
): Promise<T> {
  let resposta: Response;
  try {
    resposta = await fetch(`/api/empresas${caminho}`, {
      cache: "no-store",
      headers: { Accept: "application/json" },
      ...(envio === undefined ? {} : corpoDoEnvio(envio)),
    });
  } catch {
    throw new ErroDeEmpresas(MSG_SEM_REDE);
  }
  if (!resposta.ok) throw await erroDaResposta(resposta);
  try {
    return ler(await resposta.json());
  } catch {
    throw new ErroDeEmpresas(MSG_FORMATO);
  }
}

/** Os filtros preenchidos, como a rota e o endereço da tela os escrevem. */
export function consultaDosFiltros(filtros: Filtros): URLSearchParams {
  const consulta = new URLSearchParams();
  for (const nome of NOMES_DOS_FILTROS) {
    const valor = filtros[nome].trim();
    if (valor) consulta.set(nome, valor);
  }
  return consulta;
}

export function listarEmpresas(
  filtros: Filtros,
  apos: string | null,
): Promise<PaginaDeEmpresas> {
  const consulta = consultaDosFiltros(filtros);
  consulta.set("tamanho", String(EMPRESAS_POR_PAGINA));
  if (apos !== null) consulta.set("apos", apos);
  return pedir(`?${consulta}`, lerPagina);
}

/** A empresa, ou nulo quando ela não existe neste Workspace. */
export async function lerEmpresa(id: string): Promise<DetalheDaEmpresa | null> {
  try {
    return await pedir(`/${encodeURIComponent(id)}`, lerDetalhe);
  } catch (e) {
    if (e instanceof ErroDeEmpresas && e.codigo === "empresa_inexistente")
      return null;
    throw e;
  }
}
