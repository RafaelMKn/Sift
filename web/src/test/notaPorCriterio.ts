// Registros sintéticos no formato do contrato (issue 583), seções 1 e 5, para as três telas (issue 589).
import type { CriterioDoFit, FitProduto, SituacaoDoCriterio } from "../api";

/** A tabela de exemplos da seção 1 do contrato, com a conta que cada linha mostra. */
export const LINHAS_DO_CONTRATO = [
  {
    caso: "6 atende, 4 não atende",
    atende: 6,
    nao: 4,
    sem: 0,
    estado: "pontuado",
    nota: 6,
    conta: "nota 6 de 10 · atende 6 de 10 critérios",
  },
  {
    caso: "4 atende, 4 sem informação",
    atende: 4,
    nao: 0,
    sem: 4,
    estado: "pontuado",
    nota: 5,
    conta: "nota 5 de 10 · atende 4 de 8 critérios, 4 sem informação",
  },
  {
    caso: "4 atende, 6 sem informação",
    atende: 4,
    nao: 0,
    sem: 6,
    estado: "pontuado",
    nota: 4,
    conta: "nota 4 de 10 · atende 4 de 10 critérios, 6 sem informação",
  },
  {
    caso: "3 não atende, 7 sem informação",
    atende: 0,
    nao: 3,
    sem: 7,
    estado: "pontuado",
    nota: 0,
    conta: "nota 0 de 10 · atende 0 de 10 critérios, 7 sem informação",
  },
  {
    caso: "10 sem informação",
    atende: 0,
    nao: 0,
    sem: 10,
    estado: "sem_dados",
    nota: null,
    conta: "sem nota · o site não responde a nenhum critério",
  },
] as const;

export type LinhaDoContrato = (typeof LINHAS_DO_CONTRATO)[number];

export const situacoesDaLinha = ({ atende, nao, sem }: LinhaDoContrato) => [
  ...Array<SituacaoDoCriterio>(atende).fill("atende"),
  ...Array<SituacaoDoCriterio>(nao).fill("nao_atende"),
  ...Array<SituacaoDoCriterio>(sem).fill("sem_informacao"),
];

export const ROTULO_DA_SITUACAO: Record<SituacaoDoCriterio, string> = {
  atende: "Atende",
  nao_atende: "Não atende",
  sem_informacao: "Sem informação",
};

export function criterioSintetico(
  numero: number,
  situacao: SituacaoDoCriterio,
): CriterioDoFit {
  const comProva = situacao !== "sem_informacao";
  return {
    numero,
    texto: `Critério sintético ${numero}`,
    situacao,
    trecho: comProva ? `Trecho do critério ${numero}` : null,
    fonte: comProva ? `https://empresa.example/pagina-${numero}` : null,
    motivo: comProva ? "Motivo sintético." : null,
  };
}

export const registroDoFit = (
  produto: string,
  linha: LinhaDoContrato,
): FitProduto => ({
  produto,
  estado: linha.estado,
  nota: linha.nota,
  criterios: situacoesDaLinha(linha).map((s, i) => criterioSintetico(i + 1, s)),
  evidencias: [],
});
