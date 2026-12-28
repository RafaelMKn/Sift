// As palavras da tela para os códigos das rotas do histórico (issues 543 e 544):
// código não aparece para a pessoa.
import { ErroDaEstrategia } from "./fonte";

const NUMERO = new Intl.NumberFormat("pt-BR");
export const numero = (n: number) => NUMERO.format(n);

export const contar = (n: number, um: string, varios: string) =>
  `${numero(n)} ${n === 1 ? um : varios}`;

export const nomeDaOferta = (oferta: string | null) =>
  oferta ?? "Sem oferta informada";

const LISTA = new Intl.ListFormat("pt-BR");

/** "linha 4", "linhas 4 e 9" ou "linhas 4, 9 e mais 6". */
export function emLinhas(linhas: number[], quantidade: number) {
  if (linhas.length === 0) return contar(quantidade, "linha", "linhas");
  const itens = linhas.map(String);
  const resto = quantidade - linhas.length;
  if (resto > 0) itens.push(`mais ${numero(resto)}`);
  return `${quantidade === 1 ? "linha" : "linhas"} ${LISTA.format(itens)}`;
}

/** Só chaves da própria tabela: um código como "constructor" não vira frase. */
const daTabela = (tabela: Record<string, string>, codigo: string) =>
  Object.hasOwn(tabela, codigo) ? tabela[codigo] : undefined;

const DESCARTES: Record<string, string> = {
  largura_invalida: "Número de colunas diferente do cabeçalho",
  sem_identidade: "Sem CNPJ e sem site",
  identidade_invalida: "CNPJ ou site inválido",
  resultado_invalido: "Resultado diferente de ganho ou perdido",
  data_invalida: "Data inválida (use AAAA-MM-DD ou DD/MM/AAAA)",
  repetido: "Empresa repetida na mesma oferta: vale a primeira linha",
  conflito: "A mesma empresa aparece como ganha e perdida na mesma oferta",
  alvo_nao_resolvido: "Empresa não encontrada",
  alvo_ambiguo: "O site pode ser de mais de uma empresa",
};

export const motivoDoDescarte = (codigo: string) =>
  daTabela(DESCARTES, codigo) ?? "Outro motivo";

const RECUSAS: Record<string, string> = {
  tipo_invalido: "Envie uma planilha no formato CSV.",
  csv_grande: "O arquivo passa de 5 MB.",
  csv_vazio: "O arquivo está vazio.",
  csv_invalido:
    "Não deu para ler o arquivo como CSV. Salve a planilha como CSV e envie de novo.",
  separador_ambiguo:
    "Não deu para saber o que separa as colunas. Salve a planilha como CSV e envie de novo.",
  cabecalho_invalido:
    "O cabeçalho precisa ter a coluna Resultado e a coluna CNPJ ou Site.",
  coluna_duplicada: "O cabeçalho tem duas colunas com a mesma informação.",
  sem_registros: "A planilha só tem o cabeçalho.",
  historico_ja_existe: "Já há um histórico enviado. Use Trocar planilha.",
  historico_inexistente: "Esse histórico não existe mais.",
  oferta_inexistente: "O histórico não tem vendas dessa oferta.",
  versao_inexistente: "Essa versão do cliente ideal não existe mais.",
  proposta_em_andamento:
    "Já há uma proposta sendo feita. Espere um pouco e tente de novo.",
  historico_mudou:
    "O histórico de vendas mudou. Confira as contagens e peça a proposta de novo.",
  limite_invalido: "O limite de uso da IA não foi aceito.",
  ia_indisponivel:
    "A IA está indisponível agora. As contagens continuam valendo.",
};

/** A recusa em palavras, com a linha da planilha quando o servidor a aponta. */
export function recusaEmPalavras(
  erro: ErroDaEstrategia,
  maximoDeLinhas?: number,
) {
  const frase =
    erro.codigo === "historico_grande" && maximoDeLinhas
      ? `A planilha passa de ${numero(maximoDeLinhas)} linhas.`
      : (daTabela(RECUSAS, erro.codigo) ?? erro.message);
  return erro.linha ? `Linha ${erro.linha}: ${frase}` : frase;
}

/** O pedido, com a recusa do servidor trocada pela frase da tela. */
export const comAsPalavras = <T>(pedido: Promise<T>, maximoDeLinhas?: number) =>
  pedido.catch((e: ErroDaEstrategia) => {
    throw new ErroDaEstrategia(recusaEmPalavras(e, maximoDeLinhas), e.codigo);
  });

const SEM_PROPOSTA: Record<string, string> = {
  sem_candidato: "Não há critérios para contar nas empresas deste histórico.",
  amostra_insuficiente:
    "Amostra insuficiente: nenhum critério tem vendas bastantes para ganhar um papel. A IA não foi consultada.",
  sem_proposta: "A IA não viu apoio para propor nenhum critério.",
  provedor_sem_teto:
    "O provedor de IA configurado não permite limitar o uso, então não foi consultado.",
  limite_de_tokens:
    "O pedido passaria do limite de uso da IA. A IA não foi consultada.",
  prazo_esgotado: "A IA demorou demais para responder.",
  falha_do_provedor: "O serviço de IA falhou.",
  resposta_invalida:
    "A resposta da IA foi recusada: veio fora do formato esperado.",
  candidato_desconhecido:
    "A resposta da IA foi recusada: citou um critério que não está nas contagens.",
  candidato_repetido: "A resposta da IA foi recusada: repetiu um critério.",
  campo_repetido:
    "A resposta da IA foi recusada: deu regras obrigatórias que não combinam para o mesmo dado.",
  nenhum_ganho_passa:
    "A resposta da IA foi recusada: com as regras juntas, nenhum ganho passava.",
  papel_nao_permitido:
    "A resposta da IA foi recusada: deu a um critério um papel que as contagens não sustentam.",
  justificativa_recusada:
    "A resposta da IA foi recusada: a justificativa trazia número ou texto fora do padrão.",
};

/** Por que o pedido não virou proposta, e o que continua valendo. */
export function motivoSemProposta(codigo: string, temAnterior: boolean) {
  const frase =
    daTabela(SEM_PROPOSTA, codigo) ?? "A proposta não ficou pronta.";
  const resto = temAnterior
    ? "A proposta anterior continua."
    : "Nada foi salvo.";
  return `${frase} ${resto}`;
}

const SEM_POSICAO: Record<string, string> = {
  sem_oferta: "estas vendas não têm oferta informada",
  oferta_fora_do_portfolio:
    "a oferta do arquivo não corresponde a exatamente uma oferta do Portfólio",
  sem_ranking: "ainda não há fila ordenada para esta oferta",
  ranking_de_outra_versao:
    "a fila atual foi ordenada com outra versão do cliente ideal",
};

export function motivoSemPosicao(codigo: string | null) {
  const motivo = daTabela(SEM_POSICAO, codigo ?? "");
  return motivo ? `Sem posição na fila: ${motivo}.` : "Sem posição na fila.";
}
