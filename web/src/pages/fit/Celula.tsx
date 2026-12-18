import type { FitProduto } from "../../api";
import { CORES_FIT, estiloCelula, ROTULO_ESTADO, textoCelula } from "./escala";

/** Pastilha da nota, mesma escala de cor da matriz. */
export function Nota({
  celula,
  anunciar = false,
}: {
  celula: FitProduto | null;
  anunciar?: boolean;
}) {
  return (
    <span className="fit-nota" style={estiloCelula(celula)}>
      {anunciar && celula?.nota != null && (
        <span className="sr-only">Nota </span>
      )}
      <span aria-hidden={!anunciar || celula?.nota == null}>
        {textoCelula(celula)}
      </span>
    </span>
  );
}

export function EstadoTag({ celula }: { celula: FitProduto | null }) {
  const r = ROTULO_ESTADO[celula?.estado ?? "sem_dados"];
  return <span className={`tag dot ${r.classe}`}>{r.texto}</span>;
}

const LEGENDA: [keyof typeof CORES_FIT, string][] = [
  [10, "Situação específica + demanda atual"],
  [7, "Situação específica observada"],
  [3, "Pré-requisito observado"],
  [1, "Incompatibilidade observada"],
  [0, "Proibido pela política"],
  ["rev", "Revisão humana"],
  ["—", "Sem dados para pontuar"],
];

export function Legenda() {
  return (
    <ul className="fit-legenda" aria-label="Legenda das notas">
      {LEGENDA.map(([nota, descricao]) => (
        <li key={nota}>
          <span className="fit-nota" style={CORES_FIT[nota]}>
            {nota}
          </span>
          {descricao}
        </li>
      ))}
    </ul>
  );
}
