import { useState } from "react";
import { api, type Tarefa } from "../../api";
import { useTarefa } from "../../hooks";

/** Progresso de uma tarefa de lote em andamento. */
export function ProgressoLote({
  id,
  aoTerminar,
  aoFechar,
}: {
  id: string;
  aoTerminar: (t: Tarefa) => void;
  aoFechar: () => void;
}) {
  const t = useTarefa(id, aoTerminar);
  const pct =
    t && t.total > 0
      ? Math.min(100, Math.round((t.feitos / t.total) * 100))
      : 0;
  const falhou = t?.estado === "falhou";
  return (
    <div
      className={`fila-prog${falhou ? " erro" : ""}`}
      role="status"
      aria-live="polite"
    >
      <div className="fila-prog-topo">
        <b>
          {falhou
            ? "O processamento falhou"
            : t?.estado === "concluida"
              ? "Processamento concluído"
              : "Processando a planilha"}
        </b>
        {t && t.total > 0 && (
          <span className="num muted">
            {t.feitos}/{t.total}
          </span>
        )}
      </div>
      <div className="fila-prog-barra" aria-hidden="true">
        <i style={{ width: `${pct}%` }} />
      </div>
      <p className={`fila-prog-etapa${falhou || t?.aviso ? " inteira" : ""}`}>
        {falhou
          ? t?.erro || "Erro sem detalhe"
          : t?.aviso || t?.etapa || "Iniciando…"}
      </p>
      {(falhou || (t?.estado === "concluida" && t.aviso)) && (
        <button type="button" className="btn sm ghost" onClick={aoFechar}>
          Fechar
        </button>
      )}
    </div>
  );
}

/** Dispara o processamento da planilha do kit. Em erro (ex.: 409, lote já rodando) chama aoErro
 *  para quem chamou recarregar a lista de tarefas e acompanhar o lote existente. */
export function useDisparoLote(
  aoCriar: (id: string) => void,
  aoErro?: () => void,
) {
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  function disparar() {
    setEnviando(true);
    setErro(null);
    api
      .processarPlanilha()
      .then((t) => aoCriar(t.id))
      .catch((e: Error) => {
        setErro(e.message);
        aoErro?.();
      })
      .finally(() => setEnviando(false));
  }
  return { disparar, enviando, erro };
}
