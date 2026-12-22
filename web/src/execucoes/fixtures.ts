// Dados 100% sintéticos: domínios reservados (.test), ids inventados, nada de
// coleta real. A implementação não relê o relógio nem sorteia: o mesmo pedido
// produz sempre a mesma resposta.
import { ErroFonte, type FonteDeExecucoes } from "./fonte";
import {
  type AcaoDeTransicao,
  type DetalheDaExecucao,
  destinoDoPedido,
  type EventoDeExecucao,
  type Execucao,
  ehTerminal,
  type ItemDeTrabalho,
  type Orcamento,
} from "./tipos";

/** O RunEvent completo; a API de tarefas só devolve os campos de `EventoDeExecucao`. */
export interface EventoRegistrado extends EventoDeExecucao {
  event_id: string;
  tipo_execucao: "investigation_run";
  execucao_id: string;
}

/** Os itens das fixtures vêm no detalhe, completos; não há leitura por página. */
export type FonteDeFixtures = Required<Omit<FonteDeExecucoes, "itens">>;

export interface DadosDeFixture {
  execucoes: Execucao[];
  itens: ItemDeTrabalho[];
  eventos: EventoRegistrado[];
  orcamentos: Record<string, Orcamento>;
}

const T0 = "2026-01-10T10:00:00Z";

function execucao(
  id: string,
  extra: Partial<Execucao> & Pick<Execucao, "estado">,
): Execucao {
  return {
    investigation_run_id: id,
    tipo_origem: "avulsa",
    prospecting_run_id: null,
    criada_em: T0,
    iniciada_em: null,
    terminada_em: null,
    motivo: null,
    ...extra,
  };
}

function item(
  run: string,
  n: number,
  estado: ItemDeTrabalho["estado"],
  extra: Partial<ItemDeTrabalho> = {},
): ItemDeTrabalho {
  return {
    work_item_id: `${run}-i${n}`,
    investigation_run_id: run,
    acao: "investigar",
    recurso: `loja-${String(n).padStart(2, "0")}.exemplo.test`,
    escopo: "pagina-inicial",
    estado,
    tentativas: estado === "pendente" ? 0 : 1,
    limite_tentativas: 3,
    resultado_parcial: null,
    criado_em: T0,
    atualizado_em: "2026-01-10T10:05:00Z",
    ...extra,
  };
}

function evento(
  run: string,
  sequencia: number,
  nome: string,
  carga: Record<string, unknown> = {},
): EventoRegistrado {
  return {
    event_id: `${run}-e${sequencia}`,
    tipo_execucao: "investigation_run",
    execucao_id: run,
    sequencia,
    ts: `2026-01-10T10:0${sequencia}:00Z`,
    evento: nome,
    carga,
  };
}

/** `ex-rodando` repete o item 2 (mesma acao, recurso e escopo, outro registro). */
export const DADOS_PADRAO: DadosDeFixture = {
  execucoes: [
    execucao("ex-rodando", {
      estado: "rodando",
      iniciada_em: "2026-01-10T10:01:00Z",
    }),
    execucao("ex-pausada", {
      estado: "pausada",
      tipo_origem: "prospeccao",
      prospecting_run_id: "pr-01",
      iniciada_em: "2026-01-10T10:01:00Z",
    }),
    execucao("ex-na-fila", { estado: "na_fila" }),
    execucao("ex-concluida", {
      estado: "concluida",
      iniciada_em: "2026-01-10T10:01:00Z",
      terminada_em: "2026-01-10T10:30:00Z",
      motivo: "Meta atingida.",
    }),
    execucao("ex-falhou", {
      estado: "falhou",
      iniciada_em: "2026-01-10T10:01:00Z",
      terminada_em: "2026-01-10T10:12:00Z",
      motivo: "Orçamento esgotado antes da meta.",
    }),
  ],
  itens: [
    item("ex-rodando", 1, "concluido", {
      resultado_parcial: { achados: 2, observacao: "Texto sintético." },
    }),
    item("ex-rodando", 2, "em_execucao"),
    item("ex-rodando", 2, "pendente", {
      work_item_id: "ex-rodando-i2-repetido",
      atualizado_em: "2026-01-10T10:02:00Z",
    }),
    item("ex-rodando", 3, "pendente"),
    item("ex-rodando", 4, "falhou"),
    item("ex-pausada", 1, "concluido"),
    item("ex-pausada", 2, "pendente"),
    item("ex-concluida", 1, "concluido"),
    item("ex-concluida", 2, "concluido"),
    item("ex-falhou", 1, "falhou"),
    item("ex-falhou", 2, "cancelado"),
  ],
  eventos: [
    evento("ex-rodando", 1, "execucao_iniciada"),
    evento("ex-rodando", 2, "item_concluido", { fonte: "fonte-sintetica-a" }),
    evento("ex-rodando", 3, "item_concluido", { fonte: "fonte-sintetica-b" }),
    evento("ex-rodando", 4, "item_falhou", { fonte: "fonte-sintetica-a" }),
    evento("ex-pausada", 1, "execucao_pausada"),
  ],
  orcamentos: { "ex-rodando": { meta: 50, orcamento: 200, lidos: 4 } },
};

function copiar<T>(valor: T): T {
  return structuredClone(valor);
}

/** Fonte em memória sobre dados sintéticos; cada chamada começa do zero. */
export function criarFonteDeFixtures(
  dados: DadosDeFixture = DADOS_PADRAO,
): FonteDeFixtures {
  const estado = copiar(dados);
  let duplicadas = 0;

  function achar(id: string): Execucao {
    const encontrada = estado.execucoes.find(
      (e) => e.investigation_run_id === id,
    );
    if (!encontrada)
      throw new ErroFonte("nao_encontrada", "Execução não encontrada.");
    return encontrada;
  }

  /** Registra o evento e devolve o instante dele, que é o do término se a transição terminar a execução. */
  function registrar(id: string, nome: string): string {
    const seq = estado.eventos.filter((e) => e.execucao_id === id).length + 1;
    const ts = `2026-01-10T11:${String(seq % 60).padStart(2, "0")}:00Z`;
    estado.eventos.push({ ...evento(id, seq, nome), ts });
    return ts;
  }

  function pedir(acao: AcaoDeTransicao, id: string): Execucao {
    const alvo = achar(id);
    const destino = destinoDoPedido(acao, alvo.estado);
    if (!destino)
      throw new ErroFonte(
        "transicao_invalida",
        `Não dá para ${acao} uma execução em ${alvo.estado}.`,
      );
    alvo.estado = destino;
    const quando = registrar(id, `execucao_${destino}`);
    // execucao.md: terminada_em é obrigatório ao entrar num estado terminal.
    if (ehTerminal(destino)) alvo.terminada_em = quando;
    return copiar(alvo);
  }

  return {
    async listar() {
      return copiar(estado.execucoes);
    },
    async detalhar(id): Promise<DetalheDaExecucao> {
      return copiar({
        execucao: achar(id),
        itens: estado.itens.filter((i) => i.investigation_run_id === id),
        orcamento: estado.orcamentos[id] ?? null,
      });
    },
    async eventos(id, depoisDe = 0) {
      achar(id);
      return copiar(
        estado.eventos.filter(
          (e) => e.execucao_id === id && e.sequencia > depoisDe,
        ),
      );
    },
    async pausar(id) {
      return pedir("pausar", id);
    },
    async cancelar(id) {
      return pedir("cancelar", id);
    },
    async retomar(id) {
      return pedir("retomar", id);
    },
    async duplicar(id) {
      achar(id);
      duplicadas += 1;
      const nova = execucao(`${id}-copia-${duplicadas}`, { estado: "na_fila" });
      estado.execucoes.push(nova);
      return copiar(nova);
    },
  };
}
