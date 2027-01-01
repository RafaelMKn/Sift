// Textos dos gates e da cobertura. Código que a tela não conhece vira texto neutro.

export const NOMES_DOS_GATES: Record<string, string> = {
  identidade: "Identidade",
  cadastro_ativo: "Cadastro ativo",
  icp: "Perfil de cliente ideal (ICP)",
  fit: "Fit com a oferta",
  oportunidade: "Oportunidade",
  contato: "Contato",
  abordagem: "Abordagem",
  bloqueios: "Bloqueios",
};

const RESULTADOS: Record<string, { texto: string; classe: string }> = {
  passou: { texto: "Passou", classe: "ok" },
  falhou: { texto: "Falhou", classe: "err" },
  bloqueado: { texto: "Bloqueado", classe: "err" },
  pendente: { texto: "Pendente", classe: "warn" },
  sem_dado: { texto: "Sem dado", classe: "neutral" },
};

/** `desconhecido` separa quem não tem dado nenhum de quem ainda espera conferência. */
export function resultadoDoGate(resultado: string, codigo: string) {
  const chave =
    resultado !== "desconhecido"
      ? resultado
      : codigo === "sem_dado"
        ? "sem_dado"
        : "pendente";
  return (
    RESULTADOS[chave] ?? {
      texto: "Situação não reconhecida",
      classe: "neutral",
    }
  );
}

const MOTIVOS: Record<string, string> = {
  atendido: "O requisito foi atendido.",
  nao_atendido: "O requisito não foi atendido.",
  sem_dado: "Falta a informação para avaliar.",
  sem_referencia: "Falta uma prova que sustente a informação.",
  bloqueado: "Há um bloqueio ativo.",
  fit_nulo: "O Fit ficou sem resultado.",
  fit_abaixo_do_limiar: "A nota do Fit está abaixo da nota mínima em uso.",
  criterio_impeditivo: "Um critério impeditivo do ICP se aplica.",
  criterio_nao_atendido: "Um critério obrigatório do ICP não foi atendido.",
  criterio_sem_avaliacao: "Um critério do ICP ainda não pôde ser avaliado.",
};

export const motivoDoGate = (codigo: string) =>
  MOTIVOS[codigo] ?? "Motivo que esta tela ainda não reconhece.";

const ACOES: Record<string, string> = {
  informar_site: "informar o site da empresa",
  atualizar: "atualizar as fontes da empresa",
  ativar_icp: "ativar um perfil de cliente ideal (ICP)",
};

export const acaoDoGate = (acao: string) =>
  ACOES[acao] ?? "uma ação que esta tela ainda não reconhece";

const ESTADOS: Record<string, string> = {
  actionable: "Pronta para abordagem",
  pending: "Pendente",
  ineligible: "Não elegível",
  blocked: "Bloqueada",
  stale: "Desatualizada",
};

export const estadoDaQualificacao = (estado: string) =>
  ESTADOS[estado] ?? "Situação não reconhecida";

const STALE: Record<string, string> = {
  icp_mudou: "o ICP mudou",
  politica_mudou: "a política mudou",
  referencia_mudou: "uma prova mudou",
  vencida: "a validade passou",
};

export const motivoDeDesatualizacao = (motivo: string) =>
  STALE[motivo] ?? "motivo não reconhecido";

const TIPOS: Record<string, string> = {
  ecommerce: "E-commerce",
  b2b_servicos: "Serviços B2B",
  clinica: "Clínica",
  saas: "SaaS",
  outro: "Outro",
};

export const rotuloDoTipoDeNegocio = (tipo: string) =>
  TIPOS[tipo] ?? "Tipo não reconhecido";
