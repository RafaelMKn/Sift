// Os textos da análise, para quem vende (issue 512). Cada código fixo do contrato tem a sua frase;
// o que a tela não conhece tem uma frase neutra, e nenhum código aparece.
import type { Analise, SituacaoDaAnalise } from "./analise";
import { FRASE_DESCONHECIDA } from "./investigacaoFrases";
import { ESTADO_DESCONHECIDO, type EstadoMonitorado } from "./tipos";

/** A entrada do código, ou `padrao`. `hasOwn` para um código como "toString" não virar texto. */
const daTabela = <T>(
  tabela: Record<string, T>,
  codigo: string,
  padrao: T,
): T => (Object.hasOwn(tabela, codigo) ? (tabela[codigo] as T) : padrao);

const PASSOS: Record<string, string> = {
  preparar_analise: "Preparar a análise",
  registrar_cadastro: "Consultar o cadastro da empresa",
  registrar_claims: "Registrar o que uma página afirma",
  avaliar_cobertura: "Conferir o que falta saber",
  avaliar_fit: "Calcular o Fit",
  montar_oportunidade: "Montar a oportunidade",
  qualificar: "Conferir o perfil de cliente ideal",
  ordenar: "Definir a prioridade",
};
export const nomeDoPasso = (passo: string): string =>
  daTabela(PASSOS, passo, "Um passo que esta tela não reconhece");

const DESFECHOS: Record<string, string> = {
  concluido: "feito",
  falhou: "falhou",
};
export const desfechoDoPasso = (estado: string): string =>
  daTabela(DESFECHOS, estado, "situação não reconhecida");

const CODIGOS_DE_PASSO: Record<string, string> = {
  preparar_analise_falhou: "Não foi possível preparar a análise.",
  registrar_cadastro_falhou:
    "Não foi possível consultar o cadastro. A análise segue sem ele.",
  registrar_claims_falhou:
    "Não foi possível anotar uma página. A análise segue sem ela.",
  avaliar_cobertura_falhou:
    "Não foi possível conferir o que falta saber. A análise segue sem esse resumo.",
  avaliar_fit_falhou:
    "Não foi possível calcular o Fit. A análise segue sem a nota.",
  montar_oportunidade_falhou: "Não foi possível montar a oportunidade.",
  qualificar_falhou: "Não foi possível comparar com o perfil de cliente ideal.",
  ordenar_falhou: "Não foi possível ordenar as oportunidades.",
  conteudo_vencido:
    "O conteúdo da página foi descartado por prazo. Analisar de novo pede uma nova leitura do site.",
  conteudo_ausente: "O conteúdo da página não está mais guardado.",
  conteudo_ilegivel: "Não foi possível ler o conteúdo guardado da página.",
  conteudo_alterado:
    "O conteúdo guardado da página mudou e não pode ser usado.",
  outro_cnpj: "O site mostra outro CNPJ.",
  cnpj_sem_vinculo:
    "O site mostra um CNPJ que não foi possível ligar a esta empresa.",
};
export const fraseDoCodigo = (codigo: string): string =>
  daTabela(CODIGOS_DE_PASSO, codigo, FRASE_DESCONHECIDA);

const SITE: Record<string, string> = {
  confirmada: "O site mostra o CNPJ desta empresa.",
  sem_cnpj:
    "O site não mostra CNPJ. As informações dele não confirmam a identidade da empresa.",
  varias_unidades: "O site mostra CNPJs de mais de uma unidade desta empresa.",
  divergente:
    "O site mostra um CNPJ que não foi possível ligar a esta empresa.",
};
export const fraseDoSite = (situacao: string): string =>
  daTabela(SITE, situacao, FRASE_DESCONHECIDA);

const ALVO: Record<string, string> = {
  ambiguo:
    "Há mais de uma empresa que pode ser esta, e o Sift não escolhe sozinho. Por isso não há oportunidade.",
};
/** Alvo resolvido é o caso normal: não precisa de texto. */
export const fraseDoAlvo = (situacao: string): string | null =>
  situacao === "resolvido"
    ? null
    : daTabela(ALVO, situacao, FRASE_DESCONHECIDA);

interface Rotulo {
  texto: string;
  classe: string;
}
const ESTADOS_DA_OFERTA: Record<string, Rotulo> = {
  fundamentada: { texto: "Fundamentada", classe: "ok" },
  pendente: { texto: "Pendente", classe: "warn" },
  contraindicada: { texto: "Contraindicada", classe: "warn" },
};
export const rotuloDaOferta = (estado: string): Rotulo =>
  daTabela(ESTADOS_DA_OFERTA, estado, {
    texto: "Situação não reconhecida",
    classe: "neutral",
  });

const MOTIVOS: Record<string, string> = {
  completa: "Análise completa.",
  contraindicacao_sustentada:
    "O site mostra um motivo concreto para não oferecer isto a esta empresa.",
  fit_proibido:
    "O site mostra uma venda que não é permitida, então esta oferta não se aplica a esta empresa.",
  fit_nulo:
    "Não deu para calcular o Fit (o quanto a oferta combina com a empresa).",
  sem_sinal: "Nenhum sinal foi encontrado nas fontes desta empresa.",
  sem_hipotese: "Falta uma hipótese de como a oferta ajudaria.",
  sem_pergunta:
    "Falta uma pergunta para confirmar a necessidade com a empresa.",
};
export const fraseDoMotivo = (motivo: string): string =>
  daTabela(MOTIVOS, motivo, FRASE_DESCONHECIDA);

/** O que a IA fez numa oferta: a avaliação do Fit ou a proposta. */
const DA_IA: Record<string, string> = {
  ia_nao_configurada: "A IA não está configurada neste servidor.",
  sem_orcamento_de_tokens: "O limite confirmado de tokens de IA acabou.",
  fit_abaixo_do_minimo:
    "O Fit não chegou ao mínimo para pedir uma proposta à IA.",
  sem_pagina: "Não havia texto do site para a IA ler.",
  pagina_de_erro: "A página lida era uma página de erro.",
  sem_trecho_valido: "Não há um trecho válido do site para sustentar o Fit.",
  sem_dados: "O site não tinha informação suficiente para avaliar o Fit.",
  avaliado: "O Fit foi avaliado.",
  proposta: "A IA fez uma proposta.",
  sem_sinal: "Sem sinal citável, a IA não foi consultada para a proposta.",
  sem_proposta: "A IA não devolveu proposta.",
  provedor_sem_teto:
    "O provedor de IA não permite limitar o gasto, então não foi consultado.",
  limite_de_tokens: "O pedido ficou grande demais para o limite da IA.",
  criterios_demais:
    "O portfólio tem produtos ou critérios demais para uma análise. Arquive produtos ou reduza critérios.",
  prazo_esgotado: "A IA demorou demais para responder.",
  falha_do_provedor: "O serviço de IA falhou.",
  resposta_invalida: "A IA respondeu fora do formato esperado.",
  citacao_fora_da_entrada:
    "A IA citou algo que não estava no que recebeu, e a resposta foi descartada.",
  texto_recusado:
    "O texto da IA foi recusado (por exemplo, por copiar um contato).",
};
export const fraseDaIa = (codigo: string): string =>
  daTabela(DA_IA, codigo, FRASE_DESCONHECIDA);

const DA_ANALISE: Record<EstadoMonitorado, string> = {
  na_fila: "A análise está na fila. Começa sozinha.",
  rodando: "Análise em andamento.",
  pausando: "A análise está pausando.",
  pausada: "A análise está pausada.",
  cancelando: "A análise está sendo cancelada.",
  cancelada: "A análise foi cancelada.",
  concluida: "Análise concluída.",
  falhou: "A análise falhou.",
  desconhecido: "Situação da análise não reconhecida.",
};

const SEM_ANALISE: Record<
  Exclude<SituacaoDaAnalise, "em_andamento" | "encerrada">,
  string
> = {
  antes_do_fim: "A análise começa quando a investigação terminar.",
  sem_conclusao: "Sem análise: só uma investigação concluída é analisada.",
  aguardando:
    "A investigação terminou. Esperando a análise começar; pode demorar quando há outras na fila.",
  leitura_desligada:
    "Sem análise: a leitura de sites está desligada neste servidor.",
  nao_apareceu:
    "A análise ainda não apareceu. A tela parou de conferir sozinha.",
};

/**
 * A frase que o leitor de tela anuncia: a situação da análise e, enquanto ela anda, o último passo
 * encerrado (o servidor não informa o passo que ainda está rodando).
 */
export function resumoDaAnalise(
  situacao: SituacaoDaAnalise,
  analise: Analise | null,
): string {
  if (situacao !== "em_andamento" && situacao !== "encerrada")
    return SEM_ANALISE[situacao];
  const frase = DA_ANALISE[analise?.estado ?? ESTADO_DESCONHECIDO];
  const ultimo = analise?.passos.at(-1);
  if (situacao === "encerrada" || ultimo === undefined) return frase;
  return `${frase} Último passo: ${nomeDoPasso(ultimo.passo)} (${desfechoDoPasso(ultimo.estado)}).`;
}
