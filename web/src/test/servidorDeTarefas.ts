// Servidor falso das rotas de tarefas (docs/engenharia/execucao-tarefas.md), só com dados
// sintéticos. Aplica as transições do contrato e recusa como a API: 404 e 409 com `detail`.
import { vi } from "vitest";

export type Tarefa = Record<string, unknown> & {
  id: string;
  estado_execucao?: string;
};

const T0 = "2026-01-10T10:00:00Z";

const LEGADO: Record<string, string> = {
  pausando: "rodando",
  cancelando: "rodando",
  pausada: "na_fila",
  cancelada: "falhou",
};

const TERMINAIS = ["cancelada", "concluida", "falhou"];

const PEDIDOS: Record<string, Record<string, string>> = {
  pausar: { na_fila: "pausada", rodando: "pausando" },
  cancelar: {
    na_fila: "cancelada",
    rodando: "cancelando",
    pausando: "cancelando",
    pausada: "cancelada",
  },
  retomar: { pausada: "na_fila" },
};

/** Uma tarefa como `GET /api/tarefas/{id}` a devolve. */
export function tarefa(
  id: string,
  estadoExecucao: string | undefined,
  extra: Record<string, unknown> = {},
): Tarefa {
  const terminal = estadoExecucao ? TERMINAIS.includes(estadoExecucao) : false;
  return {
    id,
    tipo: "lote",
    estado: estadoExecucao
      ? (LEGADO[estadoExecucao] ?? estadoExecucao)
      : "rodando",
    etapa: estadoExecucao ?? "Coletando",
    feitos: 2,
    total: 5,
    criada_em: T0,
    terminada_em: terminal ? "2026-01-10T10:30:00Z" : null,
    erro: null,
    investigation_run_id: id,
    tipo_origem: "avulsa",
    prospecting_run_id: null,
    iniciada_em: "2026-01-10T10:01:00Z",
    motivo: null,
    ...(estadoExecucao ? { estado_execucao: estadoExecucao } : {}),
    ...extra,
  };
}

export interface OpcoesDoServidor {
  /** RunEvents por execução, em ordem de `sequencia`. */
  eventos?: Record<string, EventoDaApi[]>;
  /** WorkItems por execução, em ordem de criação. */
  itens?: Record<string, ItemDaApi[]>;
  /** Falso: a execução durável está desligada e as rotas novas respondem 409. */
  duravel?: boolean;
}

export const SEM_DURAVEL =
  "Eventos, itens e duplicar exigem a execução durável, que não está ligada neste servidor.";

/** Um evento como `GET /eventos` o devolve. */
export function eventoDaApi(
  sequencia: number,
  evento = "item_concluido",
  carga: Record<string, unknown> = {},
) {
  return { sequencia, evento, ts: "2026-01-10T10:05:00.000Z", carga };
}
export type EventoDaApi = ReturnType<typeof eventoDaApi>;

/** Um item como `GET /itens` o devolve: sem id e sem resultado parcial. */
export function itemDaApi(n: number, estado = "concluido") {
  return {
    acao: "coletar",
    recurso: `https://loja-${String(n).padStart(3, "0")}.example.com/`,
    escopo: `${n}:L-${n}`,
    estado,
    tentativas: estado === "pendente" ? 0 : 1,
    limite_tentativas: 2,
    criado_em: T0,
    atualizado_em: "2026-01-10T10:05:00.000Z",
  };
}
export type ItemDaApi = ReturnType<typeof itemDaApi>;

/** `n` itens numerados a partir de 1. */
export function itensDaApi(n: number, estado = "concluido"): ItemDaApi[] {
  return Array.from({ length: n }, (_, i) => itemDaApi(i + 1, estado));
}

export type Interceptador = (
  metodo: string,
  caminho: string,
) => Promise<Response | undefined> | Response | undefined;

export function resposta(status: number, corpo: unknown): Response {
  return new Response(JSON.stringify(corpo), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/** O `estado` das rotas de sempre: o durável traduzido para os quatro que o cliente antigo conhece. */
function legado(t: Tarefa): unknown {
  return LEGADO[String(t.estado_execucao)] ?? t.estado_execucao;
}

export function criarServidorDeTarefas(
  inicial: Tarefa[],
  { eventos = {}, itens = {}, duravel = true }: OpcoesDoServidor = {},
) {
  const tarefas = structuredClone(inicial);
  let copias = 0;
  const chamadas: Array<{ metodo: string; caminho: string }> = [];
  let interceptar: Interceptador | undefined;

  const achar = (id: string) => tarefas.find((t) => t.id === id);

  function pedir(acao: string, id: string): Response {
    const alvo = achar(id);
    if (!alvo) return resposta(404, { detail: "Tarefa não encontrada" });
    const atual = String(alvo.estado_execucao);
    const destino = PEDIDOS[acao]?.[atual];
    if (!destino)
      return resposta(409, {
        detail: `Não é possível ${acao} a tarefa: ela está ${atual}.`,
      });
    alvo.estado_execucao = destino;
    alvo.etapa = destino;
    if (TERMINAIS.includes(destino)) alvo.terminada_em = "2026-01-10T11:00:00Z";
    // As rotas novas trazem o estado durável completo em `estado`.
    return resposta(200, { ...alvo, estado: destino });
  }

  function ler(partes: string[]): Response {
    if (partes.length === 0)
      return resposta(
        200,
        tarefas.map((t) => ({ ...t, estado: legado(t) })),
      );
    const alvo = achar(decodeURIComponent(partes[0]));
    return alvo
      ? resposta(200, { ...alvo, estado: legado(alvo) })
      : resposta(404, { detail: "Tarefa não encontrada" });
  }

  /** Uma página: `cursorDe` dá o valor que volta em `depois`; `proximo` só existe se sobrou linha. */
  function pagina<T>(
    linhas: T[],
    nome: string,
    consulta: URLSearchParams,
    cursorDe: (linha: T) => number,
  ): Response {
    const depois = Number(consulta.get("depois") ?? 0);
    const limite = Number(consulta.get("limite") ?? 100);
    const restantes = linhas.filter((l) => cursorDe(l) > depois);
    const lidas = restantes.slice(0, limite);
    return resposta(200, {
      [nome]: lidas,
      proximo:
        restantes.length > limite ? cursorDe(lidas[lidas.length - 1]) : null,
    });
  }

  function lerDetalhe(
    id: string,
    parte: string,
    consulta: URLSearchParams,
  ): Response {
    if (!achar(id)) return resposta(404, { detail: "Tarefa não encontrada" });
    if (!duravel) return resposta(409, { detail: SEM_DURAVEL });
    if (parte === "eventos")
      return pagina(eventos[id] ?? [], parte, consulta, (e) => e.sequencia);
    const todos = itens[id] ?? [];
    const estado = consulta.get("estado");
    // O cursor é opaco para a tela: aqui, dez vezes a posição do item.
    return pagina(
      todos.filter((i) => !estado || i.estado === estado),
      parte,
      consulta,
      (i) => (todos.indexOf(i) + 1) * 10,
    );
  }

  function duplicar(id: string): Response {
    if (!achar(id)) return resposta(404, { detail: "Tarefa não encontrada" });
    if (!duravel) return resposta(409, { detail: SEM_DURAVEL });
    copias += 1;
    const nova = tarefa(`${id}-copia-${copias}`, "na_fila", {
      feitos: 0,
      total: 0,
      iniciada_em: null,
    });
    tarefas.unshift(nova);
    return resposta(201, nova);
  }

  function rotear(metodo: string, url: string): Response {
    const [caminho, consulta = ""] = url.split("?");
    const partes = caminho
      .replace("/api/tarefas", "")
      .split("/")
      .filter(Boolean);
    if (metodo === "GET" && partes.length <= 1) return ler(partes);
    if (metodo === "GET" && ["eventos", "itens"].includes(partes[1]))
      return lerDetalhe(
        decodeURIComponent(partes[0]),
        partes[1],
        new URLSearchParams(consulta),
      );
    if (metodo === "POST" && partes[1] === "duplicar")
      return duplicar(decodeURIComponent(partes[0]));
    if (metodo === "POST" && partes.length === 2)
      return pedir(partes[1], decodeURIComponent(partes[0]));
    return resposta(404, { detail: "Not Found" });
  }

  const fetchFalso = vi.fn(
    async (entrada: RequestInfo | URL, init?: RequestInit) => {
      const caminho = String(entrada);
      const metodo = init?.method ?? "GET";
      chamadas.push({ metodo, caminho });
      return (await interceptar?.(metodo, caminho)) ?? rotear(metodo, caminho);
    },
  );

  return {
    fetch: fetchFalso as unknown as typeof fetch,
    chamadas,
    /** Desvia a próxima resposta de quem quiser; devolver `undefined` deixa passar. */
    interceptar(fn: Interceptador | undefined) {
      interceptar = fn;
    },
    /** Muda a tarefa no servidor, como se outro processo a tivesse movido. */
    mudar(id: string, campos: Record<string, unknown>) {
      const alvo = achar(id);
      if (alvo) Object.assign(alvo, campos);
    },
    leituras(id: string) {
      return chamadas.filter(
        (c) => c.metodo === "GET" && c.caminho === `/api/tarefas/${id}`,
      ).length;
    },
    /** Os caminhos lidos em `/eventos` ou `/itens`, com a consulta, na ordem. */
    lidos(parte: "eventos" | "itens") {
      return chamadas
        .filter((c) => c.metodo === "GET" && c.caminho.includes(`/${parte}?`))
        .map((c) => c.caminho.split("?")[1]);
    },
    pedidos(acao?: string) {
      return chamadas.filter(
        (c) => c.metodo === "POST" && (!acao || c.caminho.endsWith(`/${acao}`)),
      ).length;
    },
  };
}
