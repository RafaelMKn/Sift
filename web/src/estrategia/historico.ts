// Contrato das rotas da issue 543 (histórico e teste) e da issue 544 (proposta).
import { chamar, comoJson } from "./fonte";

export interface OfertaDoHistorico {
  /** `null`: linhas sem oferta informada. */
  oferta: string | null;
  ganhos: number;
  perdidos: number;
  aviso: string | null;
}
export interface Descarte {
  codigo: string;
  quantidade: number;
  /** Até 50 números de linha. */
  linhas: number[];
}
export interface Historico {
  id: string;
  criado_em: string;
  total: number;
  aceitos: number;
  ofertas: OfertaDoHistorico[];
  descartes: Descarte[];
}
export interface Parametros {
  versao: string;
  hipotese: boolean;
  minimo_amostra: number;
  topo: number;
  maximo_de_linhas: number;
  limite_de_tokens: number;
}
export interface LeituraDoHistorico {
  historico: Historico | null;
  parametros: Parametros;
  catalogo_ligado: boolean;
  ia_configurada: boolean;
}

export interface Contagem {
  presentes: number;
  ausentes: number;
  sem_dado: number;
}
export interface CriterioContado {
  criterio: string;
  aviso: string | null;
  ganhos: Contagem;
  perdidos: Contagem;
}
export interface EmpresaDaAmostra {
  linha: number;
  resultado: "ganho" | "perdido";
  referencia: string;
  /** A página da empresa; `null` quando ela não está na base. */
  company_id: string | null;
}
export type Papel = "obrigatorio" | "impeditivo" | "opcional";
export interface CriterioProposto {
  criterio: string;
  /** `null`: sem apoio suficiente para um papel. */
  papel: Papel | null;
  justificativa: string | null;
  aviso: string | null;
  ganhos: Contagem & { linhas: number[] };
  perdidos: Contagem & { linhas: number[] };
}
export interface Desfecho {
  total: number;
  passam: number;
  barrados: number;
  sem_dado: number;
}
/** As regras de um cliente ideal aplicadas juntas às vendas do histórico. */
export interface RegrasNoHistorico {
  aviso: string | null;
  ganhos: Desfecho;
  perdidos: Desfecho;
}
export interface PropostaFeita {
  criado_em: string;
  modelo: string;
  parametros_versao: string;
  criterios: CriterioProposto[];
  /** Os obrigatórios e os impeditivos da proposta, calculados na hora. */
  teste: RegrasNoHistorico;
}
export interface Proposta {
  historico_id: string;
  oferta: string | null;
  ia_configurada: boolean;
  limite_de_tokens: number;
  ganhos: number;
  perdidos: number;
  aviso: string | null;
  contagens: CriterioContado[];
  candidatos_omitidos: number;
  empresas: EmpresaDaAmostra[];
  ultima: PropostaFeita | null;
}
export interface PropostaPedida extends Proposta {
  tentativa: {
    codigo: string;
    tentativas: number;
    tokens_reservados: number;
  };
}

export interface GrupoNoTeste extends Desfecho {
  com_posicao: number | null;
  no_topo: number | null;
}
export interface TesteNoHistorico extends RegrasNoHistorico {
  historico_id: string;
  oferta: string | null;
  icp_versao: number;
  parametros_versao: string;
  versao_catalogo: string | number | null;
  ranking: { id: string; criado_em: string; pesos_versao: number } | null;
  motivo_sem_ranking: string | null;
  topo: number;
  ganhos: GrupoNoTeste;
  perdidos: GrupoNoTeste;
}

const BASE = "/api/icp/historico";

/** O endereço com os parâmetros preenchidos; `null` fica de fora. */
function endereco(caminho: string, parametros: Record<string, string | null>) {
  const busca = new URLSearchParams();
  for (const [nome, valor] of Object.entries(parametros))
    if (valor !== null) busca.set(nome, valor);
  const texto = busca.toString();
  return `${BASE}${caminho}${texto ? `?${texto}` : ""}`;
}

export const lerHistorico = () => chamar<LeituraDoHistorico>(BASE);
// O arquivo vai como está no corpo: a codificação quem lê é o servidor.
export const enviarPlanilha = (arquivo: Blob, substitui: string | null) =>
  chamar<LeituraDoHistorico & { historico: Historico }>(
    endereco("", { substitui }),
    {
      method: "POST",
      headers: { "Content-Type": "text/csv" },
      body: arquivo,
    },
  );
export const removerHistorico = (id: string) =>
  chamar<void>(`${BASE}/${encodeURIComponent(id)}`, { method: "DELETE" });
export const lerProposta = (oferta: string | null) =>
  chamar<Proposta>(endereco("/proposta", { oferta }));
export const pedirProposta = (oferta: string | null, limite: number) =>
  chamar<PropostaPedida>(
    `${BASE}/proposta`,
    comoJson({ oferta, limite_de_tokens: limite }),
  );
export const testarVersao = (versao: number, oferta: string | null) =>
  chamar<TesteNoHistorico>(
    endereco("/teste", { versao: String(versao), oferta }),
  );
