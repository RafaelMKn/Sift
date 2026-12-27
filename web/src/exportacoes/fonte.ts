// As rotas de exportação. Cada recusa do contrato diz o que a pessoa faz agora.
import {
  corpoDoEnvio,
  MSG_FORMATO,
  MSG_SEM_REDE,
  objetoOuVazio,
} from "../empresas/fonte";
import { ErroDeListas } from "../listas/fonte";
import { lerDetalhe, lerPagina, lerPrevia, lerResultado } from "./leitores";
import type { Finalidade, Lead } from "./tipos";

export const RECUSAS: Record<string, string> = {
  banco_ocupado: "O Sift está ocupado agora. Espere um pouco e tente de novo.",
  lista_inexistente: "Esta lista não existe mais. Volte para Listas.",
  vinculo_ausente:
    "Um dos Leads já não está nesta lista. Atualize a prévia e confira de novo.",
  lead_inexistente:
    "Um dos Leads não existe mais na base. Atualize a prévia e confira de novo.",
  oferta_divergente:
    "A oferta não confere com a desta lista. Atualize a prévia e confira de novo.",
  pedido_invalido:
    "O Sift não aceitou o pedido. Atualize a página e tente de novo.",
  unidade_repetida:
    "O mesmo Lead foi pedido duas vezes. Atualize a prévia e tente de novo.",
  limite_excedido:
    "São Leads demais para um arquivo só: o limite é 2000. Divida em listas menores.",
  cursor_invalido: "O histórico mudou. Carregue de novo desde o começo.",
  exportacao_desconhecida:
    "Esta exportação não foi encontrada. Volte ao histórico.",
  exportacoes_falharam:
    "A exportação falhou no Sift. Confira o histórico e tente de novo.",
  exportacoes_indisponiveis:
    "A exportação não está ligada neste Sift. Peça a quem cuida da instalação para ligá-la.",
};

async function recusa(resposta: Response): Promise<ErroDeListas> {
  const corpo: unknown = await resposta.json().catch(() => null);
  const { codigo, mensagem } = objetoOuVazio(objetoOuVazio(corpo).detail);
  const chave = typeof codigo === "string" ? codigo : "falha";
  const doServidor =
    typeof mensagem === "string" && mensagem
      ? mensagem
      : `O servidor respondeu com erro (${resposta.status}).`;
  return new ErroDeListas(
    Object.hasOwn(RECUSAS, chave) ? (RECUSAS[chave] as string) : doServidor,
    chave,
  );
}

/** O código `falha` é o único em que não se sabe se o servidor gravou. */
async function chamar<T>(
  caminho: string,
  ler: (corpo: unknown) => T,
  opcoes: RequestInit = { headers: { Accept: "application/json" } },
): Promise<T> {
  const resposta = await fetch(`/api${caminho}`, {
    cache: "no-store",
    ...opcoes,
  }).catch(() => {
    throw new ErroDeListas(MSG_SEM_REDE);
  });
  if (!resposta.ok) throw await recusa(resposta);
  try {
    return ler(await resposta.json());
  } catch {
    throw new ErroDeListas(MSG_FORMATO);
  }
}

/** Nos pedidos que gravam: sem resposta, diz o que conferir antes de repetir. */
const talvezGravado = (aviso: string) => (e: ErroDeListas) => {
  if (e.codigo !== "falha") throw e;
  throw new ErroDeListas(`${e.message} ${aviso}`);
};

const uma = (id: string) => `/exportacoes/${encodeURIComponent(id)}`;

export const api = {
  previa: (list_id: string) =>
    chamar(
      "/exportacoes/previa",
      lerPrevia,
      corpoDoEnvio({ list_id, leads: null }),
    ),
  gerar: (pedido: {
    list_id: string;
    finalidade: Finalidade;
    leads: (Lead & { assinatura: string })[];
    marcar_entregue: boolean;
  }) =>
    chamar(
      "/exportacoes",
      lerResultado,
      corpoDoEnvio({ ...pedido, confirmado: true }),
    ).catch(
      talvezGravado(
        "A exportação pode ter sido gravada: confira o histórico antes de gerar de novo.",
      ),
    ),
  repetir: (id: string) =>
    chamar(`${uma(id)}/repetir`, lerResultado, { method: "POST" }).catch(
      talvezGravado(
        "A nova exportação pode já estar no histórico: confira antes de repetir.",
      ),
    ),
  obter: (id: string) => chamar(uma(id), lerDetalhe),
  historico: (cursor: string | null) =>
    chamar(
      `/exportacoes${cursor === null ? "" : `?${new URLSearchParams({ cursor })}`}`,
      lerPagina,
    ).catch((e: ErroDeListas) => {
      // Cursor recusado só se resolve do começo: é o código que a Secao conhece.
      if (e.codigo === "cursor_invalido")
        throw new ErroDeListas(e.message, "cursor_desatualizado");
      throw e;
    }),
};
