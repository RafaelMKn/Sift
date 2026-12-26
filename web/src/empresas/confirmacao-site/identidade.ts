import { enderecoWeb } from "../rotulos";

// Dados de apresentação já protegidos pelo chamador (#313), sem endereço postal.
// Não são o formato de uma resposta HTTP.
interface Contexto {
  workspace_id: string;
  company_id: string;
  establishment_id: string;
}

interface Trecho extends Contexto {
  evidence_id: string;
  trecho: string;
  fonte: string;
  lido_em: string;
}

interface Confirmacao {
  id: string;
  confirmado_por: string;
  motivo: string;
  em: string;
  trecho: string;
  dominio: string;
}

export interface LeituraSite extends Contexto {
  nome: string;
  municipio: string | null;
  uf: string | null;
  enderecoProtegido: boolean;
  temCnpj: boolean;
  dominio: string;
  situacao_do_site:
    | "sem_cnpj"
    | "divergente"
    | "varias_unidades"
    | "confirmada"
    | null;
  acao: string | null;
  confirmacao: Confirmacao | null;
  trechos: readonly Trecho[];
  situacao: string;
  impedimentos: readonly string[];
}

export interface Props {
  leitura: LeituraSite;
  confirmar: (
    nome: string,
    motivo: string,
    evidence_id: string,
  ) => Promise<LeituraSite>;
  desfazer: (nome: string, motivo: string, id: string) => Promise<LeituraSite>;
  reler: () => Promise<LeituraSite>;
}

export function chave(c: Contexto) {
  return JSON.stringify([c.workspace_id, c.company_id, c.establishment_id]);
}

export function impedimento(leitura: LeituraSite) {
  if (!leitura.temCnpj) return "A empresa não tem CNPJ no cadastro.";
  switch (leitura.situacao_do_site) {
    case "divergente":
      return "O site mostra outro CNPJ.";
    case "varias_unidades":
      return "O site mostra CNPJ de outras unidades. Não é possível confirmar esta unidade.";
    case "confirmada":
      return "Este site não precisa de confirmação manual.";
    case null:
      return "O site ainda não foi lido.";
    case "sem_cnpj":
      if (leitura.acao === "confirmar_site" && leitura.dominio) return null;
  }
  return "A confirmação não está disponível para esta empresa.";
}

export function elegiveis(leitura: LeituraSite) {
  if (leitura.confirmacao || impedimento(leitura)) return [];
  if (
    !leitura.workspace_id.trim() ||
    !leitura.company_id.trim() ||
    !leitura.establishment_id.trim()
  )
    return [];
  const ocorrencias = new Map<string, number>();
  for (const { evidence_id: id } of leitura.trechos)
    ocorrencias.set(id, (ocorrencias.get(id) ?? 0) + 1);
  return leitura.trechos.filter((t) => {
    if (ocorrencias.get(t.evidence_id) !== 1) return false;
    if (
      chave(t) !== chave(leitura) ||
      !t.evidence_id.trim() ||
      !t.trecho.trim()
    )
      return false;
    const url = enderecoWeb(t.fonte);
    if (
      !url ||
      url.username ||
      url.password ||
      !Number.isFinite(Date.parse(t.lido_em))
    )
      return false;
    return (
      url.hostname === leitura.dominio ||
      url.hostname.endsWith(`.${leitura.dominio}`)
    );
  });
}

export function mesmaEscolha(leitura: LeituraSite, anterior: Trecho | null) {
  if (!anterior) return null;
  return (
    elegiveis(leitura).find(
      (t) =>
        t.evidence_id === anterior.evidence_id &&
        t.trecho === anterior.trecho &&
        t.fonte === anterior.fonte,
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
    Boolean(alvo?.trim()) &&
    n > 0 &&
    n <= LIMITE_NOME &&
    m > 0 &&
    m <= LIMITE_MOTIVO
  );
}
