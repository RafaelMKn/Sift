// Contrato de `/api/empresas/{id}/dossie` (docs/engenharia/base-de-empresas.md), conferido
// na leitura aqui e contra docs/api/openapi.json em `contrato.test.ts`.
import { pedir } from "./fonte";
import { inteiro, lista, logico, objeto, ouNulo, texto } from "./leitores";

export interface EvidenciaDoDossie {
  evidence_id: string;
  /** Nulos quando a fonte é restrita. */
  trecho: string | null;
  endereco: string | null;
  coletada_em: string;
  restrita: boolean;
  sustenta: boolean;
  /** Uma coleta mais nova da mesma página tomou o lugar desta prova. */
  substituida: boolean;
  contato_bloqueado: boolean;
}

export interface Afirmacao {
  claim_id: string;
  establishment_id: string | null;
  campo: string;
  grupo: string;
  estado: string;
  natureza: string;
  valor: string | null;
  corrigido: boolean;
  evidencias: EvidenciaDoDossie[];
  contato_bloqueado: boolean;
}

export interface Fato {
  claim_id: string;
  campo: string;
  valor: string | null;
  contraindica: boolean;
  corrigido_depois: boolean;
  contato_bloqueado: boolean;
}

export interface Edicao {
  autor: string;
  motivo: string;
  em: string;
  texto: string;
}

export interface Briefing {
  versao: number;
  criado_em: string;
  fatos: Fato[];
  hipoteses: string[];
  perguntas: string[];
  edicoes: Edicao[];
}

export interface Contraindicacao {
  descricao: string;
  claim_ids: string[];
}

export interface CriterioDoDossie {
  posicao: number;
  criterio: string;
  situacao: string;
  evidencia: EvidenciaDoDossie | null;
}

export interface Analise {
  oportunidade_id: string;
  criada_em: string;
  estado: string;
  motivos: string[];
  fit_estado: string;
  fit_nota: number | null;
  fit_evidencias: EvidenciaDoDossie[];
  fit_criterios: CriterioDoDossie[];
  condicoes: string[];
  contraindicacoes: Contraindicacao[];
  briefing: Briefing;
}

export interface OfertaDoDossie {
  oferta_id: string;
  nome: string | null;
  establishment_id: string | null;
  /** Na ordem de gravação; a última é a vigente. */
  analises: Analise[];
}

export interface Evento {
  investigacao: number;
  quando: string;
  evento: string;
  motivo: string | null;
}

export interface Gate {
  gate: string;
  resultado: string;
  codigo: string;
  acao: string | null;
}

export interface GatesDaOferta {
  oferta_id: string;
  nome: string | null;
  establishment_id: string | null;
  estado: string;
  motivos_de_stale: string[];
  gates: Gate[];
  /** Há um bloqueio agora; os gates seguem como foram gravados. */
  bloqueio_ativo: boolean;
}

export interface DescarteDaInvestigacao {
  decisao: string;
  codigo: string;
  quantidade: number;
}

export interface InvestigacaoDoDossie {
  /** Ordem nesta empresa; 1 é a mais antiga. */
  numero: number;
  investigation_run_id: string;
  /** A que o Atualizar aceita; nulo quando não há o que atualizar. */
  original_id: string | null;
  prospecting_run_id: string | null;
  tipo: string;
  estado: string;
  data: string | null;
  descartes: DescarteDaInvestigacao[];
}

export interface CoberturaDoGrupo {
  grupo: string;
  cobertos: number | null;
  aplicaveis: number | null;
}

export interface CoberturaDoAlvo {
  establishment_id: string | null;
  /** Nulo quando não foi gravado: a cobertura fica indisponível. */
  tipo_negocio: string | null;
  grupos: CoberturaDoGrupo[];
}

export interface Dossie {
  edicao_habilitada: boolean;
  afirmacoes: Afirmacao[];
  ofertas: OfertaDoDossie[];
  linha_do_tempo: Evento[];
  /** As mais novas primeiro, com corte; o total conta todas. */
  investigacoes: InvestigacaoDoDossie[];
  investigacoes_total: number;
  /** Nulos quando a qualificação não está ligada. */
  gates: GatesDaOferta[] | null;
  cobertura: CoberturaDoAlvo[] | null;
}

export interface PedidoDeEdicao {
  autor: string;
  motivo: string;
  texto: string;
}

const textos = lista(texto);

const evidencia = objeto<EvidenciaDoDossie>({
  evidence_id: texto,
  trecho: ouNulo(texto),
  endereco: ouNulo(texto),
  coletada_em: texto,
  restrita: logico,
  sustenta: logico,
  substituida: logico,
  contato_bloqueado: logico,
});

const afirmacao = objeto<Afirmacao>({
  claim_id: texto,
  establishment_id: ouNulo(texto),
  campo: texto,
  grupo: texto,
  estado: texto,
  natureza: texto,
  valor: ouNulo(texto),
  corrigido: logico,
  evidencias: lista(evidencia),
  contato_bloqueado: logico,
});

const fato = objeto<Fato>({
  claim_id: texto,
  campo: texto,
  valor: ouNulo(texto),
  contraindica: logico,
  corrigido_depois: logico,
  contato_bloqueado: logico,
});

const edicao = objeto<Edicao>({
  autor: texto,
  motivo: texto,
  em: texto,
  texto,
});

const briefing = objeto<Briefing>({
  versao: inteiro,
  criado_em: texto,
  fatos: lista(fato),
  hipoteses: textos,
  perguntas: textos,
  edicoes: lista(edicao),
});

const contraindicacao = objeto<Contraindicacao>({
  descricao: texto,
  claim_ids: textos,
});

const criterio = objeto<CriterioDoDossie>({
  posicao: inteiro,
  criterio: texto,
  situacao: texto,
  evidencia: ouNulo(evidencia),
});

const analise = objeto<Analise>({
  oportunidade_id: texto,
  criada_em: texto,
  estado: texto,
  motivos: textos,
  fit_estado: texto,
  fit_nota: ouNulo(inteiro),
  fit_evidencias: lista(evidencia),
  fit_criterios: lista(criterio),
  condicoes: textos,
  contraindicacoes: lista(contraindicacao),
  briefing,
});

const oferta = objeto<OfertaDoDossie>({
  oferta_id: texto,
  nome: ouNulo(texto),
  establishment_id: ouNulo(texto),
  analises: lista(analise),
});

const evento = objeto<Evento>({
  investigacao: inteiro,
  quando: texto,
  evento: texto,
  motivo: ouNulo(texto),
});

const gate = objeto<Gate>({
  gate: texto,
  resultado: texto,
  codigo: texto,
  acao: ouNulo(texto),
});

const gatesDaOferta = objeto<GatesDaOferta>({
  oferta_id: texto,
  nome: ouNulo(texto),
  establishment_id: ouNulo(texto),
  estado: texto,
  motivos_de_stale: textos,
  gates: lista(gate),
  bloqueio_ativo: logico,
});

const descarte = objeto<DescarteDaInvestigacao>({
  decisao: texto,
  codigo: texto,
  quantidade: inteiro,
});

const investigacao = objeto<InvestigacaoDoDossie>({
  numero: inteiro,
  investigation_run_id: texto,
  original_id: ouNulo(texto),
  prospecting_run_id: ouNulo(texto),
  tipo: texto,
  estado: texto,
  data: ouNulo(texto),
  descartes: lista(descarte),
});

const grupoDaCobertura = objeto<CoberturaDoGrupo>({
  grupo: texto,
  cobertos: ouNulo(inteiro),
  aplicaveis: ouNulo(inteiro),
});

const coberturaDoAlvo = objeto<CoberturaDoAlvo>({
  establishment_id: ouNulo(texto),
  tipo_negocio: ouNulo(texto),
  grupos: lista(grupoDaCobertura),
});

export const lerDossie = objeto<Dossie>({
  edicao_habilitada: logico,
  afirmacoes: lista(afirmacao),
  ofertas: lista(oferta),
  linha_do_tempo: lista(evento),
  investigacoes: lista(investigacao),
  investigacoes_total: inteiro,
  gates: ouNulo(lista(gatesDaOferta)),
  cobertura: ouNulo(lista(coberturaDoAlvo)),
});

export const CAMPOS_DO_DOSSIE: Record<string, string[]> = {
  AfirmacaoDoDossie: afirmacao.campos,
  AnaliseDoDossie: analise.campos,
  BriefingDoDossie: briefing.campos,
  CoberturaDoAlvo: coberturaDoAlvo.campos,
  CoberturaDoGrupo: grupoDaCobertura.campos,
  ContraindicacaoDoDossie: contraindicacao.campos,
  CriterioDoDossie: criterio.campos,
  DescarteDaInvestigacao: descarte.campos,
  Dossie: lerDossie.campos,
  EdicaoDeBriefing: edicao.campos,
  EventoDoDossie: evento.campos,
  EvidenciaDoDossie: evidencia.campos,
  FatoDoBriefing: fato.campos,
  GateDoDossie: gate.campos,
  GatesDaOferta: gatesDaOferta.campos,
  InvestigacaoDoDossie: investigacao.campos,
  OfertaDoDossie: oferta.campos,
};

const empresa = (id: string) => `/${encodeURIComponent(id)}`;

export const carregarDossie = (id: string) =>
  pedir(`${empresa(id)}/dossie`, lerDossie);

export const editarBriefing = (
  id: string,
  oportunidade: string,
  pedido: PedidoDeEdicao,
) =>
  pedir(
    `${empresa(id)}/oportunidades/${encodeURIComponent(oportunidade)}/briefing`,
    lerDossie,
    pedido,
  );
