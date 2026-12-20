// Um texto fixo para cada código de erro das rotas de prospecção
// (docs/engenharia/prospeccao.md, seção "Erros"). A tela nunca mostra o texto que o
// servidor devolve nem o que a pessoa digitou: o plano, a identidade e o cursor não
// voltam em mensagem nenhuma (um 422 padrão do FastAPI os repetiria).

/** Os códigos do contrato, com o status HTTP em que cada um aparece. */
export const CODIGOS_DO_SERVIDOR = {
  plano_invalido: 422,
  corpo_invalido: 422,
  cursor_invalido: 422,
  selecao_invalida: 422,
  orcamento_nao_confirmado: 422,
  prospeccao_inexistente: 404,
  selecao_ja_feita: 409,
  fonte_indisponivel: 503,
  prospeccao_indisponivel: 503,
} as const;

export type CodigoDoServidor = keyof typeof CODIGOS_DO_SERVIDOR;

/** O que só o cliente sabe: sem resposta do servidor, ou resposta fora do contrato. */
export type CodigoDoCliente = "sem_resposta" | "resposta_inesperada";

export type CodigoDeErro = CodigoDoServidor | CodigoDoCliente;

export const MENSAGENS: Record<CodigoDeErro, string> = {
  plano_invalido:
    "O servidor recusou o plano. Volte ao formulário, revise os filtros e tente de novo.",
  corpo_invalido:
    "O servidor não entendeu o pedido desta tela. Recarregue a página e tente de novo.",
  cursor_invalido:
    "Esta página da prévia não vale mais. Volte à primeira página da prévia.",
  selecao_invalida:
    "A seleção não é válida: escolha de 1 a 10.000 candidatos da prévia, sem repetir e sem ambíguos.",
  orcamento_nao_confirmado:
    "O orçamento não foi confirmado ou não confere com o do plano. Confirme o orçamento de novo.",
  prospeccao_inexistente:
    "Esta prospecção não existe neste Workspace. Comece uma nova prospecção.",
  selecao_ja_feita:
    "Esta prospecção já foi selecionada de outro modo ou com outros candidatos. A seleção que já existe não muda.",
  fonte_indisponivel:
    "A fonte de candidatos não abriu, por exemplo porque nenhum catálogo foi publicado. Nada foi criado.",
  prospeccao_indisponivel:
    "A prospecção não está ligada nesta instância do app. Quem cuida do servidor precisa informar o catálogo (opção --catalogo ou variável SIFT_CATALOGO_RAIZ).",
  sem_resposta:
    "Não foi possível falar com o servidor. Confira a conexão e tente de novo.",
  resposta_inesperada:
    "O servidor respondeu de um jeito que esta tela não conhece. Tente de novo mais tarde.",
};

export const ehCodigoDoServidor = (valor: unknown): valor is CodigoDoServidor =>
  typeof valor === "string" && Object.hasOwn(CODIGOS_DO_SERVIDOR, valor);
