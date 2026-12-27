import { useId } from "react";
import { LIMITE_MOTIVO, LIMITE_NOME, tamanho } from "./identidade";

export interface Texto {
  nome: string;
  motivo: string;
}

function Campo({
  rotulo,
  multiline = false,
  limite,
  valor,
  alterar,
}: {
  rotulo: string;
  multiline?: boolean;
  limite: number;
  valor: string;
  alterar: (valor: string) => void;
}) {
  const id = useId();
  const contador = tamanho(valor);
  const invalido = contador > limite || (valor.length > 0 && contador === 0);
  const Controle = multiline ? "textarea" : "input";
  return (
    <div>
      <label htmlFor={id}>{rotulo}</label>
      <Controle
        id={id}
        className="input"
        required
        autoComplete="off"
        spellCheck={false}
        value={valor}
        onChange={(e) => alterar(e.currentTarget.value)}
        aria-invalid={invalido}
        aria-describedby={`${id}-ajuda`}
      />
      <div id={`${id}-ajuda`} className="muted">
        {invalido && <strong>Use de 1 a {limite} caracteres. </strong>}
        {contador} de {limite}
      </div>
    </div>
  );
}

export function Campos({
  texto,
  editar,
}: {
  texto: Texto;
  editar: (texto: Texto) => void;
}) {
  return (
    <div className="site-campos">
      <Campo
        rotulo="Seu nome"
        valor={texto.nome}
        limite={LIMITE_NOME}
        alterar={(nome) => editar({ ...texto, nome })}
      />
      <Campo
        rotulo="Motivo"
        multiline
        valor={texto.motivo}
        limite={LIMITE_MOTIVO}
        alterar={(motivo) => editar({ ...texto, motivo })}
      />
    </div>
  );
}
