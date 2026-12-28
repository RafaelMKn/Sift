// As frases da investigação, para quem vende. Nenhum código do contrato aparece na tela:
// o que ela não conhece tem uma frase própria. Parar nunca é reprovar a empresa.
import type { Espera, Investigacao, Natureza } from "./investigacao";
import {
  ESTADO_DESCONHECIDO,
  type EstadoMonitorado,
  ehTerminal,
} from "./tipos";

interface Rotulo {
  texto: string;
  classe: string;
}
export interface Situacao {
  rotulo: Rotulo;
  frase: string;
}

/** Os códigos de parada do contrato, com a natureza e a frase da tabela da #325. */
export const PARADAS = {
  meta_atingida: { natureza: "fim_normal", frase: "Meta atingida." },
  sem_pistas: {
    natureza: "fim_normal",
    frase: "As fontes permitidas acabaram. Isto não reprova o Lead.",
  },
  orcamento: {
    natureza: "limite",
    frase: "O limite confirmado acabou antes da meta.",
  },
  limite_de_passos: {
    natureza: "limite",
    frase: "O limite confirmado acabou antes da meta.",
  },
  fonte_indisponivel: {
    natureza: "precisa_de_acao",
    frase: "O site não respondeu. Você pode retomar.",
  },
  nome_nao_resolvido: {
    natureza: "precisa_de_acao",
    frase: "O site não respondeu. Você pode retomar.",
  },
  reserva_expirada: {
    natureza: "precisa_de_acao",
    frase: "O site não respondeu. Você pode retomar.",
  },
  lease_expirado: {
    natureza: "precisa_de_acao",
    frase:
      "A leitura parou no meio, por exemplo porque o computador dormiu. Você pode retomar.",
  },
  // Só numa execução concluída, que não reabre: a frase não oferece retomar.
  site_nao_respondeu: {
    natureza: "precisa_de_acao",
    frase:
      "O site não respondeu. Isto não reprova a empresa. Você pode tentar de novo mais tarde.",
  },
  pausada: { natureza: "pedido", frase: "Pausada por você." },
  cancelada: { natureza: "pedido", frase: "Cancelada por você." },
  erro: { natureza: "erro", frase: "Falha interna." },
} as const satisfies Record<string, { natureza: Natureza; frase: string }>;
type CodigoDeParada = keyof typeof PARADAS;

export const FRASE_DESCONHECIDA = "Motivo não reconhecido.";

const ehCodigoDeParada = (codigo: string | null): codigo is CodigoDeParada =>
  codigo !== null && Object.hasOwn(PARADAS, codigo);

/** Os motivos de falha do servidor que não são códigos de parada (issue 537). */
const FALHAS = new Map<string, string>([
  ["limite_de_tentativas", "O limite de tentativas acabou."],
  ["tempo_esgotado", "O tempo da leitura acabou."],
  ["recusado_pela_politica", "A política de fontes não permite esta leitura."],
  ["erro_interno", PARADAS.erro.frase],
  ["falha_nao_classificada", PARADAS.erro.frase],
]);

/** O motivo de um evento que já passou: diz o que houve e não oferece uma ação. */
export function motivoEmPalavras(codigo: string): string {
  if (!ehCodigoDeParada(codigo))
    return FALHAS.get(codigo) ?? FRASE_DESCONHECIDA;
  return PARADAS[codigo].frase.replace(/ Você pode [^.]*\.$/, "");
}

const CLASSE_DA_NATUREZA: Record<Natureza, string> = {
  fim_normal: "ok",
  limite: "warn",
  precisa_de_acao: "warn",
  pedido: "neutral",
  erro: "err",
  desconhecida: "neutral",
};

/** A cor acompanha o motivo; código desconhecido é sempre neutro. */
function classeDaParada(parada: Investigacao["parada"]): string {
  if (parada === null || !ehCodigoDeParada(parada.codigo)) return "neutral";
  const natureza =
    parada.natureza === "desconhecida"
      ? PARADAS[parada.codigo].natureza
      : parada.natureza;
  return CLASSE_DA_NATUREZA[natureza];
}

const NA_FILA: Record<Espera | "vez", Situacao> = {
  site: {
    rotulo: { texto: "Aguardando o site", classe: "warn" },
    frase: "Informe o site desta empresa para a investigação começar.",
  },
  confirmacao: {
    rotulo: { texto: "Aguardando a confirmação", classe: "warn" },
    frase: "Confirme o limite de gasto para a investigação começar.",
  },
  desconhecida: {
    rotulo: { texto: "Aguardando", classe: "neutral" },
    frase: "Falta uma informação que esta tela não reconhece.",
  },
  vez: {
    rotulo: { texto: "Na fila", classe: "neutral" },
    frase: "Esperando a vez. Começa sozinha.",
  },
};

const EM_CURSO: Record<
  "rodando" | "pausando" | "cancelando" | typeof ESTADO_DESCONHECIDO,
  Situacao
> = {
  rodando: {
    rotulo: { texto: "Em andamento", classe: "info" },
    frase: "O Sift está investigando esta empresa.",
  },
  pausando: {
    rotulo: { texto: "Pausando", classe: "warn" },
    frase: "Pausa pedida. A leitura em curso termina antes.",
  },
  cancelando: {
    rotulo: { texto: "Cancelando", classe: "warn" },
    frase: "Cancelamento pedido. A leitura em curso termina antes.",
  },
  [ESTADO_DESCONHECIDO]: {
    rotulo: { texto: "Situação não reconhecida", classe: "neutral" },
    frase: "Esta tela não reconhece a situação atual. Atualize mais tarde.",
  },
};

/** O texto e a cor de cada fim quando a resposta não diz o motivo. */
const PARADAS_SEM_MOTIVO: Record<
  "pausada" | "cancelada" | "concluida" | "falhou",
  Situacao
> = {
  pausada: {
    rotulo: { texto: "Pausada", classe: "warn" },
    frase: "Pausada. Você pode retomar.",
  },
  cancelada: {
    rotulo: { texto: "Cancelada", classe: "neutral" },
    frase: "Cancelada.",
  },
  concluida: {
    rotulo: { texto: "Terminada", classe: "neutral" },
    frase: "Terminou sem motivo informado.",
  },
  falhou: {
    rotulo: { texto: "Falhou", classe: "err" },
    frase: "Falha interna.",
  },
};

/** O estado prevalece sobre um motivo antigo, inclusive depois de retomar ou cancelar. */
const ESTADO_DA_PARADA = {
  meta_atingida: "concluida",
  sem_pistas: "concluida",
  orcamento: "concluida",
  limite_de_passos: "concluida",
  site_nao_respondeu: "concluida",
  fonte_indisponivel: "pausada",
  nome_nao_resolvido: "pausada",
  reserva_expirada: "pausada",
  lease_expirado: "pausada",
  pausada: "pausada",
  cancelada: "cancelada",
  erro: "falhou",
} satisfies Record<CodigoDeParada, keyof typeof PARADAS_SEM_MOTIVO>;

/** O rótulo e a frase da situação: o que está acontecendo e, se parou, por quê. */
export function situacaoDe(
  estado: EstadoMonitorado,
  { aguardando, parada }: Investigacao,
): Situacao {
  if (estado === "na_fila") return NA_FILA[aguardando ?? "vez"];
  if (
    estado === "rodando" ||
    estado === "pausando" ||
    estado === "cancelando" ||
    estado === ESTADO_DESCONHECIDO
  )
    return EM_CURSO[estado];
  const padrao = PARADAS_SEM_MOTIVO[estado];
  if (!parada) return padrao;
  const { codigo } = parada;
  if (!ehCodigoDeParada(codigo))
    return { ...padrao, frase: FRASE_DESCONHECIDA };
  if (estado === "cancelada")
    return { ...padrao, frase: PARADAS.cancelada.frase };
  if (ESTADO_DA_PARADA[codigo] !== estado) return padrao;
  return {
    rotulo: {
      texto: padrao.rotulo.texto,
      classe:
        estado === "concluida" ? classeDaParada(parada) : padrao.rotulo.classe,
    },
    frase: PARADAS[codigo].frase,
  };
}

const CAMPOS_DA_META: Record<string, string> = {
  cnpj: "Encontrar o CNPJ da empresa no site dela",
};

/** O que a investigação procura; um campo novo tem uma frase genérica. */
export function objetivoDe({ meta }: Investigacao): string {
  if (meta.campos.length === 0) return "Não informado";
  return meta.campos
    .map((c) =>
      Object.hasOwn(CAMPOS_DA_META, c)
        ? CAMPOS_DA_META[c]
        : "Um dado que esta tela não reconhece",
    )
    .join("; ");
}

export function andamentoDaMeta(
  estado: EstadoMonitorado,
  { meta }: Investigacao,
): string {
  if (meta.atingida === undefined) return "Não informado";
  if (meta.atingida === null) return "Ainda não começou";
  if (meta.atingida) return "Atingida";
  return ehTerminal(estado) ? "Não atingida" : "Ainda não atingida";
}

/** Nome da empresa e lugar, com texto próprio para o que falta. */
export const nomeDe = (nome: string | null): string =>
  nome ?? "Empresa sem nome";

export function lugarDe(municipio: string | null, uf: string | null): string {
  return [municipio, uf].filter(Boolean).join(", ") || "Lugar não informado";
}

const MIB = 1024 * 1024;

/** Bytes em MB (1 MB = 1.048.576 bytes) ou em KB, com uma casa. */
export function dados(bytes: number): string {
  const [valor, unidade] =
    bytes >= MIB || bytes === 0 ? [bytes / MIB, "MB"] : [bytes / 1024, "KB"];
  return `${valor.toLocaleString("pt-BR", { maximumFractionDigits: 1 })} ${unidade}`;
}
