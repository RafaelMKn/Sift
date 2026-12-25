import { type MouseEvent, useEffect, useRef, useState } from "react";
import { semRepeticao } from "./teclado";
import {
  type AcaoDeControle,
  type EstadoMonitorado,
  podeExecutar,
} from "./tipos";

/** O que os controles comandam: muda só o nome que aparece nos textos. */
export type AssuntoDosControles = "execução" | "investigação";

const rotuloDaAcao = (
  acao: AcaoDeControle,
  assunto: AssuntoDosControles,
): string =>
  ({
    pausar: "Pausar",
    cancelar: `Cancelar ${assunto}`,
    retomar: "Retomar",
    duplicar: "Duplicar pesquisa",
  })[acao];

const ORDEM: readonly AcaoDeControle[] = [
  "pausar",
  "retomar",
  "cancelar",
  "duplicar",
];

/** A releitura pode remover o botão depois que o pedido já devolveu o foco a ele. */
function preservarFoco(botao: HTMLButtonElement | null) {
  if (!botao) return;
  return () => {
    if (document.activeElement === botao) botao.closest("fieldset")?.focus();
  };
}

/**
 * Os quatro controles. Enquanto um pedido não volta, todos ficam desabilitados
 * e um segundo clique é ignorado mesmo antes de a tela redesenhar; os cliques
 * seguintes de um duplo clique também, mesmo que o pedido volte na hora, e a
 * repetição de uma tecla segurada não é ação nova. Depois de duplicar, o foco é
 * da tela (vai ao resultado), e nunca de outro controle. Cancelar
 * não tem volta e pede uma confirmação, que vale para o estado em que foi aberta:
 * se uma releitura trouxer um estado em que cancelar não vale mais, a confirmação
 * fecha com um aviso e nenhum pedido sai.
 */
export function Controles({
  estado,
  aoPedir,
  acoes = ORDEM,
  assunto = "execução",
}: {
  estado: EstadoMonitorado;
  aoPedir: (acao: AcaoDeControle) => Promise<void>;
  /** Os controles que a fonte oferece; os outros nem aparecem. */
  acoes?: readonly AcaoDeControle[];
  assunto?: AssuntoDosControles;
}) {
  const [pedindo, setPedindo] = useState<AcaoDeControle | null>(null);
  const [confirmando, setConfirmando] = useState(false);
  const [mudou, setMudou] = useState(false);
  const trava = useRef(false);
  const confirmar = useRef<HTMLButtonElement>(null);
  const grupo = useRef<HTMLFieldSetElement>(null);
  const devolverFoco = useRef(false);

  const voltarAoCancelar = useRef(false);

  // A confirmação só existe enquanto cancelar vale no estado atual: sem isto, um
  // estado novo (ex.: concluída) deixaria o botão de confirmar vivo e o servidor
  // recusaria o pedido com 409.
  const invalidada = confirmando && !podeExecutar("cancelar", estado);
  const confirmacaoAberta = confirmando && !invalidada;

  useEffect(() => {
    if (!invalidada) return;
    setConfirmando(false);
    setMudou(true);
    devolverFoco.current = true;
  }, [invalidada]);

  useEffect(() => {
    if (confirmando) confirmar.current?.focus();
    else if (voltarAoCancelar.current) {
      voltarAoCancelar.current = false;
      grupo.current
        ?.querySelector<HTMLButtonElement>('[data-acao="cancelar"]')
        ?.focus();
    }
  }, [confirmando]);

  // Botão desabilitado (ou a confirmação que fechou) perde o foco; ao fim do pedido
  // ou do fechamento ele volta para o primeiro controle que ainda vale (ou para o
  // grupo), em vez de cair no corpo da página.
  useEffect(() => {
    if (pedindo !== null || confirmando || !devolverFoco.current) return;
    devolverFoco.current = false;
    const livre = grupo.current?.querySelector<HTMLButtonElement>(
      "button:not(:disabled)",
    );
    (livre ?? grupo.current)?.focus();
  }, [pedindo, confirmando]);

  async function pedir(acao: AcaoDeControle) {
    if (trava.current || !podeExecutar(acao, estado)) return;
    trava.current = true;
    devolverFoco.current = acao !== "duplicar";
    setConfirmando(false);
    setPedindo(acao);
    try {
      await aoPedir(acao);
    } finally {
      trava.current = false;
      setPedindo(null);
    }
  }

  // O segundo clique de um duplo clique (detail > 1) é do mesmo gesto: sem isto,
  // uma fonte que responde na hora solta a trava entre os dois cliques.
  const repeticao = (e: MouseEvent) => e.detail > 1;

  function clicar(acao: AcaoDeControle, e: MouseEvent) {
    if (repeticao(e)) return;
    setMudou(false);
    if (acao === "cancelar") setConfirmando(true);
    else void pedir(acao);
  }

  if (confirmacaoAberta) {
    return (
      <fieldset className="exec-controles">
        <legend>Cancelar esta {assunto}? Não há como desfazer.</legend>
        <button
          ref={confirmar}
          type="button"
          className="btn danger sm"
          onKeyDown={semRepeticao}
          onClick={(e) => {
            if (!repeticao(e)) void pedir("cancelar");
          }}
        >
          Confirmar cancelamento
        </button>
        <button
          type="button"
          className="btn ghost sm"
          onKeyDown={semRepeticao}
          onClick={() => {
            voltarAoCancelar.current = true;
            setConfirmando(false);
          }}
        >
          Manter {assunto}
        </button>
      </fieldset>
    );
  }

  return (
    <fieldset ref={grupo} tabIndex={-1} className="exec-controles">
      <legend className="sr-only">Controles da {assunto}</legend>
      {ORDEM.filter((acao) => acoes.includes(acao)).map((acao) => (
        <button
          key={acao}
          ref={preservarFoco}
          type="button"
          data-acao={acao}
          className={`btn sm ${acao === "cancelar" ? "danger" : "ghost"}`}
          disabled={pedindo !== null || !podeExecutar(acao, estado)}
          aria-busy={pedindo === acao}
          onKeyDown={semRepeticao}
          onClick={(e) => clicar(acao, e)}
        >
          {rotuloDaAcao(acao, assunto)}
          {pedindo === acao && "…"}
        </button>
      ))}
      {mudou && (
        <p role="status" className="muted">
          O estado da {assunto} mudou e a confirmação foi fechada: cancelar não
          vale mais nesse estado.
        </p>
      )}
    </fieldset>
  );
}
