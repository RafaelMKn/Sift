// Textos e validações da tela. Quem decide se pode confirmar é o servidor.
import type { SituacaoDoSite, TrechoDoSite } from "./fonte";

/** Do cadastro, já protegido pela página (#313), sem endereço postal. */
export interface Cadastro {
  nome: string;
  municipio: string | null;
  uf: string | null;
  enderecoProtegido: boolean;
}

const IMPEDIMENTOS = new Map([
  ["confirmacao_ja_existe", "Este site já foi confirmado."],
  ["empresa_sem_cnpj", "A empresa não tem CNPJ no cadastro."],
  ["site_nao_lido", "O site ainda não foi lido."],
  [
    "site_com_cnpj",
    "O site mostra um CNPJ, por isso não cabe confirmação manual.",
  ],
  [
    "cnpj_corrigido",
    "Uma pessoa corrigiu o CNPJ lido neste site. Não cabe confirmar.",
  ],
  [
    "leitura_vencida",
    "A leitura do site venceu. Atualize a análise da empresa.",
  ],
  ["sem_trecho", "Não há trecho do site que possa ser usado na confirmação."],
]);

export function impedimento(situacao: SituacaoDoSite) {
  if (situacao.pode_confirmar) return null;
  return (
    IMPEDIMENTOS.get(situacao.impedimento ?? "") ??
    "A confirmação não está disponível agora."
  );
}

/** A escolha só sobrevive a uma releitura se o trecho continuar o mesmo. */
export function mesmaEscolha(
  situacao: SituacaoDoSite,
  anterior: TrechoDoSite | null,
) {
  if (!anterior || !situacao.pode_confirmar) return null;
  return (
    situacao.trechos.find(
      (t) =>
        t.evidence_id === anterior.evidence_id &&
        t.trecho === anterior.trecho &&
        t.url === anterior.url,
    ) ?? null
  );
}

export function tamanho(valor: string) {
  return Array.from(valor.trim()).length;
}

export const LIMITE_NOME = 200;
export const LIMITE_MOTIVO = 2000;

export function permitido(
  nome: string,
  motivo: string,
  alvo: string | undefined,
) {
  const n = tamanho(nome);
  const m = tamanho(motivo);
  return (
    Boolean(alvo) && n > 0 && n <= LIMITE_NOME && m > 0 && m <= LIMITE_MOTIVO
  );
}
