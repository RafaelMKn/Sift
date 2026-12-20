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

export function criarServidorDeTarefas(inicial: Tarefa[]) {
  const tarefas = structuredClone(inicial);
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

  function rotear(metodo: string, caminho: string): Response {
    const partes = caminho
      .replace("/api/tarefas", "")
      .split("/")
      .filter(Boolean);
    if (metodo === "GET" && partes.length <= 1) return ler(partes);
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
    pedidos(acao?: string) {
      return chamadas.filter(
        (c) => c.metodo === "POST" && (!acao || c.caminho.endsWith(`/${acao}`)),
      ).length;
    },
  };
}
