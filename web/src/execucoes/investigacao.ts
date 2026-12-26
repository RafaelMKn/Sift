// O bloco `investigacao` de `GET /api/tarefas/{id}`, do contrato da #325 (parte B).
// A leitura não falha: campo ausente ou fora do formato vira nulo, que a tela mostra como
// "não informado", e valor novo vira "desconhecida". Nenhum número é estimado.
import { contagem, ehObjeto, type Objeto } from "./resposta";

const ESPERAS = ["site", "confirmacao"] as const;
/** O que falta a pessoa informar; `desconhecida` é um valor que a tela não conhece. */
export type Espera = (typeof ESPERAS)[number] | "desconhecida";

const NATUREZAS = [
  "fim_normal",
  "limite",
  "precisa_de_acao",
  "pedido",
  "erro",
  "desconhecida",
] as const;
export type Natureza = (typeof NATUREZAS)[number];

/** As dimensões medidas. O tempo não é cobrado: `ms` vem nulo e aparece como não medido. */
const DIMENSOES = ["acoes", "bytes", "tokens"] as const;
export type Dimensao = (typeof DIMENSOES)[number];

const CAMPOS_DO_USO = [
  "limite",
  "gasto",
  "gasto_desta",
  "reservado",
  "restante",
] as const;
export type UsoDaDimensao = Record<
  (typeof CAMPOS_DO_USO)[number],
  number | null
>;

export type UsoDoOrcamento = Record<Dimensao, UsoDaDimensao> & {
  /** Nulo quando a resposta não informa. */
  fechado: boolean | null;
};

export interface Investigacao {
  candidato: {
    /** A da prévia; nula enquanto o servidor não a informa. */
    identidade: string | null;
    nome: string | null;
    uf: string | null;
    municipio: string | null;
  };
  aguardando: Espera | null;
  meta: {
    campos: string[];
    /** Nulo antes de começar; `undefined` quando a resposta não informa. */
    atingida: boolean | null | undefined;
  };
  /** Nulo antes da confirmação do orçamento. */
  orcamento: UsoDoOrcamento | null;
  parada: { codigo: string | null; natureza: Natureza } | null;
}

const objetoOuVazio = (valor: unknown): Objeto =>
  ehObjeto(valor) ? valor : {};

const texto = (valor: unknown): string | null =>
  typeof valor === "string" && valor.trim() ? valor.trim() : null;

const conhecido = <T extends string>(lista: readonly T[], valor: unknown) =>
  (lista as readonly unknown[]).includes(valor) ? (valor as T) : null;

function lerEspera(valor: unknown): Espera | null {
  if (valor === undefined || valor === null) return null;
  return conhecido(ESPERAS, valor) ?? "desconhecida";
}

function lerMeta(valor: unknown): Investigacao["meta"] {
  const { campos, atingida } = objetoOuVazio(valor);
  return {
    campos: Array.isArray(campos)
      ? campos.filter((c): c is string => typeof c === "string")
      : [],
    atingida:
      typeof atingida === "boolean" || atingida === null ? atingida : undefined,
  };
}

function lerUso(valor: unknown): UsoDaDimensao {
  const uso = objetoOuVazio(valor);
  return {
    limite: contagem(uso.limite),
    gasto: contagem(uso.gasto),
    gasto_desta: contagem(uso.gasto_desta),
    reservado: contagem(uso.reservado),
    restante: contagem(uso.restante),
  };
}

function lerOrcamento(valor: unknown): UsoDoOrcamento | null {
  if (!ehObjeto(valor)) return null;
  return {
    acoes: lerUso(valor.acoes),
    bytes: lerUso(valor.bytes),
    tokens: lerUso(valor.tokens),
    fechado: typeof valor.fechado === "boolean" ? valor.fechado : null,
  };
}

function lerParada(valor: unknown): Investigacao["parada"] {
  if (!ehObjeto(valor)) return null;
  return {
    codigo: texto(valor.codigo),
    natureza: conhecido(NATUREZAS, valor.natureza) ?? "desconhecida",
  };
}

/** O bloco `investigacao`; qualquer coisa que não seja um objeto é um bloco sem informação. */
export function lerInvestigacao(valor: unknown): Investigacao {
  const bloco = objetoOuVazio(valor);
  const candidato = objetoOuVazio(bloco.candidato);
  return {
    candidato: {
      identidade: texto(candidato.identidade),
      nome: texto(candidato.nome),
      uf: texto(candidato.uf),
      municipio: texto(candidato.municipio),
    },
    aguardando: lerEspera(bloco.aguardando),
    meta: lerMeta(bloco.meta),
    orcamento: lerOrcamento(bloco.orcamento),
    parada: lerParada(bloco.parada),
  };
}

/** A tela de uma empresa: a investigação dela dentro da prospecção. */
export const rotaDaEmpresa = (prospeccao: string, execucao: string): string =>
  `/prospectar/${encodeURIComponent(prospeccao)}/investigacao/${encodeURIComponent(execucao)}`;

/**
 * O bloco de uma tarefa, ou nulo se a tarefa não é uma investigação. O `tipo` sem o bloco ainda
 * é uma investigação: a tela a mostra com "não informado", em vez de tratá-la como outra coisa.
 */
export function investigacaoDaTarefa(tarefa: unknown): Investigacao | null {
  if (!ehObjeto(tarefa)) return null;
  const ehInvestigacao =
    tarefa.tipo === "investigacao" || ehObjeto(tarefa.investigacao);
  return ehInvestigacao ? lerInvestigacao(tarefa.investigacao) : null;
}
