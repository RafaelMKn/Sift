// Confere a resposta da API campo a campo: um formato inesperado vira erro na
// tela, e nunca um valor inventado ou uma tela quebrada.
import {
  type Apelido,
  type Campo,
  type Contato,
  type DetalheDaEmpresa,
  ESTADOS,
  type Leitura,
  type LeituraComValor,
  type OpcoesDeFiltro,
  type PaginaDeEmpresas,
  type Recurso,
  type ResumoDaEmpresa,
  type Unidade,
} from "./tipos";

export class FormatoInesperado extends Error {}

type Leitor<T> = (valor: unknown) => T;
type Campos<T> = { [K in keyof T]: Leitor<T[K]> };

function recusar(): never {
  throw new FormatoInesperado("Formato inesperado.");
}

export const texto: Leitor<string> = (v) =>
  typeof v === "string" ? v : recusar();
export const logico: Leitor<boolean> = (v) =>
  typeof v === "boolean" ? v : recusar();
export const inteiro: Leitor<number> = (v) =>
  typeof v === "number" && Number.isSafeInteger(v) && v >= 0 ? v : recusar();

export const ouNulo =
  <T>(ler: Leitor<T>): Leitor<T | null> =>
  (v) =>
    v === null ? null : ler(v);

export const lista =
  <T>(ler: Leitor<T>): Leitor<T[]> =>
  (v) =>
    Array.isArray(v) ? v.map(ler) : recusar();

/** Um objeto com estes campos; o que a API trouxer a mais é ignorado. */
export function objeto<T extends object>(
  campos: Campos<T>,
): Leitor<T> & { campos: string[] } {
  const nomes = Object.keys(campos) as (keyof T & string)[];
  const ler = (v: unknown): T => {
    if (typeof v !== "object" || v === null) return recusar();
    const bruto = v as Record<string, unknown>;
    return Object.fromEntries(
      nomes.map((nome) => [nome, campos[nome](bruto[nome])]),
    ) as T;
  };
  return Object.assign(ler, { campos: nomes });
}

const estado: Leitor<Campo["estado"]> = (v) =>
  ESTADOS.find((e) => e === v) ?? recusar();

const procedencia = {
  fonte: ouNulo(texto),
  lido_em: ouNulo(texto),
  gravado_em: texto,
  desatualizada: logico,
};
const leitura = objeto<Leitura>({ valor: ouNulo(texto), ...procedencia });
export const comValor = objeto<LeituraComValor>({
  valor: texto,
  ...procedencia,
});

const formaDoCampo = objeto<Campo>({ estado, leituras: lista(leitura) });

/** Só `ausente` vem sem leitura, e só `restrito` vem sem valor. */
export const campo: Leitor<Campo> = (v) => {
  const lido = formaDoCampo(v);
  const semLeitura = lido.leituras.length === 0;
  const semValor = lido.leituras.some((l) => l.valor === null);
  if (semLeitura !== (lido.estado === "ausente")) return recusar();
  if (semValor && lido.estado !== "restrito") return recusar();
  return lido;
};

const camposDoResumo: Campos<ResumoDaEmpresa> = {
  company_id: texto,
  nome: comValor,
  cnpj_raiz: campo,
  uf: campo,
  municipio: campo,
  situacao: campo,
  origens: lista(texto),
  total_de_unidades: inteiro,
};
const resumo = objeto<ResumoDaEmpresa>(camposDoResumo);

const opcoes = objeto<OpcoesDeFiltro>({
  ufs: lista(texto),
  municipios: lista(texto),
  situacoes: lista(texto),
  origens: lista(texto),
});

export const lerPagina = objeto<PaginaDeEmpresas>({
  itens: lista(resumo),
  proximo: ouNulo(texto),
  total: inteiro,
  total_na_base: inteiro,
  opcoes,
});

const unidade = objeto<Unidade>({
  establishment_id: texto,
  cnpj: campo,
  endereco: campo,
  uf: campo,
  municipio: campo,
  situacao: campo,
});

const apelido = objeto<Apelido>({
  nome: texto,
  origem: texto,
  gravado_em: texto,
  establishment_id: ouNulo(texto),
});

const recurso = objeto<Recurso>({
  tipo: texto,
  valor: texto,
  fonte: texto,
  lido_em: ouNulo(texto),
  gravado_em: texto,
});

const contato = objeto<Contato>({
  campo: texto,
  estado,
  leitura,
  establishment_id: ouNulo(texto),
  bloqueado: logico,
});

export const lerDetalhe = objeto<DetalheDaEmpresa>({
  ...camposDoResumo,
  razao_social: campo,
  nome_fantasia: campo,
  cnae_principal: campo,
  unidades: lista(unidade),
  apelidos: lista(apelido),
  recursos: lista(recurso),
  contatos: lista(contato),
});

/** Os campos que cada leitor confere, pelo nome do modelo no OpenAPI. */
export const CAMPOS_POR_MODELO: Record<string, string[]> = {
  ApelidoDaEmpresa: apelido.campos,
  Campo: formaDoCampo.campos,
  ContatoDaEmpresa: contato.campos,
  DetalheDaEmpresa: lerDetalhe.campos,
  Leitura: leitura.campos,
  OpcoesDeFiltro: opcoes.campos,
  PaginaDeEmpresas: lerPagina.campos,
  RecursoDaEmpresa: recurso.campos,
  ResumoDaEmpresa: resumo.campos,
  UnidadeDaEmpresa: unidade.campos,
};
