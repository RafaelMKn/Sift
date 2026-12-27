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
export interface VersaoDosPesos extends Pesos {
  versao: number;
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
  pesos: {
    ativa: VersaoDosPesos | null;
    rascunhos: VersaoDosPesos[];
    ativacoes: (VersaoDosPesos & { autor: string; em: string })[];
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

export type TipoDaPrevia = "politica" | "icp" | "pesos";
/** As três versões em uso quando a prévia foi gerada. */
export type VersoesVistas = Record<TipoDaPrevia, number | null>;
interface ParNaPrevia {
  alvo_tipo: string;
  alvo_id: string;
  oferta_id: string;
  /** Sem nome, ou com a oferta fora do portfólio, a tela mostra o identificador. */
  nome_da_empresa?: string | null;
  nome_da_oferta?: string | null;
}
export interface PosicaoNaPrevia extends ParNaPrevia {
  posicao_atual: number | null;
  nota_atual: string | null;
  posicao_nova: number | null;
  nota_nova: string | null;
  /** Bloqueado depois que a fila gravada foi ordenada. */
  bloqueado?: boolean;
}
export interface Previa {
  versao: number;
  versoes: VersoesVistas;
  total_de_pares: number;
  estados: (ParNaPrevia & { estado_atual: string; estado_novo: string })[];
  posicoes: PosicaoNaPrevia[];
  rankings: {
    oferta_id: string;
    nome_da_oferta?: string | null;
    situacao: "comparado" | "desatualizado" | "pesos_sem_aplicacao";
  }[];
}
export const lerPrevia = (tipo: TipoDaPrevia, versao: number) =>
  pedir<Previa>(`/${tipo}/previa?versao=${versao}`);

export const lerEstrategia = () => pedir<Estrategia>("");
export const salvarRascunho = (limiar: number) =>
  pedir<VersaoDaPolitica & { criada: boolean }>("/politica/rascunho", {
    limiar_de_fit: limiar,
  });
export const ativarVersao = (
  versao: number,
  versaoAtiva: number | null,
  autor: string,
  vistas?: VersoesVistas,
) =>
  pedir<Estrategia>("/politica/ativacao", {
    versao,
    versao_ativa: versaoAtiva,
    autor,
    versoes_da_previa: vistas,
  });
export const salvarRascunhoDosPesos = (pesos: Pesos) =>
  pedir<VersaoDosPesos & { criada: boolean }>("/pesos/rascunho", pesos);
// O autor da ativação dos pesos é fixo no servidor: nada digitado fica no registro.
export const ativarPesos = (
  versao: number,
  versaoAtiva: number | null,
  vistas?: VersoesVistas,
) =>
  pedir<Estrategia>("/pesos/ativacao", {
    versao,
    versao_ativa: versaoAtiva,
    versoes_da_previa: vistas,
  });
export const salvarRascunhoDoIcp = (criterios: Criterios) =>
  pedir<VersaoDoIcp & { criada: boolean }>("/icp/rascunho", criterios);
export const ativarIcp = (
  versao: number,
  versaoAtiva: number | null,
  autor: string,
  vistas?: VersoesVistas,
) =>
  pedir<Estrategia>("/icp/ativacao", {
    versao,
    versao_ativa: versaoAtiva,
    autor,
    versoes_da_previa: vistas,
  });
