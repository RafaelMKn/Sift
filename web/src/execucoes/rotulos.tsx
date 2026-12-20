import {
  ESTADO_DESCONHECIDO,
  type EstadoExecucao,
  type EstadoItem,
  type EstadoMonitorado,
  type TipoOrigem,
} from "./tipos";

type Rotulo = { texto: string; classe: string };

/** Mesmas classes `tag` que o StatusTag usa; o StatusTag em si só fala de StatusLoja. */
export const ROTULO_EXECUCAO: Record<EstadoExecucao, Rotulo> = {
  na_fila: { texto: "Na fila", classe: "neutral" },
  rodando: { texto: "Rodando", classe: "info" },
  pausando: { texto: "Pausando", classe: "warn" },
  pausada: { texto: "Pausada", classe: "warn" },
  cancelando: { texto: "Cancelando", classe: "warn" },
  cancelada: { texto: "Cancelada", classe: "neutral" },
  concluida: { texto: "Concluída", classe: "ok" },
  falhou: { texto: "Falhou", classe: "err" },
};

const ROTULO_DESCONHECIDO: Rotulo = {
  texto: "Estado desconhecido",
  classe: "neutral",
};

/** Rótulo do estado; o que o monitor não conhece vira um rótulo neutro, nunca um erro. */
export function rotuloDoEstado(estado: EstadoMonitorado): Rotulo {
  return estado === ESTADO_DESCONHECIDO
    ? ROTULO_DESCONHECIDO
    : ROTULO_EXECUCAO[estado];
}

export const ROTULO_ITEM: Record<EstadoItem, Rotulo> = {
  pendente: { texto: "Pendente", classe: "neutral" },
  em_execucao: { texto: "Em execução", classe: "info" },
  concluido: { texto: "Concluído", classe: "ok" },
  falhou: { texto: "Falhou", classe: "err" },
  cancelado: { texto: "Cancelado", classe: "neutral" },
};

export const ROTULO_ORIGEM: Record<TipoOrigem, string> = {
  avulsa: "Avulsa",
  prospeccao: "Prospecção",
  migrada: "Migrada",
};

export function rotuloDaOrigem(origem: TipoOrigem | null): string {
  return origem ? ROTULO_ORIGEM[origem] : "—";
}

export function EstadoTag({ rotulo }: { rotulo: Rotulo }) {
  return <span className={`tag dot ${rotulo.classe}`}>{rotulo.texto}</span>;
}

/** Data e hora em UTC, como o contrato grava, para a tela não mudar com o fuso de quem vê. */
export function instante(iso: string | null, segundos = true): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const txt = d.toLocaleString("pt-BR", {
    timeZone: "UTC",
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: segundos ? "2-digit" : undefined,
  });
  return `${txt} UTC`;
}

export function rotuloDoIntervalo(ms: number): string {
  if (!ms) return "Desligada";
  return ms < 1000 ? `${ms} ms` : `${ms / 1000} s`;
}
