// Servidor falso das rotas da investigação (contrato da #325), só com dados sintéticos: nomes
// inventados e domínios reservados. Guarda o que a tela enviou e recusa como o contrato.
import { vi } from "vitest";
import {
  type Interceptador,
  type Registro,
  resposta,
  tarefa,
} from "./servidorDeTarefas";

export const PROSPECCAO = "prosp-1";
const RAIZ = `/api/prospeccoes/${PROSPECCAO}`;
export const ROTA_DA_PREVIA = `${RAIZ}/previa`;
export const ROTA_DO_PEDIDO = `${RAIZ}/investigacao`;
export const ROTA_DA_LISTA = `/prospectar/${PROSPECCAO}/investigacao`;
const MIB = 1024 * 1024;

interface Limites {
  acoes: number;
  bytes: number;
  tokens: number;
}
type Gasto = Partial<Limites>;

export interface EmpresaFalsa {
  id: string;
  identidade: string;
  nome: string | null;
  uf: string | null;
  municipio: string | null;
  dominio: string | null;
  fonte: string;
  estado: string;
  sites: string[];
  parada: { codigo: string; natureza: string } | null;
  atingida: boolean | null;
  gasto: Gasto;
  /** O campo `analise` do bloco; sem ele a análise ainda não existe. */
  analise?: unknown;
  /** Troca o bloco `investigacao` por este valor, para imitar resposta fora do contrato. */
  bloco?: unknown;
  /** Campos da tarefa a trocar ou, com `undefined`, a tirar da resposta. */
  tarefa?: Registro;
}

/** A empresa `n`, sem site e na fila. */
export function empresa(
  n: number,
  extra: Partial<EmpresaFalsa> = {},
): EmpresaFalsa {
  const dois = String(n).padStart(2, "0");
  return {
    id: `inv-${dois}`,
    identidade: `osm:node-${dois}`,
    nome: `Empresa Exemplo ${dois}`,
    uf: "RJ",
    municipio: "Município Sintético Alfa",
    dominio: null,
    fonte: "osm",
    estado: "na_fila",
    sites: [],
    parada: null,
    atingida: null,
    gasto: {},
    ...extra,
  };
}

/** A análise de uma investigação concluída, no formato do contrato; só códigos fixos. */
export const analiseFalsa = (estado: string, extra: Registro = {}) => ({
  investigation_run_id: "ana-sintetica",
  estado,
  situacao_do_alvo: "resolvido",
  situacao_do_site: null,
  passos: [],
  ofertas: [],
  ...extra,
});

/** O site estava fora do ar: a execução termina e não reabre (#325, "Site que não respondeu"). */
export const SITE_FORA_DO_AR = {
  estado: "concluida",
  atingida: false,
  parada: { codigo: "site_nao_respondeu", natureza: "precisa_de_acao" },
} satisfies Partial<EmpresaFalsa>;

export const empresas = (n: number, extra: Partial<EmpresaFalsa> = {}) =>
  Array.from({ length: n }, (_, i) => empresa(i + 1, extra));

/** Os valores de exemplo do contrato por empresa; na tela, eles vêm sempre do servidor. */
export const sugestaoPara = (candidatos: number, ia = true): Limites => ({
  acoes: 8 * candidatos,
  bytes: 10 * MIB * candidatos,
  tokens: ia ? 200_000 * candidatos : 0,
});
export const LIMITES_DE_3 = sugestaoPara(3);

const recusa = (status: number, codigo: string) =>
  resposta(status, {
    detail: { codigo, mensagem: `texto do servidor: ${codigo}` },
  });

interface Opcoes {
  /** Os limites já confirmados; nulo antes da confirmação. */
  limites?: Limites | null;
  fechado?: boolean;
  /** `previa_pronta` imita a prospecção sem seleção. */
  estado?: string;
  /** Falso imita o provedor de IA sem teto de saída: a sugestão vem com zero tokens. */
  ia?: boolean;
  /** O leitor de sites do servidor está ligado. */
  leituraAtiva?: boolean;
  /** Tira a `identidade` dos itens da lista, como antes da parte B. */
  semIdentidade?: boolean;
  /** Itens por página da lista, para testar a paginação sem criar centenas deles. */
  pagina?: number;
}

export function criarServidorDaInvestigacao(
  inicial: EmpresaFalsa[] = empresas(3),
  {
    limites = null,
    fechado = false,
    estado,
    ia = true,
    leituraAtiva = false,
    semIdentidade = false,
    pagina = 50,
  }: Opcoes = {},
) {
  const base = structuredClone(inicial);
  const gravado = { limites, fechado };
  const chamadas: { metodo: string; caminho: string; corpo: unknown }[] = [];
  let interceptar: Interceptador | undefined;

  const dimensao = (nome: keyof Limites, desta: EmpresaFalsa) => {
    const limite = gravado.limites?.[nome] ?? 0;
    const gasto = base.reduce((s, e) => s + (e.gasto[nome] ?? 0), 0);
    return {
      limite,
      gasto,
      gasto_desta: desta.gasto[nome] ?? 0,
      reservado: 0,
      restante: Math.max(limite - gasto, 0),
    };
  };

  function aguardando(e: EmpresaFalsa) {
    if (e.estado !== "na_fila") return null;
    if (gravado.limites === null) return "confirmacao";
    return e.sites.length > 0 ? null : "site";
  }

  function comoTarefa(e: EmpresaFalsa): Registro {
    return tarefa(e.id, e.estado, {
      tipo: "investigacao",
      tipo_origem: "prospeccao",
      prospecting_run_id: PROSPECCAO,
      motivo: e.parada?.codigo ?? null,
      investigacao:
        "bloco" in e
          ? e.bloco
          : {
              candidato: {
                identidade: semIdentidade ? undefined : e.identidade,
                nome: e.nome,
                uf: e.uf,
                municipio: e.municipio,
              },
              aguardando: aguardando(e),
              meta: { campos: ["cnpj"], atingida: e.atingida },
              orcamento:
                gravado.limites === null
                  ? null
                  : {
                      acoes: dimensao("acoes", e),
                      bytes: dimensao("bytes", e),
                      tokens: dimensao("tokens", e),
                      ms: null,
                      fechado: gravado.fechado,
                    },
              parada: e.parada,
              analise: e.analise ?? null,
            },
      ...e.tarefa,
    });
  }

  const comum = {
    prospecting_run_id: PROSPECCAO,
    plano_sha256: "0".repeat(64),
    estado: estado ?? "selecionada",
    total: base.length,
    total_ambiguos: 0,
    contagens: {},
    recusas: [],
    avisos: [],
    orcamento_esgotado: false,
    versoes: [],
  };

  const prospeccao = () => ({
    ...comum,
    plano: {},
    duplicada_de: null,
    modo_selecao: "automatica",
    total_selecionados: estado === "previa_pronta" ? null : base.length,
    criada_em: "2026-01-10T10:00:00Z",
    selecionada_em: "2026-01-10T10:05:00Z",
  });

  const previa = () => ({
    ...comum,
    itens: base.map((e) => ({
      identidade: e.identidade,
      candidato: {
        fonte: e.fonte,
        chave: e.id,
        nome: e.nome,
        cnpj: null,
        dominio: e.dominio,
        uf: e.uf,
        municipio_codigo: null,
        municipio_nome: e.municipio,
        cnae_principal: null,
        tipo_negocio: null,
        latitude: null,
        longitude: null,
        origens: [],
      },
      resolucao: {
        situacao: "nova",
        criterio: "nome_e_local",
        company_ids: [],
        establishment_id: null,
      },
      selecionado: estado !== "previa_pronta",
      investigation_run_id: e.id,
    })),
    proximo: null,
    ambiguos: [],
  });

  function listar(busca: URLSearchParams): Response {
    const depois = busca.get("depois");
    const inicio =
      depois === null ? 0 : base.findIndex((e) => e.id === depois) + 1;
    const itens = base.slice(inicio, inicio + pagina);
    return resposta(200, {
      itens: itens.map(comoTarefa),
      proximo: inicio + pagina < base.length ? itens.at(-1)?.id : null,
      total: base.length,
    });
  }

  const orcamento = () => ({
    candidatos: base.length,
    sugestao: sugestaoPara(base.length, ia),
    ia_com_limite: ia,
    confirmado: gravado.limites,
    leitura_ativa: leituraAtiva,
  });

  function iniciar(corpo: unknown): Response {
    const { confirmacao_orcamento: pedido, sites } = corpo as {
      confirmacao_orcamento: Limites;
      sites: { identidade: string; dominios: string[] }[];
    };
    const atual = gravado.limites;
    if (atual !== null && JSON.stringify(atual) !== JSON.stringify(pedido))
      return recusa(409, "orcamento_ja_confirmado");
    const pares = sites.map(({ identidade, dominios }) => ({
      alvo: base.find((e) => e.identidade === identidade),
      dominios,
    }));
    if (pares.some((p) => p.alvo === undefined))
      return recusa(422, "candidato_nao_selecionado");
    // Site igual ao gravado não é novo: não conta e não dá erro.
    const novos = pares.flatMap(({ alvo, dominios }) =>
      alvo && String(alvo.sites) !== String(dominios)
        ? [{ alvo, dominios }]
        : [],
    );
    if (novos.some(({ alvo }) => alvo.estado !== "na_fila"))
      return recusa(409, "investigacao_ja_iniciada");
    gravado.limites = pedido;
    for (const { alvo, dominios } of novos) alvo.sites = dominios;
    return resposta(atual === null ? 201 : 200, {
      prospecting_run_id: PROSPECCAO,
      criada: atual === null,
      sites_gravados: novos.length,
    });
  }

  const doPedido = (metodo: string, corpo: unknown) =>
    metodo === "POST" ? iniciar(corpo) : resposta(200, orcamento());

  function controlar(e: EmpresaFalsa, acao: string): Response {
    const destinos: Record<string, Record<string, string>> = {
      pausar: { na_fila: "pausada", rodando: "pausando" },
      cancelar: {
        na_fila: "cancelada",
        rodando: "cancelando",
        pausando: "cancelando",
        pausada: "cancelada",
      },
      retomar: { pausada: "na_fila" },
    };
    const destino = destinos[acao]?.[e.estado];
    if (!destino)
      return resposta(409, { detail: `estado interno: ${e.estado}` });
    e.estado = destino;
    e.parada =
      destino === "pausada" || destino === "cancelada"
        ? { codigo: destino, natureza: "pedido" }
        : null;
    return resposta(200, comoTarefa(e));
  }

  function rotear(metodo: string, caminho: string, corpo: unknown): Response {
    const [rota, busca = ""] = caminho.split("?");
    if (rota === RAIZ) return resposta(200, prospeccao());
    if (rota === ROTA_DA_PREVIA) return resposta(200, previa());
    if (rota === `${RAIZ}/investigacoes`)
      return listar(new URLSearchParams(busca));
    if (rota === ROTA_DO_PEDIDO) return doPedido(metodo, corpo);
    const [, id, acao] =
      /^\/api\/tarefas\/([^/]+)(?:\/(.+))?$/.exec(rota) ?? [];
    const alvo = base.find((e) => e.id === id);
    if (!alvo) return resposta(404, { detail: "Not Found" });
    return acao ? controlar(alvo, acao) : resposta(200, comoTarefa(alvo));
  }

  const fetchFalso = vi.fn(async (entrada: unknown, init?: RequestInit) => {
    const caminho = String(entrada);
    const metodo = init?.method ?? "GET";
    const corpo: unknown = init?.body ? JSON.parse(String(init.body)) : null;
    chamadas.push({ metodo, caminho, corpo });
    return (
      (await interceptar?.(metodo, caminho)) ?? rotear(metodo, caminho, corpo)
    );
  });

  return {
    fetch: fetchFalso as unknown as typeof fetch,
    base,
    gravado,
    chamadas,
    /** Desvia a próxima resposta de quem quiser; devolver `undefined` deixa passar. */
    interceptar(fn: Interceptador | undefined) {
      interceptar = fn;
    },
    /** Muda uma empresa no servidor, como se outra pessoa ou o executor a tivesse movido. */
    mudar(n: number, campos: Partial<EmpresaFalsa>) {
      Object.assign(base[n - 1], campos);
    },
    /** Os corpos dos pedidos que confirmam o limite ou informam um site. */
    confirmacoes: () =>
      chamadas
        .filter((c) => c.metodo === "POST" && c.caminho === ROTA_DO_PEDIDO)
        .map((c) => c.corpo),
    pedidos: (acao: string) =>
      chamadas.filter(
        (c) => c.metodo === "POST" && c.caminho.endsWith(`/${acao}`),
      ).length,
    leiturasDaLista: () =>
      chamadas.filter((c) => c.caminho.startsWith(`${RAIZ}/investigacoes`)),
  };
}

export type ServidorDaInvestigacao = ReturnType<
  typeof criarServidorDaInvestigacao
>;
