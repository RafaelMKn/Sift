import { type ReactNode, useEffect, useRef, useState } from "react";
import { semRepeticao } from "../execucoes/teclado";

interface Props {
  titulo: string;
  texto: string;
  enviando: boolean;
  /** A prévia mostrada já não vale: confirmar não envia. */
  invalida?: boolean;
  /** Muda quando o foco deve voltar para a confirmação. */
  refocar?: number;
  /** Sem campo de nome: o foco vai para o botão de confirmar. */
  semNome?: boolean;
  /** O texto do botão que confirma. */
  confirmar?: string;
  /** Confirmar apaga algo: o botão avisa pela cor. */
  apaga?: boolean;
  aoConfirmar: (autor: string) => void;
  aoCancelar: () => void;
  /** O que o rascunho muda, antes de confirmar. */
  previa?: ReactNode;
}

export function Confirmacao(props: Props) {
  const { titulo, enviando, semNome } = props;
  const [autor, setAutor] = useState("");
  const campo = useRef<HTMLInputElement>(null);
  const botao = useRef<HTMLButtonElement>(null);
  // biome-ignore lint/correctness/useExhaustiveDependencies: `refocar` pede o foco de novo
  useEffect(() => (campo.current ?? botao.current)?.focus(), [props.refocar]);
  const pronto = semNome || autor.trim() !== "";

  return (
    <form
      className="est-confirmacao"
      aria-label={titulo}
      onSubmit={(e) => {
        e.preventDefault();
        if (pronto) props.aoConfirmar(autor.trim());
      }}
    >
      <h3>{titulo}</h3>
      <p>{props.texto}</p>
      {props.previa}
      {!semNome && (
        <label className="est-campo">
          Seu nome (fica registrado com a data)
          <input
            ref={campo}
            className="input"
            value={autor}
            maxLength={200}
            required
            autoComplete="name"
            onChange={(e) => setAutor(e.target.value)}
          />
        </label>
      )}
      <div className="est-acoes">
        <button
          ref={botao}
          className={props.apaga ? "btn danger" : "btn"}
          type="submit"
          disabled={!pronto}
          aria-disabled={enviando || props.invalida}
          // O gesto que abriu a confirmação não confirma: nem o Enter segurado,
          // nem o segundo clique do duplo clique (detail > 1).
          onKeyDown={semRepeticao}
          onClick={(e) => {
            if (e.detail > 1) e.preventDefault();
          }}
        >
          {props.confirmar ?? "Confirmar ativação"}
        </button>
        <button
          className="btn ghost"
          type="button"
          disabled={enviando}
          onClick={props.aoCancelar}
        >
          Cancelar
        </button>
      </div>
    </form>
  );
}
