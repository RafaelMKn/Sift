import { type ReactNode, useEffect, useRef, useState } from "react";

interface Props {
  titulo: string;
  texto: string;
  enviando: boolean;
  /** Sem campo de nome: o foco vai para o botão de confirmar. */
  semNome?: boolean;
  aoConfirmar: (autor: string) => void;
  aoCancelar: () => void;
  /** O que o rascunho muda, antes de confirmar. */
  previa: ReactNode;
}

export function Confirmacao(props: Props) {
  const { titulo, enviando, semNome } = props;
  const [autor, setAutor] = useState("");
  const campo = useRef<HTMLInputElement>(null);
  const confirmar = useRef<HTMLButtonElement>(null);
  useEffect(() => (campo.current ?? confirmar.current)?.focus(), []);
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
          ref={confirmar}
          className="btn"
          type="submit"
          disabled={!pronto}
          aria-disabled={enviando}
        >
          Confirmar ativação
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
