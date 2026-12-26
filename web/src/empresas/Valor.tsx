import {
  dia,
  enderecoWeb,
  ROTULO_ESTADO,
  rotuloDaFonte,
  TEXTO_RESTRITO,
} from "./rotulos";
import type { Campo, Estado, Leitura } from "./tipos";

/** Na lista cabem poucos valores; a página da empresa mostra todos. */
const VALORES_NA_LISTA = 3;

export function EstadoTag({ estado }: { estado: Estado }) {
  const { texto, classe } = ROTULO_ESTADO[estado];
  return <span className={`tag dot ${classe}`}>{texto}</span>;
}

/** Só `http` e `https` viram link; qualquer outro valor é texto. */
function TextoOuLink({ valor, texto }: { valor: string; texto: string }) {
  const endereco = enderecoWeb(valor);
  if (!endereco) return texto;
  return (
    <a href={endereco.href} target="_blank" rel="noreferrer">
      {texto}
      <span className="sr-only"> (abre em outra aba)</span>
    </a>
  );
}

/** A data da leitura ou, sem ela, a de gravação. */
export function Quando({
  lidoEm = null,
  gravadoEm,
}: {
  lidoEm?: string | null;
  gravadoEm: string;
}) {
  const quando = lidoEm ?? gravadoEm;
  return (
    <>
      {lidoEm ? "lido em " : "gravado em "}
      <time dateTime={quando}>{dia(quando)}</time>
    </>
  );
}

/** De onde o valor veio e quando. */
export function Procedencia({
  leitura,
  comLink = false,
}: {
  leitura: Leitura;
  comLink?: boolean;
}) {
  const { fonte } = leitura;
  const texto = rotuloDaFonte(fonte);
  return (
    <span className="emp-procedencia">
      {comLink ? <TextoOuLink valor={fonte ?? ""} texto={texto} /> : texto} ·{" "}
      <Quando lidoEm={leitura.lido_em} gravadoEm={leitura.gravado_em} />
    </span>
  );
}

function ValorLido({
  leitura,
  formatar,
  resumido,
  deQuem,
}: {
  leitura: Leitura;
  formatar: (valor: string) => string;
  resumido: boolean;
  deQuem?: (valor: string) => string;
}) {
  const { valor, desatualizada } = leitura;
  return (
    <span className="emp-leitura">
      {valor !== null && (
        <span className="emp-texto">
          {resumido ? (
            formatar(valor)
          ) : (
            <TextoOuLink valor={valor} texto={formatar(valor)} />
          )}
        </span>
      )}
      {valor !== null && deQuem && (
        <span className="emp-rotulo">{deQuem(valor)}</span>
      )}
      {desatualizada && <EstadoTag estado="desatualizado" />}
      <Procedencia leitura={leitura} comLink={!resumido} />
    </span>
  );
}

const comoVeio = (valor: string) => valor;

/**
 * Um campo com o estado escrito por extenso, cada valor com a fonte e a data. Sem
 * leitura, diz que não foi informado; de fonte restrita, diz isso e não mostra o
 * valor; em conflito, mostra todos os valores.
 */
export function ValorDoCampo({
  campo,
  formatar = comoVeio,
  resumido = false,
  deQuem,
}: {
  campo: Campo;
  formatar?: (valor: string) => string;
  resumido?: boolean;
  /** De quem é cada valor, quando a empresa tem mais de um. */
  deQuem?: (valor: string) => string;
}) {
  const { estado, leituras } = campo;
  if (estado === "ausente")
    return <span className="emp-ausente">{ROTULO_ESTADO.ausente.texto}</span>;
  const mostradas = resumido ? leituras.slice(0, VALORES_NA_LISTA) : leituras;
  const resto = leituras.length - mostradas.length;
  return (
    <span className="emp-valor">
      {(estado === "conflitante" || estado === "restrito") && (
        <EstadoTag estado={estado} />
      )}
      {estado === "restrito" && <span className="muted">{TEXTO_RESTRITO}</span>}
      {mostradas.map((l) => (
        <ValorLido
          key={JSON.stringify([l.fonte, l.valor, l.lido_em])}
          leitura={l}
          formatar={formatar}
          resumido={resumido}
          deQuem={deQuem}
        />
      ))}
      {resto > 0 && (
        <span className="muted">e mais {resto} na página da empresa</span>
      )}
    </span>
  );
}
