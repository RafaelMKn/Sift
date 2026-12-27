// As rotas de listas e bloqueios. Contato digitado vai só no corpo do pedido.
import {
  corpoDoEnvio,
  MSG_FORMATO,
  MSG_SEM_REDE,
  objetoOuVazio,
} from "../empresas/fonte";
import {
  lerAcionaveis,
  lerAlterados,
  lerBloqueio,
  lerBloqueios,
  lerEntregas,
  lerHistorico,
  lerLista,
  lerListaDeProspeccao,
  lerListas,
  lerPesquisa,
  lerRecusados,
} from "./leitores";
import {
  type Alvo,
  type Filtros,
  type LeadRecusado,
  type MotivoDeEntrada,
  type MotivoDeSaida,
  type MotivoDoBloqueio,
  SEM_FILTRO,
  type TipoDeBloqueio,
} from "./tipos";

export class ErroDeListas extends Error {
  constructor(
    message: string,
    readonly codigo = "falha",
    /** Só em `lead_bloqueado`: os Leads do pedido que estão bloqueados. */
    readonly bloqueados: LeadRecusado[] = [],
  ) {
    super(message);
  }
}

async function erroDaResposta(resposta: Response): Promise<ErroDeListas> {
  const corpo: unknown = await resposta.json().catch(() => null);
  const { codigo, mensagem, leads } = objetoOuVazio(
    objetoOuVazio(corpo).detail,
  );
  return new ErroDeListas(
    typeof mensagem === "string" && mensagem
      ? mensagem
      : `O servidor respondeu com erro (${resposta.status}).`,
    typeof codigo === "string" ? codigo : "falha",
    recusados(leads),
  );
}

/** Lista malformada não esconde a recusa: fica só a mensagem do servidor. */
function recusados(leads: unknown): LeadRecusado[] {
  try {
    return leads === undefined ? [] : lerRecusados(leads);
  } catch {
    return [];
  }
}

async function pedir<T>(
  caminho: string,
  ler: (corpo: unknown) => T,
  envio?: unknown,
): Promise<T> {
  let resposta: Response;
  try {
    resposta = await fetch(`/api${caminho}`, {
      cache: "no-store",
      headers: { Accept: "application/json" },
      ...(envio === undefined ? {} : corpoDoEnvio(envio)),
    });
  } catch {
    throw new ErroDeListas(MSG_SEM_REDE);
  }
  if (!resposta.ok) throw await erroDaResposta(resposta);
  try {
    return ler(await resposta.json());
  } catch {
    throw new ErroDeListas(MSG_FORMATO);
  }
}

const depoisDe = (depois: string | null) =>
  depois === null ? "" : `?${new URLSearchParams({ depois })}`;
/** Só o que foi escolhido vai na consulta. */
function consulta(depois: string | null, filtros: Filtros): string {
  const parametros = new URLSearchParams(
    Object.entries({ ...filtros, depois: depois ?? "" }).filter(([, v]) => v),
  ).toString();
  return parametros && `?${parametros}`;
}
const daLista = (id: string, resto = "") =>
  `/listas/${encodeURIComponent(id)}${resto}`;
/** Só os campos do contrato: o servidor recusa o que vier a mais. */
const alvos = (leads: readonly Alvo[]) =>
  leads.map(({ alvo_tipo, alvo_id, escopo }) => ({
    alvo_tipo,
    alvo_id,
    escopo,
  }));

export const api = {
  listas: (depois: string | null) =>
    pedir(`/listas${depoisDe(depois)}`, lerListas),
  lista: (id: string) => pedir(daLista(id), lerLista),
  criar: (pedido: { list_id: string; nome: string; oferta_id: string }) =>
    pedir("/listas", lerLista, pedido),
  pesquisa: (id: string, depois: string | null) =>
    pedir(daLista(id, `/pesquisa${depoisDe(depois)}`), lerPesquisa),
  acionaveis: (id: string, depois: string | null, filtros = SEM_FILTRO) =>
    pedir(
      daLista(id, `/acionaveis${consulta(depois, filtros)}`),
      lerAcionaveis,
    ),
  criarDeProspeccao: (pedido: {
    list_id: string;
    nome: string;
    oferta_id: string;
    prospecting_run_id: string;
  }) => pedir("/listas/de-prospeccao", lerListaDeProspeccao, pedido),
  historico: (id: string, depois: string | null) =>
    pedir(daLista(id, `/historico${depoisDe(depois)}`), lerHistorico),
  incluir: (id: string, leads: readonly Alvo[], motivo: MotivoDeEntrada) =>
    pedir(daLista(id, "/leads"), lerAlterados, {
      motivo,
      leads: alvos(leads),
    }),
  retirar: (id: string, leads: readonly Alvo[], motivo: MotivoDeSaida) =>
    pedir(daLista(id, "/retiradas"), lerAlterados, {
      motivo,
      leads: alvos(leads),
    }),
  entregar: (id: string, leads: readonly Alvo[]) =>
    pedir(daLista(id, "/entregas"), lerEntregas, { leads: alvos(leads) }),
  bloqueios: (depois: string | null) =>
    pedir(`/bloqueios${depoisDe(depois)}`, lerBloqueios),
  bloquear: (tipo: TipoDeBloqueio, valor: string, motivo: MotivoDoBloqueio) =>
    pedir("/bloqueios", lerBloqueio, { tipo, valor, motivo }),
  desfazer: (id: string) =>
    pedir(`/bloqueios/${encodeURIComponent(id)}/desfazer`, lerBloqueio, {}),
};

/** `list_id` gerado aqui; `getRandomValues` existe também fora de HTTPS. */
export const novoId = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) =>
    b.toString(16).padStart(2, "0"),
  ).join("");
