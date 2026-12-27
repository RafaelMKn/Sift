// Confere cada resposta das exportações campo a campo, como os outros leitores.
import {
  campo,
  comValor,
  FormatoInesperado,
  inteiro,
  lista,
  logico,
  objeto,
  ouNulo,
  texto,
} from "../empresas/leitores";
import type { EmpresaDoLead } from "../listas/tipos";
import {
  type Arquivo,
  type CampoOmitido,
  type Detalhe,
  FINALIDADES,
  type Item,
  type ItemGravado,
  type Lead,
  type PaginaDeExportacoes,
  type Previa,
  type Resultado,
  type Resumo,
} from "./tipos";

function umDe<T extends string>(validos: readonly T[]) {
  return (v: unknown): T => {
    const achado = validos.find((valido) => valido === v);
    if (achado === undefined)
      throw new FormatoInesperado("Formato inesperado.");
    return achado;
  };
}

const camposDoLead = {
  alvo_tipo: umDe(["company", "establishment"] as const),
  alvo_id: texto,
  oferta_id: texto,
};

const empresa = objeto<EmpresaDoLead>({
  company_id: texto,
  nome: comValor,
  municipio: campo,
  uf: campo,
});

const campoOmitido = objeto<CampoOmitido>({ campo: texto, motivo: texto });

const camposDoItem = {
  ...camposDoLead,
  empresa,
  incluido: logico,
  motivo: ouNulo(texto),
  campos_omitidos: lista(campoOmitido),
};

const itemGravado = objeto<ItemGravado>(camposDoItem);

const celulas = (v: unknown): Record<string, string> => {
  if (typeof v !== "object" || v === null)
    throw new FormatoInesperado("Formato inesperado.");
  return Object.fromEntries(
    Object.entries(v).map(([coluna, valor]) => [coluna, texto(valor)]),
  );
};

const item = objeto<Item>({
  ...camposDoItem,
  celulas: ouNulo(celulas),
  assinatura: ouNulo(texto),
});

const formaDaPrevia = objeto<Previa>({
  list_id: texto,
  colunas: lista(texto),
  incluidos: inteiro,
  excluidos: inteiro,
  campos_omitidos: inteiro,
  itens: lista(item),
});

/** Sem assinatura não há como pedir a geração do Lead incluído. */
export function lerPrevia(v: unknown): Previa {
  const previa = formaDaPrevia(v);
  if (previa.itens.some((i) => i.incluido && i.assinatura === null))
    throw new FormatoInesperado("Formato inesperado.");
  return previa;
}

const camposDoResumo = {
  export_id: texto,
  criado_em: texto,
  criado_por: texto,
  finalidade: umDe(Object.keys(FINALIDADES) as (keyof typeof FINALIDADES)[]),
  versao_das_colunas: inteiro,
  incluidos: inteiro,
  excluidos: inteiro,
  campos_omitidos: inteiro,
};

const resumo = objeto<Resumo>(camposDoResumo);

export const lerDetalhe = objeto<Detalhe>({
  ...camposDoResumo,
  itens: lista(itemGravado),
});

export const lerPagina = objeto<PaginaDeExportacoes>({
  itens: lista(resumo),
  proxima: ouNulo(texto),
});

const arquivo = objeto<Arquivo>({ nome: texto, conteudo: texto });
const leadQueSaiu = objeto<Lead & { motivo: string }>({
  ...camposDoLead,
  motivo: texto,
});
const leadExportado = objeto<Lead>(camposDoLead);
const diferenca = objeto<Resultado["diferenca"]>({
  sairam: lista(leadQueSaiu),
  mudaram: lista(leadExportado),
});
const marcacao = objeto<Resultado["entrega"]>({
  pedida: logico,
  marcados: inteiro,
  falha: ouNulo(texto),
});

export const lerResultado = objeto<Resultado>({
  exportacao: resumo,
  arquivo: ouNulo(arquivo),
  diferenca,
  entrega: marcacao,
});

/** Os campos que cada leitor confere, pelo nome do modelo no OpenAPI. */
export const CAMPOS_POR_MODELO: Record<string, string[]> = {
  Arquivo: arquivo.campos,
  CampoOmitido: campoOmitido.campos,
  DetalheDaExportacao: lerDetalhe.campos,
  Diferenca: diferenca.campos,
  EmpresaDaLista: empresa.campos,
  ExportacaoGerada: lerResultado.campos,
  ItemDaExportacao: itemGravado.campos,
  ItemDaPrevia: item.campos,
  LeadExportado: leadExportado.campos,
  LeadQueSaiu: leadQueSaiu.campos,
  MarcacaoDeEntrega: marcacao.campos,
  PaginaDeExportacoes: lerPagina.campos,
  PreviaDaExportacao: formaDaPrevia.campos,
  Resumo: resumo.campos,
};
