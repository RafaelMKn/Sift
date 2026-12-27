import {
  type FormEvent,
  type ReactNode,
  type RefObject,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";
import "./Listas.css";

export type Destino = RefObject<HTMLElement | null>;

/**
 * Confirmação em diálogo nativo. O erro aparece dentro dele, sem apagar o que a
 * pessoa escolheu. Cancelar devolve o foco a quem abriu; concluir o leva ao
 * `destino`, porque quem abriu pode sumir na releitura.
 */
export function Dialogo({
  titulo,
  confirmar,
  perigo = false,
  impedido = false,
  destino,
  aoConfirmar,
  aoFalhar,
  aoFechar,
  children,
}: {
  titulo: string;
  confirmar: string;
  perigo?: boolean;
  /** Falta escolher algo: o botão de confirmar não envia. */
  impedido?: boolean;
  destino: Destino;
  aoConfirmar: () => Promise<void>;
  /** O pedido pode ter sido gravado mesmo com erro: quem chama relê a tela. */
  aoFalhar?: () => void;
  aoFechar: () => void;
  children: ReactNode;
}) {
  const id = useId();
  const dialogo = useRef<HTMLDialogElement>(null);
  const cancelar = useRef<HTMLButtonElement>(null);
  const emCurso = useRef(false);
  const concluiu = useRef(false);
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<{ texto: string; vez: number } | null>(null);
  const alvo = useRef(destino);
  alvo.current = destino;

  useEffect(() => {
    const d = dialogo.current;
    const abriu = document.activeElement as HTMLElement | null;
    if (d && !d.open) {
      if (typeof d.showModal === "function") d.showModal();
      else d.setAttribute("open", "");
    }
    cancelar.current?.focus();
    return () => {
      if (d?.open && typeof d.close === "function") d.close();
      const volta =
        !concluiu.current && abriu?.isConnected ? abriu : alvo.current.current;
      volta?.focus({ preventScroll: true });
    };
  }, []);

  function fechar() {
    if (!emCurso.current) aoFechar();
  }

  async function enviar(evento: FormEvent) {
    evento.preventDefault();
    if (emCurso.current || impedido) return;
    emCurso.current = true;
    setEnviando(true);
    setErro(null);
    try {
      await aoConfirmar();
      concluiu.current = true;
      aoFechar();
    } catch (e) {
      setErro((antes) => ({
        texto: (e as Error).message,
        vez: (antes?.vez ?? 0) + 1,
      }));
      aoFalhar?.();
    } finally {
      emCurso.current = false;
      setEnviando(false);
    }
  }

  return (
    <dialog
      ref={dialogo}
      className="listas-dialogo"
      aria-labelledby={id}
      onCancel={(e) => {
        e.preventDefault();
        fechar();
      }}
      onKeyDown={(e) => {
        if (e.key !== "Escape") return;
        e.preventDefault();
        fechar();
      }}
    >
      <form onSubmit={enviar}>
        <h2 id={id}>{titulo}</h2>
        {children}
        {erro && (
          <p key={erro.vez} className="listas-falha" role="alert">
            {erro.texto}
          </p>
        )}
        <div className="listas-acoes">
          <button
            type="submit"
            className={perigo ? "btn danger" : "btn"}
            aria-disabled={enviando || impedido}
          >
            {enviando ? "Enviando…" : confirmar}
          </button>
          <button
            ref={cancelar}
            type="button"
            className="btn ghost"
            aria-disabled={enviando}
            onClick={fechar}
          >
            Cancelar
          </button>
        </div>
      </form>
    </dialog>
  );
}

/** Um código da lista fechada, escolhido pelo rótulo. */
export function Escolha<T extends string>({
  rotulo,
  opcoes,
  valor,
  aoMudar,
}: {
  rotulo: string;
  opcoes: Record<T, string>;
  valor: T;
  aoMudar: (valor: T) => void;
}) {
  return (
    <label className="listas-campo">
      {rotulo}
      <select
        className="input"
        value={valor}
        onChange={(e) => aoMudar(e.target.value as T)}
      >
        {(Object.entries(opcoes) as [T, string][]).map(([codigo, texto]) => (
          <option key={codigo} value={codigo}>
            {texto}
          </option>
        ))}
      </select>
    </label>
  );
}
