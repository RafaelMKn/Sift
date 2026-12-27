// O campo `analise` do bloco da investigação (issue 512). A análise é outra execução, que começa
// depois de uma investigação concluída com a leitura de sites ligada. A leitura não falha, como a
// do resto do bloco, e a regra de quando a tela para de consultar fica aqui.
import { conhecido, ehObjeto, type Objeto, textoLimpo } from "./resposta";
import {
  ESTADO_DESCONHECIDO,
  ESTADOS_EXECUCAO,
  type EstadoMonitorado,
  ehTerminal,
} from "./tipos";

export interface PassoDaAnalise {
  /** Identifica o item na tela; nunca é mostrada. */
  chave: string;
  passo: string;
  estado: string;
  codigo: string | null;
}

export interface OfertaDaAnalise {
  chave: string;
  estado: string;
  motivos: string[];
  codigo_da_ia: string | null;
}

export interface Analise {
  estado: EstadoMonitorado;
  situacao_do_alvo: string | null;
  situacao_do_site: string | null;
  /** Só os passos encerrados, na ordem em que a análise os fez. */
  passos: PassoDaAnalise[];
  ofertas: OfertaDaAnalise[];
}

const objetos = (valor: unknown): Objeto[] =>
  Array.isArray(valor) ? valor.filter(ehObjeto) : [];

const textos = (valor: unknown): string[] =>
  Array.isArray(valor) ? valor.flatMap((v) => textoLimpo(v) ?? []) : [];

function lerPassos(valor: unknown): PassoDaAnalise[] {
  return objetos(valor).flatMap((item, posicao) => {
    const passo = textoLimpo(item.passo);
    if (passo === null) return [];
    return {
      chave: `passo-${posicao}`,
      passo,
      estado: textoLimpo(item.estado) ?? ESTADO_DESCONHECIDO,
      codigo: textoLimpo(item.codigo),
    };
  });
}

const lerOfertas = (valor: unknown): OfertaDaAnalise[] =>
  objetos(valor).map((item, posicao) => ({
    chave: `oferta-${posicao}`,
    estado: textoLimpo(item.estado) ?? ESTADO_DESCONHECIDO,
    motivos: textos(item.motivos),
    codigo_da_ia: textoLimpo(item.codigo_da_ia),
  }));

/** A análise da investigação, ou nulo se ela ainda não existe. */
export function lerAnalise(valor: unknown): Analise | null {
  if (!ehObjeto(valor)) return null;
  return {
    estado: conhecido(ESTADOS_EXECUCAO, valor.estado) ?? ESTADO_DESCONHECIDO,
    situacao_do_alvo: textoLimpo(valor.situacao_do_alvo),
    situacao_do_site: textoLimpo(valor.situacao_do_site),
    passos: lerPassos(valor.passos),
    ofertas: lerOfertas(valor.ofertas),
  };
}

/** Quanto a tela espera a análise aparecer depois do fim da investigação. */
export const ESPERA_PELA_ANALISE_MS = 5 * 60 * 1000;

export type SituacaoDaAnalise =
  | "antes_do_fim"
  | "sem_conclusao"
  | "aguardando"
  | "leitura_desligada"
  | "nao_apareceu"
  | "em_andamento"
  | "encerrada";

export interface EsperaDaAnalise {
  /** `leitura_ativa` do servidor; nulo quando a tela não sabe. */
  leituraAtiva: boolean | null;
  /** A espera de cinco minutos acabou sem análise. */
  vencida: boolean;
}

export function situacaoDaAnalise(
  estado: EstadoMonitorado,
  analise: Analise | null,
  { leituraAtiva, vencida }: EsperaDaAnalise,
): SituacaoDaAnalise {
  if (!ehTerminal(estado)) return "antes_do_fim";
  if (analise !== null)
    return ehTerminal(analise.estado) ? "encerrada" : "em_andamento";
  if (estado !== "concluida") return "sem_conclusao";
  if (leituraAtiva === false) return "leitura_desligada";
  return vencida ? "nao_apareceu" : "aguardando";
}

/** A análise ainda pode mudar, então a tela continua consultando. */
export const analiseAindaMuda = (situacao: SituacaoDaAnalise): boolean =>
  situacao === "antes_do_fim" ||
  situacao === "aguardando" ||
  situacao === "em_andamento";

/**
 * Conta a espera pela análise de cada investigação e diz se ela venceu. Quem vê a investigação
 * terminar conta a partir daí. Quem já a abre terminada usa também a data do fim que o servidor
 * informou; se ela não servir, vale a contagem da própria tela.
 */
export function criarEsperaPelaAnalise() {
  const vistas = new Map<string, { antesDoFim: boolean; fim: number | null }>();
  return (
    id: string,
    estado: EstadoMonitorado,
    terminadaEm: string | null,
  ): boolean => {
    const vista = vistas.get(id) ?? { antesDoFim: false, fim: null };
    vistas.set(id, vista);
    if (!ehTerminal(estado)) {
      vista.antesDoFim = true;
      vista.fim = null;
      return false;
    }
    vista.fim ??= Date.now();
    if (Date.now() - vista.fim >= ESPERA_PELA_ANALISE_MS) return true;
    if (vista.antesDoFim) return false;
    return Date.now() - Date.parse(terminadaEm ?? "") >= ESPERA_PELA_ANALISE_MS;
  };
}
