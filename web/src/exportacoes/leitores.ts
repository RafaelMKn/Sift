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

const camposDoItem = {
  ...camposDoLead,
  empresa: ouNulo(
    objeto<EmpresaDoLead>({
      company_id: texto,
      nome: comValor,
      municipio: campo,
      uf: campo,
    }),
  ),
  incluido: logico,
  motivo: ouNulo(texto),
  campos_omitidos: lista(objeto<CampoOmitido>({ campo: texto, motivo: texto })),
};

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

export const lerDetalhe = objeto<Detalhe>({
  ...camposDoResumo,
  itens: lista(objeto<ItemGravado>(camposDoItem)),
});

export const lerPagina = objeto<PaginaDeExportacoes>({
  itens: lista(objeto<Resumo>(camposDoResumo)),
  proxima: ouNulo(texto),
});

export const lerResultado = objeto<Resultado>({
  exportacao: objeto<Resumo>(camposDoResumo),
  arquivo: ouNulo(objeto<Arquivo>({ nome: texto, conteudo: texto })),
  diferenca: objeto<Resultado["diferenca"]>({
    sairam: lista(
      objeto<Lead & { motivo: string }>({ ...camposDoLead, motivo: texto }),
    ),
    mudaram: lista(objeto<Lead>(camposDoLead)),
  }),
  entrega: objeto<Resultado["entrega"]>({
    pedida: logico,
    marcados: inteiro,
    falha: ouNulo(texto),
  }),
});
