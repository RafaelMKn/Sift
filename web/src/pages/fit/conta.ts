import type { FitProduto } from "../../api";

// A conta que acompanha a nota nas três telas (issue 589, seções 1 e 4).

export const AVISO_DE_CRITERIOS_ANTIGOS =
  "Nota calculada com os critérios antigos. Analise de novo para atualizar.";

const SEM_RESPOSTA = "sem nota · o site não responde a nenhum critério";

/** Há nota e nenhum resultado por critério: ela veio da escala anterior. */
export function deCriteriosAntigos(estado: string, quantos: number) {
  return estado === "pontuado" && quantos === 0;
}

/** Só a nota somada e a falta total de resposta têm conta: proibido e revisão ficam com o rótulo. */
export function contaDaNota(
  estado: string,
  nota: number | null,
  situacoes: readonly string[],
): string | null {
  const total = situacoes.length;
  if (total === 0) return null;
  const semInformacao = situacoes.filter((s) => s === "sem_informacao").length;
  if (estado === "sem_dados") {
    return semInformacao === total ? SEM_RESPOSTA : null;
  }
  if (estado !== "pontuado" || nota === null) return null;
  const atendidos = situacoes.filter((s) => s === "atende").length;
  const criterios = total === 1 ? "critério" : "critérios";
  const silencio = semInformacao ? `, ${semInformacao} sem informação` : "";
  return `nota ${nota} de 10 · atende ${atendidos} de ${total} ${criterios}${silencio}`;
}

export function contaDoRegistro(celula: FitProduto) {
  const situacoes = (celula.criterios ?? []).map((c) => c.situacao);
  return contaDaNota(celula.estado, celula.nota, situacoes);
}

/** As evidências do registro que nenhum critério já mostra. */
export function evidenciasAParte(celula: FitProduto) {
  const chave = (trecho: string | null, fonte: string | null) =>
    JSON.stringify([trecho, fonte]);
  const nosCriterios = new Set(
    (celula.criterios ?? []).map((c) => chave(c.trecho, c.fonte)),
  );
  return (celula.evidencias ?? []).filter(
    (e) => !nosCriterios.has(chave(e.trecho, e.fonte)),
  );
}
