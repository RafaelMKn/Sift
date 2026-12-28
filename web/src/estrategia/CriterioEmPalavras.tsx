// Um critério como a pessoa o lê: a frase primeiro e, ao lado, o código gravado.
import { Fragment } from "react";
import { fraseDoCriterio } from "./criterios";

/**
 * O código com o texto exato e quebra de linha permitida depois de `:` e `,`: uma lista longa
 * muda de linha entre os valores, sem partir nenhum.
 */
export function Codigo({
  texto,
  className,
}: {
  texto: string;
  className?: string;
}) {
  return (
    <code className={className}>
      {texto.split(/(?<=[:,])/).map((parte, i) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: pedaços de um texto, sem ordem própria
        <Fragment key={i}>
          {parte}
          <wbr />
        </Fragment>
      ))}
    </code>
  );
}

export function CriterioEmPalavras({ criterio }: { criterio: string }) {
  const frase = fraseDoCriterio(criterio);
  return (
    <>
      {frase && (
        <>
          <span>{frase}</span>{" "}
        </>
      )}
      <Codigo texto={criterio} className={frase ? "est-codigo" : undefined} />
    </>
  );
}
