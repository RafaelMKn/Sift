// Contrato com src/raio_x/web/app.py. Campos nulos = etapa ainda não produzida pelo pipeline.

export type StatusLoja =
  | "liberada"
  | "parcial"
  | "aguardando_verificacao"
  | "revisao_humana"
  | "falhou"
  | "duplicada";
export type Dimensao = "comercial" | "cs" | "suporte" | "risco";
export type TipoNegocio =
  | "ecommerce"
  | "b2b_servicos"
  | "clinica"
  | "saas"
  | "outro";
export type Porte = "micro" | "pequeno" | "medio" | "grande";

export interface Evidencia {
  trecho: string;
  trecho_original?: string;
  tipo: "observado" | "estimado";
}
export interface AvaliacaoDimensao {
  estado: "liberada" | "pendente" | "nao_avaliada";
  motivo: string | null;
  evidencias: Evidencia[];
}
export interface Alerta {
  texto: string;
  origem: string; // "guardrails de URL", "coleta", "G19", "G20", "G21", "verificação"
  gravidade: "info" | "atencao" | "bloqueio";
  fonte: string | null; // URL da página que sustenta o alerta
  trecho: string | null;
}
export interface Pendencia {
  dimensao: Dimensao | "linha";
  motivo: string;
}
export type SituacaoDoCriterio = "atende" | "nao_atende" | "sem_informacao";
export interface CriterioDoFit {
  /** Posição na oferta, de 1 a 10. */
  numero: number;
  texto: string;
  situacao: SituacaoDoCriterio;
  /** Nulos em `sem_informacao`. */
  trecho: string | null;
  fonte: string | null;
  motivo: string | null;
}
export interface FitProduto {
  produto: string;
  estado: "pontuado" | "proibido" | "revisao" | "sem_dados";
  /** De 0 a 10. Nota 0 não quer dizer proibido: quem decide é o `estado`. */
  nota: number | null;
  /** Um por critério da oferta. Vazia em proibido e revisão; ausente no registro antigo. */
  criterios?: CriterioDoFit[] | null;
  criterio_alcancado?: string | null;
  por_que?: string | null;
  por_que_nao?: string | null;
  o_que_falta?: string | null;
  evidencias?: { trecho: string; fonte: string }[];
}
export interface Rodada {
  rodada_id: string;
  iniciada_em: string;
  versao_codigo: string;
  modelo_verificacao?: string | null;
}

export interface Telefone {
  numero: string;
  e164: string;
  whatsapp: string | null;
  celular: boolean;
}
export interface Email {
  email: string;
  mailto: string;
}
export interface Contatos {
  telefones: Telefone[];
  emails: Email[];
}
export interface Loja {
  id: string;
  url_bruta: string;
  url_limpa: string | null;
  url_final: string | null;
  dominio: string | null;
  status: StatusLoja;
  motivo_status: string | null;
  status_coleta: string | null;
  decisao_guardrail: string | null;
  coletado_em: string | null;
  fonte: string | null;
  tem_markdown: boolean;
  contatos: Contatos | null;
  dimensoes: Record<Dimensao, AvaliacaoDimensao>;
  dimensoes_liberadas: number;
  alertas: Alerta[];
  pendencias: Pendencia[];
  hil: boolean;
  tipo_negocio: TipoNegocio | null;
  potencial: number | null;
  potencial_justificativa: string | null;
  segmento: string | null;
  porte: Porte | null;
  segmento_porte_justificativa: string | null;
  segmento_porte_trecho: string | null;
  fit: FitProduto[] | null;
  rodada: Rodada | null;
  posicao: number | null; // só liberada/parcial recebem posição
}

export interface Lote {
  lote_id: string;
  arquivo_original: string;
  criado_em: string;
  terminado_em: string | null;
  total_urls: number;
  ignoradas: number;
  coluna_url: string;
  estado: "na_fila" | "rodando" | "concluido" | "falhou";
  erro: string | null;
  tarefa_id: string | null;
  pasta: string;
  ativo: boolean;
}
export interface HistoricoLotesResposta {
  ativo: string | null;
  lotes: Lote[];
}
export interface PreviaLote {
  arquivo: string;
  encoding: "utf-8-sig" | "utf-8" | "latin-1";
  delimitador: "," | ";";
  colunas: string[];
  coluna_url: string;
  previa: Record<string, string>[];
  total_urls: number;
  ignoradas: number;
  ids_gerados: boolean;
}

export interface ResumoFila {
  lote?: Lote | null;
  total: number;
  por_status: Record<StatusLoja, number>;
  com_alerta: number;
  rodada: Rodada | null;
  criterio_fila: string;
}
export interface Fila {
  resumo: ResumoFila;
  lojas: Loja[];
}

export interface Produto {
  nome: string;
  categoria: string;
  descricao: string;
  criterio_3: string;
  criterio_7: string;
  /** Os critérios da oferta, na ordem dela. */
  criterios?: string[];
  versao_matriz: string;
}
export interface Oferta extends Produto {
  id: string;
  ativo: boolean;
  ordem: number;
  /** De 1 a 10, na ordem da oferta. O par antigo repete os dois primeiros. */
  criterios: string[];
}
export type NovaOferta = Pick<Oferta, "nome" | "descricao" | "criterios"> &
  Partial<Pick<Oferta, "categoria" | "ordem">>;
export type EdicaoOferta = Partial<NovaOferta & Pick<Oferta, "ativo">>;
export interface ResultadoImportacaoPortfolio {
  criadas: number;
  atualizadas: number;
  inalteradas: number;
}
export interface ErroLinhaCsv {
  linha: number;
  erro: string;
}
export interface LinhaFit {
  id: string;
  dominio: string | null;
  url_bruta: string;
  status: StatusLoja;
  tipo_negocio: TipoNegocio | null;
  segmento: string | null;
  porte: Porte | null;
  celulas: Record<string, FitProduto | null>;
}
export interface MatrizFit {
  produtos: Produto[];
  linhas: LinhaFit[];
  disponivel: boolean;
  motivo: string | null;
  produtos_desconhecidos: string[];
}

export interface Tarefa {
  id: string;
  tipo: "lote" | "consulta";
  estado: "na_fila" | "rodando" | "concluida" | "falhou";
  etapa: string;
  feitos: number;
  total: number;
  criada_em: string;
  terminada_em: string | null;
  erro: string | null;
  aviso?: string; // lote ou consulta que terminou com sites em erro inesperado
  url?: string;
  arquivo?: string;
  lote_id?: string;
  resultado_id?: string | null; // consulta: id da loja em /api/lojas/{id}
  // Execução durável (docs/engenharia/execucao-tarefas.md). A união de `estado` acima não muda:
  // o estado completo vem em `estado_execucao`, só nas rotas com a execução ligada.
  estado_execucao?: string;
  investigation_run_id?: string;
  iniciada_em?: string | null;
  motivo?: string | null;
}
export type ProvedorIA = "anthropic" | "openai" | "openrouter" | "claude_cli";
export interface StatusIA {
  provedor_ativo: ProvedorIA;
  modelo: string;
  modelo_verificacao: string;
  modelo_analise: string;
  configurado: boolean;
  motivo_indisponivel: string | null;
  modos_disponiveis: ProvedorIA[];
  cli_local_disponivel: boolean;
}
export interface StatusServidor {
  saida: string;
  tem_dados: boolean;
  ia: StatusIA;
  planilha_padrao: string;
  lote_ativo?: Lote | null;
}
export interface InfoProvedorIA {
  nome: string;
  tipo: "api_key" | "cli_local";
  env_var: string | null;
  chave_configurada: boolean | null;
  disponivel: boolean;
  motivo_indisponivel: string | null;
  modelo_verificacao: string;
  modelo_analise: string;
  modelo_padrao: string;
  aviso_compliance: string | null;
}
export interface ConfigIA extends StatusIA {
  cli_local_permitido: boolean;
  cli_local_binario: boolean;
  provedores: Record<ProvedorIA, InfoProvedorIA>;
}
export interface AtualizacaoConfigIA {
  provedor_ativo?: ProvedorIA;
  modelo_verificacao?: string;
  modelo_analise?: string;
  modelo?: string;
  modelos?: Partial<
    Record<ProvedorIA, { verificacao?: string; analise?: string }>
  >;
}

export const EVENTO_CONFIG_IA_ATUALIZADA = "sift:config-ia-atualizada";

export class ErroApi extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly detail: unknown,
  ) {
    super(message);
  }
}

export class ErroImportacaoCsv extends Error {
  constructor(readonly erros: ErroLinhaCsv[]) {
    super("CSV inválido. Nenhuma oferta foi alterada.");
  }
}

export class ErroPlanilhaCsv extends Error {
  constructor(
    readonly erros: ErroLinhaCsv[],
    readonly colunas: string[],
  ) {
    super("CSV inválido. Nenhuma URL foi importada.");
  }
}

function objeto(valor: unknown): valor is Record<string, unknown> {
  return typeof valor === "object" && valor !== null;
}

function mensagemDaResposta(status: number, detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (status === 422 && Array.isArray(detail)) {
    const mensagens = detail.flatMap((item: unknown) => {
      if (!objeto(item) || typeof item.msg !== "string") return [];
      const campo = Array.isArray(item.loc) ? item.loc.slice(1).join(".") : "";
      return [campo ? `${campo}: ${item.msg}` : item.msg];
    });
    return mensagens.join("; ") || "Dados inválidos.";
  }
  return `Erro ${status}`;
}

// Códigos internos que o servidor grava como motivo; a tela mostra só o texto.
const TEXTO_DO_MOTIVO = new Map<unknown, string>([
  [
    "erro_inesperado_no_site",
    "A coleta deste site parou por um erro inesperado.",
  ],
]);

async function req<T>(caminho: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  if (!(init?.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const r = await fetch(`/api${caminho}`, { ...init, headers });
  if (!r.ok) {
    const corpo: unknown = await r.json().catch(() => null);
    const detail = objeto(corpo) ? corpo.detail : undefined;
    throw new ErroApi(mensagemDaResposta(r.status, detail), r.status, detail);
  }
  const tipo = r.headers.get("content-type") || "";
  const texto = await r.text();
  return (
    tipo.includes("application/json")
      ? JSON.parse(texto, (_, valor) => TEXTO_DO_MOTIVO.get(valor) ?? valor)
      : texto
  ) as T;
}

async function enviarArquivoLote<T>(
  acao: "previa" | "upload",
  arquivo: File,
  colunaUrl?: string,
): Promise<T> {
  const body = new FormData();
  body.append("arquivo", arquivo);
  if (colunaUrl !== undefined) body.append("coluna_url", colunaUrl);
  try {
    return await req<T>(`/tarefas/lote/${acao}`, { method: "POST", body });
  } catch (e) {
    if (
      !(e instanceof ErroApi) ||
      e.status !== 422 ||
      !objeto(e.detail) ||
      !Array.isArray(e.detail.erros)
    )
      throw e;
    const erros = e.detail.erros.filter(
      (item: unknown): item is ErroLinhaCsv =>
        objeto(item) &&
        typeof item.linha === "number" &&
        typeof item.erro === "string",
    );
    const colunas = Array.isArray(e.detail.colunas)
      ? e.detail.colunas.filter(
          (coluna: unknown): coluna is string => typeof coluna === "string",
        )
      : [];
    throw new ErroPlanilhaCsv(erros, colunas);
  }
}

export const api = {
  status: () => req<StatusServidor>("/status", { cache: "no-store" }),
  configIa: () => req<ConfigIA>("/config/ia", { cache: "no-store" }),
  salvarConfigIa: (dados: AtualizacaoConfigIA) =>
    req<ConfigIA>("/config/ia", { method: "PUT", body: JSON.stringify(dados) }),
  fila: () => req<Fila>("/fila", { cache: "no-store" }),
  lotes: () => req<HistoricoLotesResposta>("/lotes", { cache: "no-store" }),
  ativarLote: (loteId: string) =>
    req<Lote>(`/lotes/${encodeURIComponent(loteId)}/ativar`, {
      method: "POST",
    }),
  previaLote: (arquivo: File, colunaUrl?: string) =>
    enviarArquivoLote<PreviaLote>("previa", arquivo, colunaUrl),
  enviarLote: (arquivo: File, colunaUrl?: string) =>
    enviarArquivoLote<Tarefa>("upload", arquivo, colunaUrl),
  urlExportarCsv: ({
    filtro,
    q,
    loteId,
  }: {
    filtro?: string;
    q?: string;
    loteId?: string;
  }) => {
    const params = new URLSearchParams();
    if (filtro && filtro !== "todas") params.set("filtro", filtro);
    if (q?.trim()) params.set("q", q.trim());
    if (loteId !== undefined) params.set("lote_id", loteId);
    const query = params.toString();
    return `/api/fila/exportar.csv${query ? `?${query}` : ""}`;
  },
  loja: (id: string) => req<Loja>(`/lojas/${encodeURIComponent(id)}`),
  markdown: (id: string) =>
    req<string>(`/lojas/${encodeURIComponent(id)}/markdown`),
  produtos: () => req<Produto[]>("/produtos", { cache: "no-store" }),
  fit: () => req<MatrizFit>("/fit", { cache: "no-store" }),
  listarPortfolio: (incluirArquivadas: boolean) =>
    req<Oferta[]>(
      incluirArquivadas ? "/portfolio?incluir_arquivadas=true" : "/portfolio",
      { cache: "no-store" },
    ),
  criarOferta: (oferta: NovaOferta) =>
    req<Oferta>("/portfolio", { method: "POST", body: JSON.stringify(oferta) }),
  atualizarOferta: (id: string, oferta: EdicaoOferta) =>
    req<Oferta>(`/portfolio/${encodeURIComponent(id)}`, {
      method: "PUT",
      body: JSON.stringify(oferta),
    }),
  arquivarOferta: (id: string) =>
    req<Oferta>(`/portfolio/${encodeURIComponent(id)}`, { method: "DELETE" }),
  importarPortfolioCsv: async (
    texto: string,
  ): Promise<ResultadoImportacaoPortfolio> => {
    try {
      return await req<ResultadoImportacaoPortfolio>(
        "/portfolio/importar-csv",
        {
          method: "POST",
          headers: { "Content-Type": "text/csv" },
          body: texto,
        },
      );
    } catch (e) {
      if (
        !(e instanceof ErroApi) ||
        e.status !== 422 ||
        !objeto(e.detail) ||
        !Array.isArray(e.detail.erros)
      )
        throw e;
      const erros = e.detail.erros.filter(
        (item: unknown): item is ErroLinhaCsv =>
          objeto(item) &&
          typeof item.linha === "number" &&
          typeof item.erro === "string",
      );
      throw new ErroImportacaoCsv(erros);
    }
  },
  tarefas: () => req<Tarefa[]>("/tarefas", { cache: "no-store" }),
  tarefa: (id: string) => req<Tarefa>(`/tarefas/${id}`, { cache: "no-store" }),
  consultar: (url: string) =>
    req<Tarefa>("/tarefas/consulta", {
      method: "POST",
      body: JSON.stringify({ url }),
    }),
  processarPlanilha: (arquivo?: string) =>
    req<Tarefa>("/tarefas/lote", {
      method: "POST",
      body: JSON.stringify({ arquivo }),
    }),
};

// Rótulos únicos para o app inteiro.
export const ROTULO_PROVEDOR_IA: Record<ProvedorIA, string> = {
  anthropic: "Anthropic API",
  openai: "OpenAI API",
  openrouter: "OpenRouter API",
  claude_cli: "Claude CLI local",
};
export const ROTULO_STATUS: Record<
  StatusLoja,
  { texto: string; classe: string }
> = {
  liberada: { texto: "Liberada", classe: "ok" },
  parcial: { texto: "Liberada em parte", classe: "p" },
  aguardando_verificacao: { texto: "Aguardando verificação", classe: "info" },
  revisao_humana: { texto: "Revisão humana", classe: "warn" },
  falhou: { texto: "Falhou", classe: "err" },
  duplicada: { texto: "Duplicada", classe: "neutral" },
};
export const ROTULO_DIMENSAO: Record<Dimensao, string> = {
  comercial: "Comercial",
  cs: "Customer Success",
  suporte: "Suporte",
  risco: "Risco",
};
export const ROTULO_TIPO_NEGOCIO: Record<TipoNegocio, string> = {
  ecommerce: "E-commerce",
  b2b_servicos: "B2B Serviços",
  clinica: "Clínica",
  saas: "SaaS",
  outro: "Outro",
};
export const ROTULO_PORTE: Record<Porte, string> = {
  micro: "Micro",
  pequeno: "Pequeno",
  medio: "Médio",
  grande: "Grande",
};
