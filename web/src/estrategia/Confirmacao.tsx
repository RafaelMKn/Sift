import { useEffect, useRef, useState } from "react";

interface Props {
  titulo: string;
  texto: string;
  enviando: boolean;
  aoConfirmar: (autor: string) => void;
  aoCancelar: () => void;
}

export function Confirmacao(props: Props) {
  const { titulo, enviando } = props;
  const [autor, setAutor] = useState("");
  const campo = useRef<HTMLInputElement>(null);
  useEffect(() => campo.current?.focus(), []);

  return (
    <form
      className="est-confirmacao"
      aria-label={titulo}
      onSubmit={(e) => {
        e.preventDefault();
        if (autor.trim()) props.aoConfirmar(autor.trim());
      }}
    >
      <h3>{titulo}</h3>
      <p>{props.texto}</p>
      <p className="muted">
        A prévia de quantas empresas entram e quantas saem ainda não está
        disponível.
      </p>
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
      <div className="est-acoes">
        <button
          className="btn"
          type="submit"
          disabled={!autor.trim()}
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
