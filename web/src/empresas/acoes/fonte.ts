// Os pedidos de Atualizar e Reanalisar (issue 492). O texto do servidor nunca aparece:
// cada código de erro tem uma frase fixa.
import { rotaDaEmpresa } from "../../execucoes/investigacao";
import { criarFonteDaInvestigacao } from "../../prospeccao/investigacao/http";
import type { LimitesDaInvestigacao } from "../../prospeccao/investigacao/tipos";
import { criarPedir, objeto } from "../../prospeccao/pedir";

const FRASES = {
  investigacao_inexistente:
    "Esta investigação não existe mais. Recarregue a página.",
  prospeccao_inexistente: "Esta prospecção não existe neste Workspace.",
  conflito_atualizacao:
    "Não dá para atualizar agora: a investigação não terminou, está sem site válido ou há outra atualização aberta com outros limites.",
  orcamento_invalido:
    "O limite não foi aceito. Recarregue a página e confira de novo.",
  corpo_invalido:
    "O pedido não foi aceito. Recarregue a página e tente de novo.",
  investigacao_indisponivel:
    "A investigação não está disponível nesta instalação.",
  sem_resposta:
    "Não sabemos se o pedido chegou. Pode confirmar de novo: enquanto estiver aberto, não duplica.",
  resposta_inesperada:
    "O servidor respondeu de um jeito que esta tela não conhece.",
} as const;

type Codigo = keyof typeof FRASES;

const ehCodigo = (valor: unknown): valor is Codigo =>
  typeof valor === "string" && Object.hasOwn(FRASES, valor);

/**
 * Os erros e o pedido de uma ação. Diante de uma resposta que a tela não reconhece,
 * cada uma diz onde conferir antes de pedir de novo (issue 537).
 */
function daAcao(ondeConferir: string) {
  const falha = (codigo: Codigo) =>
    new Error(
      codigo === "resposta_inesperada"
        ? `${FRASES[codigo]} ${ondeConferir}`
        : FRASES[codigo],
    );
  const pedir = criarPedir("/api/prospeccoes", {
    doServidor: (codigo) =>
      falha(ehCodigo(codigo) ? codigo : "resposta_inesperada"),
    doCliente: falha,
  });
  return { falha, pedir };
}

const atualizacao = daAcao("Confira a linha do tempo antes de pedir de novo.");
// A reanálise não aparece na linha do tempo: quem a mostra é a data da análise.
const reanalise = daAcao(
  "Recarregue a página e veja a data da análise antes de pedir de novo.",
);

const rota = (id: string) => `/${encodeURIComponent(id)}`;

/** A sugestão de limite da prospecção e se a leitura de sites está ligada. */
export const lerLimite = (prospeccao: string) =>
  criarFonteDaInvestigacao().lerOrcamento(prospeccao);

export interface Feito {
  mensagem: string;
  /** A tela em que se acompanha o pedido, quando há uma. */
  acompanhar: string | null;
}

export async function pedirAtualizacao(
  prospeccao: string,
  original: string,
  limites: LimitesDaInvestigacao,
): Promise<Feito> {
  const corpo = await atualizacao.pedir(
    "POST",
    `${rota(prospeccao)}/atualizacao`,
    [200, 201],
    { investigation_run_id: original, confirmacao_orcamento: limites },
  );
  if (!objeto(corpo) || typeof corpo.investigation_run_id !== "string")
    throw atualizacao.falha("resposta_inesperada");
  return {
    mensagem:
      corpo.criada === false
        ? "Já há uma atualização aberta com estes limites."
        : "Atualização pedida.",
    acompanhar: rotaDaEmpresa(prospeccao, corpo.investigation_run_id),
  };
}

export async function pedirReanalise(
  prospeccao: string,
  tokens: number,
): Promise<Feito> {
  const corpo = await reanalise.pedir(
    "POST",
    `${rota(prospeccao)}/reanalise`,
    [200, 201],
    { confirmacao_orcamento: { tokens } },
  );
  if (!objeto(corpo) || !Array.isArray(corpo.execucoes))
    throw reanalise.falha("resposta_inesperada");
  let mensagem = "Reanálise pedida.";
  if (corpo.execucoes.length === 0) mensagem = "Nada a reanalisar.";
  else if (corpo.criada === false) mensagem = "Já em andamento.";
  return { mensagem, acompanhar: null };
}
