// Confere cada resposta das listas campo a campo, como os leitores de empresas.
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
import {
  type Acionaveis,
  type Bloqueio,
  type EmpresaDoLead,
  type Evento,
  type Lead,
  type LeadComEntrega,
  type LeadDaPesquisa,
  type LeadRecusado,
  type Lista,
  type ListaDeProspeccao,
  MOTIVOS_DE_ENTRADA,
  MOTIVOS_DE_SAIDA,
  MOTIVOS_DO_BLOQUEIO,
  MOTIVOS_DO_LEAD_BLOQUEADO,
  type Pagina,
  TIPOS_DE_BLOQUEIO,
} from "./tipos";

/** Só as chaves do próprio objeto: `toString` não é um código. */
const codigo =
  <T extends object>(validos: T) =>
  (v: unknown): keyof T & string => {
    if (typeof v !== "string" || !Object.hasOwn(validos, v))
      throw new FormatoInesperado("Formato inesperado.");
    return v as keyof T & string;
  };

const tipoDeAlvo = codigo({ company: 1, establishment: 1 });

const empresa = objeto<EmpresaDoLead>({
  company_id: texto,
  nome: comValor,
  municipio: campo,
  uf: campo,
});

/** O servidor sem a #461 não manda o campo; a tela mostra o identificador. */
const empresaOpcional = (v: unknown) => (v === undefined ? null : porVezes(v));
const porVezes = ouNulo(empresa);

const camposDoLead = {
  membership_id: texto,
  alvo_tipo: tipoDeAlvo,
  alvo_id: texto,
  escopo: texto,
  empresa: empresaOpcional,
};
/** Campo que um servidor anterior à #481 não manda. */
const opcional =
  <T>(ler: (v: unknown) => T) =>
  (v: unknown) =>
    v === undefined ? undefined : ler(v);

const lead = objeto<Lead>(camposDoLead);
const leadComEntrega = objeto<LeadComEntrega>({
  ...camposDoLead,
  ja_entregue: logico,
  posicao: opcional(ouNulo(inteiro)),
});
const motivoDoLead = codigo(MOTIVOS_DO_LEAD_BLOQUEADO);
const leadDaPesquisa = objeto<LeadDaPesquisa>({
  ...camposDoLead,
  ja_entregue: logico,
  bloqueado: logico,
  motivo_do_bloqueio: ouNulo(motivoDoLead),
});
const leadRecusado = objeto<LeadRecusado>({
  alvo_tipo: tipoDeAlvo,
  alvo_id: texto,
  escopo: texto,
  motivo_do_bloqueio: motivoDoLead,
});
export const lerRecusados = lista(leadRecusado);
const evento = objeto<Evento>({
  ...camposDoLead,
  presente: logico,
  motivo: codigo({ ...MOTIVOS_DE_ENTRADA, ...MOTIVOS_DE_SAIDA }),
  em: texto,
});

export const lerLista = objeto<Lista>({
  list_id: texto,
  oferta_id: texto,
  nome: texto,
  criada_em: texto,
});

export const lerListaDeProspeccao = objeto<ListaDeProspeccao>({
  list_id: texto,
  oferta_id: texto,
  nome: texto,
  criada_em: texto,
  criada: logico,
  leads: inteiro,
  sem_qualificacao: inteiro,
});

const bloqueio = objeto<Bloqueio>({
  bloqueio_id: texto,
  tipo: codigo(TIPOS_DE_BLOQUEIO),
  valor: texto,
  motivo: codigo(MOTIVOS_DO_BLOQUEIO),
  criado_em: texto,
  criado_por: texto,
  desfeito_em: ouNulo(texto),
  desfeito_por: ouNulo(texto),
  ativo: logico,
  empresa: empresaOpcional,
});

const pagina = <T>(item: (v: unknown) => T) =>
  objeto<Pagina<T>>({ itens: lista(item), proxima: ouNulo(texto) });

export const lerListas = pagina(lerLista);
export const lerPesquisa = pagina(leadDaPesquisa);
export const lerHistorico = pagina(evento);
export const lerBloqueios = pagina(bloqueio);
export const lerAcionaveis = objeto<Acionaveis>({
  acionaveis: lista(leadComEntrega),
  nao_conferidos: lista(lead),
  proxima: ouNulo(texto),
  total: opcional(ouNulo(inteiro)),
});
export const lerBloqueio = bloqueio;
export const lerAlterados = objeto<{ alterados: number }>({
  alterados: inteiro,
});
/** Nas entregas a tela só confirma que a resposta veio na forma certa. */
export const lerEntregas = objeto<{ entregas: unknown[] }>({
  entregas: lista((v) => v),
});

/** Os campos que cada leitor confere, pelo nome do modelo no OpenAPI. */
export const CAMPOS_POR_MODELO: Record<string, string[]> = {
  Lista: lerLista.campos,
  LeadComEmpresa: lead.campos,
  LeadComEntrega: leadComEntrega.campos,
  LeadDaListaDePesquisa: leadDaPesquisa.campos,
  LeadRecusado: leadRecusado.campos,
  EventoDoHistorico: evento.campos,
  BloqueioDaLista: bloqueio.campos,
  PaginaDeAcionaveis: lerAcionaveis.campos,
  ListaDeProspeccao: lerListaDeProspeccao.campos,
};
