import { useCallback, useEffect, useRef, useState } from "react";
import { type CodigoErroFonte, ErroFonte, mensagemDoErro } from "./fonte";

export interface OpcoesDoRecurso<T> {
  /** Intervalo do polling em ms; nulo ou 0 desliga. */
  intervaloMs: number | null;
  /**
   * Junta a resposta ao que já existe. Com `combinar` a resposta é sempre
   * aplicada (juntar é idempotente); sem ele vale só a mais nova já emitida.
   */
  combinar?: (anterior: T | null, resposta: T) => T;
  /**
   * Diz, a cada resposta aplicada, que o recurso não muda mais: o polling não
   * agenda a próxima leitura. "Atualizar agora" e `recarregar` ainda leem.
   */
  parar?: (dados: T) => boolean;
}

export interface Recurso<T> {
  dados: T | null;
  erro: string | null;
  /** Código do erro quando a fonte o informou (ex.: `nao_encontrada`). */
  codigoDoErro: CodigoErroFonte | null;
  carregando: boolean;
  atualizadoEm: Date | null;
  recarregar: () => void;
  /** Aplica um resultado já conhecido (ex.: o de uma ação) e vence respostas mais antigas. */
  definir: (atualizar: (anterior: T | null) => T | null) => void;
}

/** O recurso diz que não muda mais (por exemplo, a execução terminou). */
function recursoParou<T>(dados: T | null, parar?: (dados: T) => boolean) {
  return dados !== null && (parar?.(dados) ?? false);
}

/**
 * Carrega e atualiza por polling. O próximo pedido só sai depois que o anterior
 * volta, então não há pedidos sobrepostos. Respostas fora de ordem não
 * desfazem o que já foi aplicado; falha mantém os últimos dados e mostra o erro.
 */
export function useRecurso<T>(
  buscar: (() => Promise<T>) | null,
  { intervaloMs, combinar, parar }: OpcoesDoRecurso<T>,
): Recurso<T> {
  const [dados, setDados] = useState<T | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [codigoDoErro, setCodigo] = useState<CodigoErroFonte | null>(null);
  const [carregando, setCarregando] = useState(buscar !== null);
  const [atualizadoEm, setAtualizadoEm] = useState<Date | null>(null);
  const atual = useRef<T | null>(null);
  const emitido = useRef(0);
  const aplicado = useRef(0);
  const emVoo = useRef(false);
  const repetir = useRef(false);
  const intervaloRef = useRef(intervaloMs);
  const vivo = useRef(true);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const buscarRef = useRef(buscar);
  buscarRef.current = buscar;
  const combinarRef = useRef(combinar);
  combinarRef.current = combinar;
  const pararRef = useRef(parar);
  pararRef.current = parar;

  const gravar = useCallback((novo: T | null) => {
    atual.current = novo;
    setDados(novo);
  }, []);

  const buscarUmaVez = useCallback(
    async (buscarAgora: () => Promise<T>) => {
      const ticket = ++emitido.current;
      try {
        const resposta = await buscarAgora();
        if (!vivo.current) return;
        const juntar = combinarRef.current;
        if (juntar) gravar(juntar(atual.current, resposta));
        else if (ticket > aplicado.current) {
          aplicado.current = ticket;
          gravar(resposta);
        }
        setErro(null);
        setCodigo(null);
        setAtualizadoEm(new Date());
      } catch (e) {
        if (!vivo.current) return;
        setErro(mensagemDoErro(e));
        setCodigo(e instanceof ErroFonte ? e.codigo : null);
      }
    },
    [gravar],
  );

  // Um pedido por vez. Um pedido novo durante outro vira uma repetição logo
  // depois, para nunca perder o que mudou enquanto o anterior voltava. O
  // próximo ciclo do polling só é agendado quando a fila esvazia.
  const carregar = useCallback(async () => {
    if (emVoo.current) {
      repetir.current = true;
      return;
    }
    const buscarAgora = buscarRef.current;
    if (!buscarAgora) return setCarregando(false);
    emVoo.current = true;
    clearTimeout(timer.current);
    do {
      repetir.current = false;
      await buscarUmaVez(buscarAgora);
    } while (repetir.current && vivo.current);
    emVoo.current = false;
    if (!vivo.current) return;
    setCarregando(false);
    if (intervaloRef.current && !recursoParou(atual.current, pararRef.current))
      timer.current = setTimeout(() => void carregar(), intervaloRef.current);
  }, [buscarUmaVez]);

  useEffect(() => {
    vivo.current = true;
    return () => {
      vivo.current = false;
      clearTimeout(timer.current);
    };
  }, []);

  // Muda o intervalo: reinicia o ciclo com a nova cadência.
  useEffect(() => {
    intervaloRef.current = intervaloMs;
    void carregar();
  }, [carregar, intervaloMs]);

  const definir = useCallback(
    (atualizar: (anterior: T | null) => T | null) => {
      aplicado.current = ++emitido.current;
      gravar(atualizar(atual.current));
    },
    [gravar],
  );

  const recarregar = useCallback(() => {
    void carregar();
  }, [carregar]);

  return {
    dados,
    erro,
    codigoDoErro,
    carregando,
    atualizadoEm,
    recarregar,
    definir,
  };
}
