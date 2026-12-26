// Contrato com src/raio_x/web/estrategia.py. Nenhum erro do servidor repete valor do pedido.
import { MSG_FORMATO, MSG_SEM_REDE } from "../empresas/fonte";

export interface VersaoDaPolitica {
  versao: number;
  limiar_de_fit: number;
}
export interface Ativacao extends VersaoDaPolitica {
  autor: string;
  em: string;
}
export interface Criterios {
  obrigatorios: string[];
  impeditivos: string[];
  opcionais: string[];
}
export interface VersaoDoIcp extends Criterios {
  versao: number;
}
export interface Pesos {
  fit: number;
  icp_opcional: number;
  forca_da_oportunidade: number;
  cobertura: number;
}
export interface Estrategia {
  politica: {
    ativa: VersaoDaPolitica | null;
    rascunhos: VersaoDaPolitica[];
    ativacoes: Ativacao[];
  };
  icp: {
    ativa: VersaoDoIcp | null;
    rascunhos: VersaoDoIcp[];
    ativacoes: { versao: number; autor: string; em: string }[];
  };
  limiares: number[];
  pesos_iniciais: Pesos;
}

export class ErroDaEstrategia extends Error {
  constructor(
    message: string,
    readonly codigo = "falha",
    /** Lista do cliente ideal que a recusa aponta. */
    readonly campo?: string,
  ) {
    super(message);
  }
}

async function pedir<T>(caminho: string, corpo?: unknown): Promise<T> {
  let resposta: Response;
  try {
    resposta = await fetch(`/api/estrategia${caminho}`, {
      cache: "no-store",
      ...(corpo === undefined
        ? {}
        : {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(corpo),
          }),
    });
  } catch {
    throw new ErroDaEstrategia(MSG_SEM_REDE);
  }
  const lido: unknown = await resposta.json().catch(() => null);
  if (!resposta.ok) {
    // `{"detail": {"codigo", "mensagem"}}`; sem isso, só o número do erro.
    const detalhe = (lido as { detail?: Record<string, unknown> } | null)
      ?.detail;
    const { codigo, mensagem, campo } = detalhe ?? {};
    throw new ErroDaEstrategia(
      typeof mensagem === "string" && mensagem
        ? mensagem
        : `O servidor respondeu com erro (${resposta.status}).`,
      typeof codigo === "string" ? codigo : "falha",
      typeof campo === "string" ? campo : undefined,
    );
  }
  if (lido === null) throw new ErroDaEstrategia(MSG_FORMATO);
  return lido as T;
}

export const lerEstrategia = () => pedir<Estrategia>("");
export const salvarRascunho = (limiar: number) =>
  pedir<VersaoDaPolitica & { criada: boolean }>("/politica/rascunho", {
    limiar_de_fit: limiar,
  });
export const ativarVersao = (
  versao: number,
  versaoAtiva: number | null,
  autor: string,
) =>
  pedir<Estrategia>("/politica/ativacao", {
    versao,
    versao_ativa: versaoAtiva,
    autor,
  });
export const conferirPesos = (pesos: Pesos) =>
  pedir<Pesos>("/pesos/conferencia", pesos);
export const salvarRascunhoDoIcp = (criterios: Criterios) =>
  pedir<VersaoDoIcp & { criada: boolean }>("/icp/rascunho", criterios);
export const ativarIcp = (
  versao: number,
  versaoAtiva: number | null,
  autor: string,
) =>
  pedir<Estrategia>("/icp/ativacao", {
    versao,
    versao_ativa: versaoAtiva,
    autor,
  });
