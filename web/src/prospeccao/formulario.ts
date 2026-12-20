import {
  CAMPOS_DO_PLANO,
  type CampoDoPlano,
  type Escopo,
  type TipoNegocio,
} from "./tipos";

export type Aprovacao = "automatica" | "manual";

/** O que a pessoa digitou. Listas e números ficam como texto até a validação. */
export interface ValoresDoFormulario {
  texto: string;
  ufs: string;
  municipios: string;
  cnaes: string;
  tipos_negocio: TipoNegocio[];
  icp: string;
  oferta: string;
  meta: string;
  orcamento: string;
  escopo: Escopo;
  exclusoes: string;
  aprovacao: Aprovacao;
}

export const VALORES_INICIAIS: ValoresDoFormulario = {
  texto: "",
  ufs: "",
  municipios: "",
  cnaes: "",
  tipos_negocio: [],
  icp: "",
  oferta: "",
  meta: "",
  orcamento: "",
  escopo: "ambas",
  exclusoes: "",
  aprovacao: "automatica",
};

const SEPARADOR = /[\s,;]+/;
const lista = (texto: string) => texto.split(SEPARADOR).filter(Boolean);

function numero(texto: string): number | string | undefined {
  const limpo = texto.trim();
  if (limpo === "") return undefined;
  return /^[+-]?\d+$/.test(limpo) ? Number(limpo) : limpo;
}

/**
 * Do formulário para o objeto que `validarPlano` confere. Campo em branco vira
 * ausente (o contrato recusa referência vazia), e a UF vai em maiúsculas
 * porque o campo é de duas letras; o resto segue como digitado.
 */
export function paraEntrada(v: ValoresDoFormulario): Record<string, unknown> {
  const entrada: Record<string, unknown> = {
    texto: v.texto,
    ufs: lista(v.ufs.toUpperCase()),
    municipios: lista(v.municipios),
    cnaes: lista(v.cnaes),
    tipos_negocio: v.tipos_negocio,
    escopo: v.escopo,
    exclusoes: lista(v.exclusoes),
  };
  for (const campo of ["icp", "oferta"] as const)
    if (v[campo].trim() !== "") entrada[campo] = v[campo];
  for (const campo of ["meta", "orcamento"] as const) {
    const valor = numero(v[campo]);
    if (valor !== undefined) entrada[campo] = valor;
  }
  return entrada;
}

/** Ordem dos campos na tela, para a lista de erros. */
export const ORDEM_DOS_CAMPOS: readonly (CampoDoPlano | "filtros" | "plano")[] =
  [
    "plano",
    ...CAMPOS_DO_PLANO.slice(0, 5),
    "filtros",
    ...CAMPOS_DO_PLANO.slice(5),
  ];
