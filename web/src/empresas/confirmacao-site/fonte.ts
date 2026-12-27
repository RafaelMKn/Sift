// As duas escritas de `/api/confirmacoes-de-site`. Nome e motivo vão só no corpo.
import {
  corpoDoEnvio,
  MSG_FORMATO,
  MSG_SEM_REDE,
  objetoOuVazio,
} from "../fonte";
import { objeto, ouNulo, texto } from "../leitores";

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

export const lerConfirmacao = objeto<ConfirmacaoDeSite>({
  id: texto,
  alvo_id: texto,
  dominio: texto,
  evidence_id: texto,
  confirmado_por: texto,
  motivo: texto,
  em: texto,
  desfeita_em: ouNulo(texto),
  desfeita_por: ouNulo(texto),
});

export class ErroDeConfirmacao extends Error {
  constructor(
    message: string,
    /** Nulo quando não houve resposta utilizável do servidor. */
    readonly status: number | null = null,
  ) {
    super(message);
  }
}

async function enviar(
  caminho: string,
  envio: unknown,
): Promise<ConfirmacaoDeSite> {
  let resposta: Response;
  try {
    resposta = await fetch(`/api/confirmacoes-de-site${caminho}`, {
      cache: "no-store",
      ...corpoDoEnvio(envio),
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
    return lerConfirmacao(await resposta.json());
  } catch {
    throw new ErroDeConfirmacao(MSG_FORMATO);
  }
}

export const confirmarSite = (pedido: {
  alvo_id: string;
  evidence_id: string;
  nome: string;
  motivo: string;
}) => enviar("", pedido);

export const desfazerConfirmacao = (
  id: string,
  pedido: { nome: string; motivo: string },
) => enviar(`/${encodeURIComponent(id)}/desfazer`, pedido);
