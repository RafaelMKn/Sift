// As rotas de `/api/confirmacoes-de-site`. Nome e motivo vão só no corpo.
import {
  corpoDoEnvio,
  MSG_FORMATO,
  MSG_SEM_REDE,
  objetoOuVazio,
} from "../fonte";
import { inteiro, lista, logico, objeto, ouNulo, texto } from "../leitores";

export interface ConfirmacaoDeSite {
  id: string;
  alvo_id: string;
  dominio: string;
  evidence_id: string;
  confirmado_por: string;
  motivo: string;
  em: string;
  desfeita_em: string | null;
  desfeita_por: string | null;
}

const daConfirmacao = {
  id: texto,
  alvo_id: texto,
  dominio: texto,
  evidence_id: texto,
  confirmado_por: texto,
  motivo: texto,
  em: texto,
  desfeita_em: ouNulo(texto),
  desfeita_por: ouNulo(texto),
};
export const lerConfirmacao = objeto<ConfirmacaoDeSite>(daConfirmacao);

// Formato do `GET` pedido na issue 502.
export interface TrechoDoSite {
  evidence_id: string;
  trecho: string;
  url: string;
  lido_em: string;
}

export interface SituacaoDoSite {
  alvo_id: string;
  dominio: string | null;
  pode_confirmar: boolean;
  impedimento: string | null;
  confirmacao:
    | (ConfirmacaoDeSite & {
        trecho: string | null;
        vence_em: string | null;
      })
    | null;
  trechos: TrechoDoSite[];
  trechos_total: number;
}

const confirmacaoAtual = objeto<NonNullable<SituacaoDoSite["confirmacao"]>>({
  ...daConfirmacao,
  trecho: ouNulo(texto),
  vence_em: ouNulo(texto),
});
const trechoDoSite = objeto<TrechoDoSite>({
  evidence_id: texto,
  trecho: texto,
  url: texto,
  lido_em: texto,
});
export const lerSituacao = objeto<SituacaoDoSite>({
  alvo_id: texto,
  dominio: ouNulo(texto),
  pode_confirmar: logico,
  impedimento: ouNulo(texto),
  confirmacao: ouNulo(confirmacaoAtual),
  trechos: lista(trechoDoSite),
  trechos_total: inteiro,
});

/** Os campos que a leitura confere, pelo nome do modelo no OpenAPI. */
export const CAMPOS_DA_SITUACAO = {
  ConfirmacaoAtual: confirmacaoAtual.campos,
  SituacaoParaConfirmar: lerSituacao.campos,
  TrechoParaConfirmar: trechoDoSite.campos,
};

export class ErroDeConfirmacao extends Error {
  constructor(
    message: string,
    /** Nulo quando não houve resposta utilizável do servidor. */
    readonly status: number | null = null,
  ) {
    super(message);
  }
}

async function pedir<T>(
  caminho: string,
  ler: (corpo: unknown) => T,
  envio?: unknown,
): Promise<T> {
  let resposta: Response;
  try {
    resposta = await fetch(`/api/confirmacoes-de-site${caminho}`, {
      cache: "no-store",
      headers: { Accept: "application/json" },
      ...(envio === undefined ? {} : corpoDoEnvio(envio)),
    });
  } catch {
    throw new ErroDeConfirmacao(MSG_SEM_REDE);
  }
  if (!resposta.ok) {
    const corpo: unknown = await resposta.json().catch(() => null);
    const { mensagem } = objetoOuVazio(objetoOuVazio(corpo).detail);
    throw new ErroDeConfirmacao(
      typeof mensagem === "string" && mensagem
        ? mensagem
        : `O servidor respondeu com erro (${resposta.status}).`,
      resposta.status,
    );
  }
  try {
    return ler(await resposta.json());
  } catch {
    throw new ErroDeConfirmacao(MSG_FORMATO);
  }
}

export async function consultarSite(alvo_id: string) {
  const situacao = await pedir(
    `?${new URLSearchParams({ alvo_id })}`,
    lerSituacao,
  );
  if (situacao.alvo_id !== alvo_id) throw new ErroDeConfirmacao(MSG_FORMATO);
  return situacao;
}

export const confirmarSite = (pedido: {
  alvo_id: string;
  evidence_id: string;
  nome: string;
  motivo: string;
}) => pedir("", lerConfirmacao, pedido);

export const desfazerConfirmacao = (
  id: string,
  pedido: { nome: string; motivo: string },
) => pedir(`/${encodeURIComponent(id)}/desfazer`, lerConfirmacao, pedido);
