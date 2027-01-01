import type { EvidenciaDoDossie } from "./dossie";
import { dia, enderecoWeb, TEXTO_BLOQUEADO, TEXTO_RESTRITO } from "./rotulos";

/** O endereço de origem inteiro; só `http` e `https` viram link. */
export function Endereco({ valor }: { valor: string }) {
  if (!enderecoWeb(valor)) return <span>{valor}</span>;
  return (
    <a href={valor} target="_blank" rel="noreferrer">
      {valor}
      <span className="sr-only"> (abre em outra aba)</span>
    </a>
  );
}

/** O trecho e a procedência; o bloqueado e o restrito dizem só isso. */
export function ConteudoDaEvidencia({ e }: { e: EvidenciaDoDossie }) {
  return (
    <>
      {e.contato_bloqueado ? (
        <p className="muted">{TEXTO_BLOQUEADO}</p>
      ) : e.restrita ? (
        <p className="muted">{TEXTO_RESTRITO}</p>
      ) : (
        <blockquote className="emp-trecho">{e.trecho}</blockquote>
      )}
      <p className="emp-procedencia">
        {e.endereco !== null && <Endereco valor={e.endereco} />}
        {e.endereco !== null && " · "}coletada em{" "}
        <time dateTime={e.coletada_em}>{dia(e.coletada_em)}</time>
        {!e.sustenta && " · não sustenta a afirmação"}
        {e.substituida && " · substituída por uma coleta mais nova"}
      </p>
    </>
  );
}

export function Evidencias({
  evidencias,
  de,
}: {
  evidencias: readonly EvidenciaDoDossie[];
  /** O que a evidência comprova, para quem ouve a lista de botões. */
  de: string;
}) {
  if (evidencias.length === 0)
    return <p className="muted">Sem evidência gravada.</p>;
  return (
    <details className="emp-evidencias">
      <summary>
        Ver evidência ({evidencias.length})
        <span className="sr-only"> de {de}</span>
      </summary>
      <ul className="emp-itens">
        {evidencias.map((e) => (
          <li key={e.evidence_id}>
            <ConteudoDaEvidencia e={e} />
          </li>
        ))}
      </ul>
    </details>
  );
}
