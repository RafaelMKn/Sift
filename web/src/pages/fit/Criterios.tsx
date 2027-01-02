// Resultado por critério: painel do Fit, página da loja e página da empresa (issue 589, seção 2).
// O texto que veio do site entra como texto; só o endereço http(s) da página vira link.
import { Fragment, type ReactNode } from "react";
import type { CriterioDoFit } from "../../api";
import { Endereco } from "../../empresas/Evidencias";
import "./Criterios.css";

const SITUACOES: Record<
  string,
  { texto: string; classe: string; traco: string }
> = {
  atende: { texto: "Atende", classe: "ok", traco: "M5 12.5l4.5 4.5L19 7.5" },
  nao_atende: {
    texto: "Não atende",
    classe: "err",
    traco: "M7 7l10 10M17 7L7 17",
  },
  sem_informacao: {
    texto: "Sem informação",
    classe: "neutral",
    traco: "M9 9a3 3 0 1 1 4.4 2.6c-.9.5-1.4 1.1-1.4 2.1v.4M12 18v.01",
  },
};

/** Texto e ícone: a cor só reforça. */
function Situacao({ codigo }: { codigo: string }) {
  const situacao = SITUACOES[codigo];
  if (!situacao) return <span className="tag neutral">{codigo}</span>;
  return (
    <span className={`tag ${situacao.classe}`}>
      <svg
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <path d={situacao.traco} />
      </svg>
      {situacao.texto}
    </span>
  );
}

export interface ResultadoDoCriterio {
  numero: number;
  texto: string;
  situacao: string;
  /** Trecho e endereço; cada tela monta a sua a partir do dado que recebe. */
  prova: ReactNode;
}

export function ResultadosDosCriterios({
  resultados,
  rotulo,
}: {
  resultados: readonly ResultadoDoCriterio[];
  rotulo: string;
}) {
  if (resultados.length === 0) return null;
  return (
    <ol className="criterios" aria-label={rotulo}>
      {resultados.map((r) => (
        <li key={r.numero}>
          <p className="criterio-topo">
            <span className="criterio-texto">{r.texto}</span>
            <Situacao codigo={r.situacao} />
          </p>
          {r.prova}
        </li>
      ))}
    </ol>
  );
}

/** Critério sem informação não tem trecho. */
function Prova({ criterio }: { criterio: CriterioDoFit }) {
  if (criterio.situacao === "sem_informacao" || !criterio.trecho) return null;
  return (
    <>
      <blockquote>“{criterio.trecho}”</blockquote>
      {criterio.fonte && (
        <p className="criterio-fonte">
          <Endereco valor={criterio.fonte} />
        </p>
      )}
    </>
  );
}

export function doRegistro(
  criterios: readonly CriterioDoFit[],
): ResultadoDoCriterio[] {
  return criterios.map((c) => ({
    numero: c.numero,
    texto: c.texto,
    situacao: c.situacao,
    prova: <Prova criterio={c} />,
  }));
}

/** Os critérios da oferta, na ordem dela, quando não há resultado para mostrar. */
export function CriteriosDaOferta({
  criterios,
}: {
  criterios: readonly string[];
}) {
  return (
    <dl className="fit-crit">
      {criterios.map((texto, i) => (
        <Fragment key={texto}>
          <dt>{i + 1}</dt>
          <dd>{texto}</dd>
        </Fragment>
      ))}
    </dl>
  );
}
