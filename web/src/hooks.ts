import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Tarefa } from "./api";

/** Carrega dados de uma função assíncrona; `recarregar` refaz a chamada. */
export function useCarregar<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [dados, setDados] = useState<T | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [carregando, setCarregando] = useState(true);
  const pedido = useRef(0);
  const recarregar = useCallback(() => {
    const versao = ++pedido.current;
    setCarregando(true);
    setErro(null);
    fn()
      .then((d) => {
        if (versao !== pedido.current) return;
        setDados(d);
        setErro(null);
      })
      .catch((e: Error) => {
        if (versao === pedido.current) setErro(e.message);
      })
      .finally(() => {
        if (versao === pedido.current) setCarregando(false);
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
    // biome-ignore lint/correctness/useExhaustiveDependencies: dependências repassadas pelo chamador do hook
  }, deps);
  useEffect(() => {
    recarregar();
    return () => {
      pedido.current += 1;
    };
  }, [recarregar]);
  return { dados, erro, carregando, recarregar };
}

/** Acompanha uma tarefa do back até concluir ou falhar (polling a cada 1,5 s). */
export function useTarefa(id: string | null, aoTerminar?: (t: Tarefa) => void) {
  const [tarefa, setTarefa] = useState<Tarefa | null>(null);
  const cb = useRef(aoTerminar);
  cb.current = aoTerminar;
  useEffect(() => {
    if (!id) {
      setTarefa(null);
      return;
    }
    let vivo = true;
    let timer: ReturnType<typeof setTimeout>;
    const tick = () =>
      api
        .tarefa(id)
        .then((t) => {
          if (!vivo) return;
          setTarefa(t);
          if (t.estado === "concluida" || t.estado === "falhou")
            cb.current?.(t);
          else timer = setTimeout(tick, 1500);
        })
        .catch(() => {
          if (vivo) timer = setTimeout(tick, 3000);
        });
    tick();
    return () => {
      vivo = false;
      clearTimeout(timer);
    };
  }, [id]);
  return tarefa;
}
