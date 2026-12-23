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

export type Registro = Record<string, unknown>;

const ESTADOS_DE_ITEM = [
  "pendente",
  "em_execucao",
  "concluido",
  "falhou",
  "cancelado",
];

/** Um evento como `GET /eventos` o devolve. */
export function eventoDaApi(
  sequencia: number,
  evento = "item_concluido",
  carga: Registro = {},
): Registro {
  return { sequencia, evento, ts: "2026-01-10T10:02:00.000Z", carga };
}

/** `n` eventos seguidos, a partir da sequência 1. */
export const eventosDaApi = (n: number) =>
  Array.from({ length: n }, (_, i) => eventoDaApi(i + 1));

/** Um item como `GET /itens` o devolve. */
export function itemDaApi(
  n: number,
  estado = "pendente",
  extra: Registro = {},
): Registro {
  return {
    acao: "coletar",
    recurso: `https://loja-${n}.example.com/`,
    escopo: `${n}:L${n}`,
    estado,
    tentativas: 0,
    limite_tentativas: 3,
    criado_em: T0,
    atualizado_em: T0,
    ...extra,
  };
}

export interface OpcoesDoServidor {
  eventos?: Record<string, Registro[]>;
  itens?: Record<string, Registro[]>;
  /** Falso imita `criar_app` sem execução durável: as rotas novas respondem 409. */
  duravel?: boolean;
}

export const MSG_SEM_DURAVEL =
  "Eventos, itens e duplicar exigem a execução durável.";
export const MSG_LOTE_EM_ABERTO =
  "Já existe um processamento da planilha em andamento";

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
  const registros = structuredClone({ eventos, itens });
  let copias = 0;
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

  function lerEventos(id: string, query: URLSearchParams): Response {
    const depois = Number(query.get("depois") ?? 0);
    const limite = Number(query.get("limite") ?? 100);
    const resto = (registros.eventos[id] ?? []).filter(
      (e) => Number(e.sequencia) > depois,
    );
    const pagina = resto.slice(0, limite);
    return resposta(200, {
      eventos: pagina,
      proximo: resto.length > limite ? pagina.at(-1)?.sequencia : null,
    });
  }

  function lerItens(id: string, query: URLSearchParams): Response {
    const depois = Number(query.get("depois") ?? 0);
    const limite = Number(query.get("limite") ?? 100);
    const estado = query.get("estado");
    if (estado !== null && !ESTADOS_DE_ITEM.includes(estado))
      return resposta(422, { detail: [{ msg: "estado" }] });
    // O cursor é a posição de criação (o `rowid`), como na API.
    const resto = (registros.itens[id] ?? [])
      .map((item, i) => ({ item, posicao: i + 1 }))
      .filter(
        ({ item, posicao }) =>
          posicao > depois && (estado === null || item.estado === estado),
      );
    const pagina = resto.slice(0, limite);
    return resposta(200, {
      itens: pagina.map(({ item }) => item),
      proximo: resto.length > limite ? pagina.at(-1)?.posicao : null,
    });
  }

  function duplicar(origem: Tarefa): Response {
    const aberto = tarefas.some(
      (t) =>
        t.tipo === "lote" && !TERMINAIS.includes(String(t.estado_execucao)),
    );
    if (origem.tipo === "lote" && aberto)
      return resposta(409, { detail: MSG_LOTE_EM_ABERTO });
    copias += 1;
    const id = `copia-${copias}`;
    const nova = tarefa(id, "na_fila", {
      tipo: origem.tipo,
      feitos: 0,
      total: 0,
      iniciada_em: null,
    });
    tarefas.unshift(nova);
    registros.eventos[id] = [
      eventoDaApi(1, "execucao_criada", { duplicada_de: origem.id }),
    ];
    return resposta(201, { ...nova, estado: "na_fila" });
  }

  /** As três rotas da #211, com as recusas do contrato. */
  function detalhe(metodo: string, id: string, rota: string, busca: string) {
    const alvo = achar(id);
    if (!alvo) return resposta(404, { detail: "Tarefa não encontrada" });
    if (!duravel) return resposta(409, { detail: MSG_SEM_DURAVEL });
    const query = new URLSearchParams(busca);
    if (metodo === "POST") return duplicar(alvo);
    return rota === "eventos" ? lerEventos(id, query) : lerItens(id, query);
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
    const [rotaSemBusca, busca = ""] = caminho.split("?");
    const partes = rotaSemBusca
      .replace("/api/tarefas", "")
      .split("/")
      .filter(Boolean);
    const rota = partes[1];
    const leitura = metodo === "GET" && ["eventos", "itens"].includes(rota);
    if (leitura || (metodo === "POST" && rota === "duplicar"))
      return detalhe(metodo, decodeURIComponent(partes[0]), rota, busca);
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
    registros,
    /** Caminhos pedidos a uma das rotas de leitura, na ordem. */
    pedidosDe(id: string, rota: "eventos" | "itens") {
      return chamadas
        .filter((c) => c.caminho.startsWith(`/api/tarefas/${id}/${rota}?`))
        .map((c) => c.caminho);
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
