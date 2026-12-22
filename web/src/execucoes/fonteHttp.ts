// Fonte de dados do monitor sobre as rotas reais (docs/engenharia/execucao-tarefas.md):
//   GET  /api/tarefas, GET /api/tarefas/{id}
//   GET  /api/tarefas/{id}/eventos, GET /api/tarefas/{id}/itens
//   POST /api/tarefas/{id}/pausar | cancelar | retomar | duplicar
// A API não informa resultado parcial, meta nem orçamento: `detalhar` devolve
// `itens: null` e `orcamento: null`, e o monitor mostra "ainda não disponível"
// no lugar, sem inventar número.
import { ErroFonte, type FonteDeExecucoes } from "./fonte";
import {
  contagem,
  ehObjeto,
  invalida,
  lerFunil,
  lerPaginaDeEventos,
  lerPaginaDeItens,
  type Objeto,
} from "./respostas";
import {
  ESTADO_DESCONHECIDO,
  ESTADOS_EXECUCAO,
  type EstadoExecucao,
  type EventoDeExecucao,
  type Execucao,
  ORIGENS,
  type Progresso,
  type TipoOrigem,
} from "./tipos";

export interface OpcoesDaFonteHttp {
  /** Troca o `fetch` (testes). Por padrão usa o do navegador, na hora de cada chamada. */
  fetchImpl?: typeof fetch;
  /** Prefixo das rotas; o padrão é `/api`. */
  base?: string;
}

export const MSG_SEM_REDE =
  "Não foi possível falar com o servidor. Confira a conexão e tente de novo.";
const MSG_NAO_ENCONTRADA = "Execução não encontrada.";
const MSG_TRANSICAO = "A execução não aceita esse pedido no estado atual.";
const MSG_LEITURA_RECUSADA = "O servidor não oferece este dado agora.";
const LIMITE_DA_MENSAGEM = 500;
/** O maior `limite` que a rota aceita: a leitura dos eventos vai até o fim. */
const EVENTOS_POR_PAGINA = 500;
const ITENS_POR_PAGINA = 100;

/** Texto ou nulo (ausente e `null` valem nulo). Qualquer outro tipo invalida a resposta. */
function textoOuNulo(valor: unknown): string | null {
  if (valor === undefined || valor === null) return null;
  if (typeof valor !== "string") return invalida();
  return valor;
}

/** `feitos` e `total` inteiros, sem negativo, com `feitos` até `total`; fora disso a fonte não informa. */
function lerProgresso(bruto: Objeto): Progresso | null {
  const feitos = contagem(bruto.feitos);
  const total = contagem(bruto.total);
  if (feitos === null || total === null || feitos > total) return null;
  return { feitos, total };
}

function lerEstado(
  bruto: Objeto,
): Pick<Execucao, "estado" | "estado_recebido"> {
  const recebido = bruto.estado_execucao;
  if (
    typeof recebido === "string" &&
    (ESTADOS_EXECUCAO as readonly string[]).includes(recebido)
  )
    return { estado: recebido as EstadoExecucao };
  return {
    estado: ESTADO_DESCONHECIDO,
    estado_recebido: typeof recebido === "string" ? recebido : null,
  };
}

function lerOrigem(valor: unknown): TipoOrigem | null {
  return (ORIGENS as readonly unknown[]).includes(valor)
    ? (valor as TipoOrigem)
    : null;
}

/**
 * Uma tarefa da API como `Execucao`. O `id` da tarefa é o `investigation_run_id`
 * (execucao-tarefas.md) e é o que as rotas pedem, então é ele que vira o id da
 * execução. `idEsperado` amarra a resposta ao pedido que a originou.
 */
export function lerTarefa(
  bruto: unknown,
  idEsperado?: string,
): { execucao: Execucao; progresso: Progresso | null } {
  if (!ehObjeto(bruto)) return invalida();
  const { id, criada_em: criadaEm } = bruto;
  if (typeof id !== "string" || !id) return invalida();
  if (typeof criadaEm !== "string" || !criadaEm) return invalida();
  if (idEsperado !== undefined && id !== idEsperado)
    throw new ErroFonte(
      "indisponivel",
      "O servidor respondeu sobre outra execução.",
    );
  return {
    execucao: {
      investigation_run_id: id,
      ...lerEstado(bruto),
      tipo_origem: lerOrigem(bruto.tipo_origem),
      prospecting_run_id: textoOuNulo(bruto.prospecting_run_id),
      criada_em: criadaEm,
      iniciada_em: textoOuNulo(bruto.iniciada_em),
      terminada_em: textoOuNulo(bruto.terminada_em),
      motivo: textoOuNulo(bruto.motivo),
      erro: textoOuNulo(bruto.erro),
    },
    progresso: lerProgresso(bruto),
  };
}

/** A mensagem do servidor (`{"detail": "..."}`), limitada, ou nada se não houver texto. */
async function detalheDaResposta(resposta: Response): Promise<string | null> {
  const corpo: unknown = await resposta.json().catch(() => null);
  if (!ehObjeto(corpo) || typeof corpo.detail !== "string") return null;
  const texto = corpo.detail.trim();
  return texto ? texto.slice(0, LIMITE_DA_MENSAGEM) : null;
}

async function erroDaResposta(
  resposta: Response,
  quando404: string,
  quando409: string,
): Promise<ErroFonte> {
  if (resposta.status === 404)
    return new ErroFonte(
      "nao_encontrada",
      (await detalheDaResposta(resposta)) ?? quando404,
    );
  if (resposta.status === 409)
    return new ErroFonte(
      "transicao_invalida",
      (await detalheDaResposta(resposta)) ?? quando409,
    );
  return new ErroFonte(
    "indisponivel",
    resposta.status >= 500
      ? `O servidor respondeu com erro (${resposta.status}).`
      : `O servidor recusou o pedido (${resposta.status}).`,
  );
}

export function criarFonteHttp({
  fetchImpl,
  base = "/api",
}: OpcoesDaFonteHttp = {}): Required<FonteDeExecucoes> {
  async function chamar(
    caminho: string,
    metodo: "GET" | "POST",
    quando404 = MSG_NAO_ENCONTRADA,
    quando409 = metodo === "GET" ? MSG_LEITURA_RECUSADA : MSG_TRANSICAO,
  ): Promise<unknown> {
    let resposta: Response;
    try {
      resposta = await (fetchImpl ?? fetch)(`${base}${caminho}`, {
        method: metodo,
        cache: "no-store",
        headers: { Accept: "application/json" },
      });
    } catch {
      throw new ErroFonte("indisponivel", MSG_SEM_REDE);
    }
    if (!resposta.ok)
      throw await erroDaResposta(resposta, quando404, quando409);
    try {
      return await resposta.json();
    } catch {
      return invalida();
    }
  }

  const rota = (id: string) => `/tarefas/${encodeURIComponent(id)}`;

  async function pedir(
    acao: "pausar" | "cancelar" | "retomar",
    id: string,
  ): Promise<Execucao> {
    return lerTarefa(await chamar(`${rota(id)}/${acao}`, "POST"), id).execucao;
  }

  return {
    async listar() {
      const corpo = await chamar(
        "/tarefas",
        "GET",
        "A lista de execuções não existe neste servidor.",
      );
      if (!Array.isArray(corpo)) return invalida();
      // Um id repetido na resposta vale uma vez só (vence a primeira, a mais nova).
      const porId = new Map<string, Execucao>();
      for (const tarefa of corpo) {
        const { execucao } = lerTarefa(tarefa);
        if (!porId.has(execucao.investigation_run_id))
          porId.set(execucao.investigation_run_id, execucao);
      }
      return [...porId.values()];
    },
    async detalhar(id) {
      const corpo = await chamar(rota(id), "GET");
      const { execucao, progresso } = lerTarefa(corpo, id);
      const funil = lerFunil(ehObjeto(corpo) ? corpo.funil : null);
      return { execucao, itens: null, funil, orcamento: null, progresso };
    },
    async eventos(id, depoisDe = 0) {
      const lidos: EventoDeExecucao[] = [];
      let depois: number | null = depoisDe;
      // Termina sempre: cada página aceita traz ao menos um evento novo.
      while (depois !== null) {
        const consulta = `depois=${depois}&limite=${EVENTOS_POR_PAGINA}`;
        const pagina = lerPaginaDeEventos(
          await chamar(`${rota(id)}/eventos?${consulta}`, "GET"),
          depois,
        );
        lidos.push(...pagina.eventos);
        depois = pagina.proximo;
      }
      return lidos;
    },
    async itens(id, { estado, depois = 0 } = {}) {
      const consulta = `depois=${depois}&limite=${ITENS_POR_PAGINA}${estado ? `&estado=${estado}` : ""}`;
      return lerPaginaDeItens(
        await chamar(`${rota(id)}/itens?${consulta}`, "GET"),
        depois,
        estado,
      );
    },
    pausar: (id) => pedir("pausar", id),
    cancelar: (id) => pedir("cancelar", id),
    retomar: (id) => pedir("retomar", id),
    async duplicar(id) {
      // Um POST por chamada, sem repetição: duplicar de novo cria outra execução.
      const { execucao } = lerTarefa(
        await chamar(`${rota(id)}/duplicar`, "POST"),
      );
      return execucao.investigation_run_id === id ? invalida() : execucao;
    },
  };
}
