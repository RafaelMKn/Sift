import type { Escopo, Situacao, TipoNegocio } from "./tipos";

export const ROTULO_ESCOPO: Record<Escopo, string> = {
  novas: "Só empresas novas",
  conhecidas: "Só empresas já conhecidas do Workspace",
  ambas: "Novas e conhecidas",
};

export const ROTULO_TIPO: Record<TipoNegocio, string> = {
  ecommerce: "E-commerce",
  b2b_servicos: "Serviços B2B",
  clinica: "Clínica",
  saas: "SaaS",
  outro: "Outro",
};

export const ROTULO_SITUACAO: Record<
  Situacao,
  { texto: string; classe: string }
> = {
  nova: { texto: "Nova", classe: "info" },
  conhecida: { texto: "Já conhecida", classe: "ok" },
  ambigua: { texto: "Ambígua", classe: "warn" },
};

const AVISOS_CONHECIDOS: Record<string, string> = {
  "catalogo:filtro_nao_aplicado:texto":
    "O catálogo não aplica o texto do objetivo: ele entra no plano, mas não filtra os candidatos.",
  "catalogo:osm_nao_consultado_com_cnae":
    "O OpenStreetMap (OSM) não foi consultado: o plano tem CNAE e os pontos do OSM não têm CNAE. Só a RFB entrou na busca.",
};
const FILTRO_NAO_APLICADO = /^([\w-]+):filtro_nao_aplicado:(\w+)$/;

/** O texto de um código de aviso do contrato; o que não conhece aparece com o código. */
export function textoDoAviso(codigo: string): string {
  const conhecido = AVISOS_CONHECIDOS[codigo];
  if (conhecido) return conhecido;
  const filtro = FILTRO_NAO_APLICADO.exec(codigo);
  if (filtro)
    return `A fonte ${filtro[1]} não aplica o filtro \`${filtro[2]}\`.`;
  return `Aviso da descoberta: ${codigo}.`;
}

export const TEXTO_DA_META =
  "A meta é um alvo, não uma promessa: a busca para ao chegar nela, ao gastar o orçamento ou quando as fontes acabam.";
