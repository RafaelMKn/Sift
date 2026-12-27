// Textos do dossiê. Código que a tela não conhece aparece como veio.

export const GRUPOS: readonly [id: string, titulo: string][] = [
  ["presenca_institucional", "Presença"],
  ["maturidade_atendimento", "Atendimento"],
  ["cadastro_canais", "Cadastro e canais"],
  ["porte", "Porte"],
  ["maturidade_digital", "Maturidade digital"],
  ["outros", "Outras afirmações"],
];

/** Cada estado tem rótulo e frase próprios; `observado` e `estimado` não precisam de frase. */
export const ESTADOS_DA_AFIRMACAO: Record<
  string,
  { texto: string; classe: string; frase?: string }
> = {
  observado: { texto: "Observado", classe: "ok" },
  estimado: { texto: "Estimado", classe: "neutral" },
  desconhecido: {
    texto: "Sem evidência",
    classe: "neutral",
    frase: "Nenhuma evidência sustenta esta afirmação.",
  },
  restrito: {
    texto: "Restrito",
    classe: "neutral",
    frase:
      "O valor fica oculto porque a fonte é restrita ou para proteger dados pessoais.",
  },
  conflitante: {
    texto: "Conflitante",
    classe: "err",
    frase: "As fontes dizem coisas diferentes: confira antes de usar.",
  },
  desatualizado: {
    texto: "Desatualizado",
    classe: "warn",
    frase: "A coleta passou do prazo de validade.",
  },
};

const rotular = (tabela: Record<string, string>) => (codigo: string) =>
  tabela[codigo] ?? codigo;

export const rotuloDaNatureza = rotular({
  fato: "Fato",
  relato_de_terceiro: "Relato de terceiro",
  hipotese: "Hipótese",
});

export const rotuloDaOportunidade = rotular({
  fundamentada: "Fundamentada",
  pendente: "Pendente",
  contraindicada: "Contraindicada",
});

export const rotuloDoMotivo = rotular({
  completa: "Análise completa",
  contraindicacao_sustentada: "Há contraindicação sustentada por evidência",
  fit_proibido: "A oferta não permite calcular o Fit",
  fit_nulo: "Fit sem resultado",
  sem_sinal: "Nenhum sinal encontrado",
  sem_hipotese: "Sem hipótese",
  sem_pergunta: "Sem pergunta",
});

export const rotuloDoFit = rotular({
  pontuado: "Pontuado",
  sem_dados: "Sem dados",
  proibido: "Proibido",
  revisao: "Em revisão",
});

export const rotuloDoEvento = rotular({
  execucao_criada: "Investigação criada",
  execucao_iniciada: "Investigação iniciada",
  execucao_pausa_pedida: "Pausa pedida",
  execucao_pausada: "Investigação pausada",
  execucao_cancelamento_pedido: "Cancelamento pedido",
  execucao_cancelada: "Investigação cancelada",
  execucao_retomada: "Investigação retomada",
  execucao_concluida: "Investigação concluída",
  execucao_falhou: "Investigação falhou",
  item_concluido: "Etapa concluída",
  item_falhou: "Etapa falhou",
  item_cancelado: "Etapa cancelada",
  orquestracao_parada: "Investigação parada",
});

/** O código do campo (`canal_de_atendimento`) lido como texto. */
export function rotuloDoCampo(campo: string): string {
  const texto = campo.replaceAll("_", " ");
  return texto.charAt(0).toUpperCase() + texto.slice(1);
}
