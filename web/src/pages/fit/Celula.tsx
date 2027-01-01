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
  // Só o número é uma nota; "proib", "rev" e "—" ficam com o rótulo do estado.
  const numero = celula?.estado === "pontuado" && celula.nota !== null;
  return (
    <span className="fit-nota" style={estiloCelula(celula)}>
      {anunciar && numero && <span className="sr-only">Nota </span>}
      <span aria-hidden={!anunciar || !numero}>{textoCelula(celula)}</span>
    </span>
  );
}

export function EstadoTag({ celula }: { celula: FitProduto | null }) {
  const r = ROTULO_ESTADO[celula?.estado ?? "sem_dados"];
  return <span className={`tag dot ${r.classe}`}>{r.texto}</span>;
}

const LEGENDA: [keyof typeof CORES_FIT, string][] = [
  ["9–10", "Atende quase todos os critérios"],
  ["6–8", "Atende a maioria dos critérios"],
  ["3–5", "Atende parte dos critérios"],
  ["0–2", "Atende poucos ou nenhum critério"],
  ["proib", "Proibido pela política"],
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
