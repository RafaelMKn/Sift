// Uma frase fixa para cada código de erro da investigação (contrato da #325, "Erros"). A tela
// não mostra o texto do servidor, nem o código, nem o site que a pessoa digitou.

/** Os códigos do contrato, com o status HTTP em que cada um aparece. */
export const CODIGOS_DA_INVESTIGACAO = {
  prospeccao_inexistente: 404,
  prospeccao_nao_selecionada: 409,
  orcamento_ja_confirmado: 409,
  investigacao_ja_iniciada: 409,
  orcamento_invalido: 422,
  site_invalido: 422,
  candidato_nao_selecionado: 422,
  investigacao_indisponivel: 503,
} as const;

export type CodigoDaInvestigacao =
  | keyof typeof CODIGOS_DA_INVESTIGACAO
  | "sem_resposta"
  | "resposta_inesperada";

export const FRASES_DE_ERRO: Record<CodigoDaInvestigacao, string> = {
  prospeccao_inexistente:
    "Esta prospecção não existe neste Workspace. Comece uma nova prospecção.",
  prospeccao_nao_selecionada:
    "As empresas desta prospecção ainda não foram escolhidas. Escolha as empresas antes de começar a investigação.",
  orcamento_ja_confirmado:
    "O limite desta prospecção já foi confirmado com outros números e não muda mais. Nenhum site foi salvo.",
  investigacao_ja_iniciada:
    "A investigação de uma das empresas já começou, e o site dela não pode mais mudar. Nenhum site foi salvo.",
  orcamento_invalido:
    "O limite não foi aceito. Confira os números e tente de novo.",
  site_invalido:
    "Um dos sites não foi aceito. Confira se cada um tem o endereço completo, sem https:// e sem barra.",
  candidato_nao_selecionado:
    "Há um site para uma empresa que não foi escolhida nesta prospecção. Recarregue a página e tente de novo.",
  investigacao_indisponivel:
    "A investigação não está disponível nesta instalação.",
  sem_resposta:
    "Não foi possível falar com o servidor. Confira a conexão e tente de novo.",
  resposta_inesperada:
    "O servidor respondeu de um jeito que esta tela não conhece. Tente de novo mais tarde.",
};

export class ErroDaInvestigacao extends Error {
  readonly codigo: CodigoDaInvestigacao;
  constructor(codigo: CodigoDaInvestigacao) {
    super(FRASES_DE_ERRO[codigo]);
    this.name = "ErroDaInvestigacao";
    this.codigo = codigo;
  }
}

export const ehCodigoDaInvestigacao = (
  valor: unknown,
): valor is keyof typeof CODIGOS_DA_INVESTIGACAO =>
  typeof valor === "string" && Object.hasOwn(CODIGOS_DA_INVESTIGACAO, valor);
