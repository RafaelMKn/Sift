import { type MouseEvent, useRef, useState } from "react";

/**
 * Trava de pedido único das ações que criam algo (criar a prévia, selecionar, duplicar).
 * Um segundo clique é ignorado em três casos: enquanto o pedido não volta, depois que ele
 * deu certo e no segundo clique de um duplo clique (`detail > 1`), mesmo que a fonte responda
 * na hora e solte a trava entre os dois cliques do mesmo gesto (L-071).
 */
export function useEnvioUnico() {
  const trava = useRef(false);
  const concluido = useRef(false);
  const [ocupado, setOcupado] = useState(false);

  async function enviar(
    acao: (concluir: () => void) => Promise<void>,
    aoFalhar: (erro: unknown) => void | Promise<void>,
  ) {
    if (trava.current || concluido.current) return;
    trava.current = true;
    setOcupado(true);
    try {
      await acao(() => {
        concluido.current = true;
      });
    } catch (e) {
      await aoFalhar(e);
    } finally {
      trava.current = false;
      setOcupado(false);
    }
  }

  /** O manipulador de clique que ignora o segundo clique de um duplo clique. */
  const gesto = (acao: () => void) => (e: MouseEvent) => {
    if (e.detail <= 1) acao();
  };

  return { ocupado, enviar, gesto };
}
