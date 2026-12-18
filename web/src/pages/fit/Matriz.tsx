import { type KeyboardEvent, useState } from "react";
import { type LinhaFit, type Produto, ROTULO_TIPO_NEGOCIO } from "../../api";
import {
  descreverCelula,
  estiloCelula,
  nomeCurto,
  nomeLoja,
  porteDe,
  ROTULO_PORTE_FILTRO,
  textoCelula,
} from "./escala";

interface Props {
  produtos: Produto[];
  linhas: LinhaFit[];
  aoAbrir: (linha: LinhaFit, produto: Produto) => void;
  aoVerProduto: (produto: string) => void;
  aoVerLoja: (id: string) => void;
}

/** Matriz lead × produto. Setas movem o foco entre células; Enter abre o painel. */
export function Matriz({
  produtos,
  linhas,
  aoAbrir,
  aoVerProduto,
  aoVerLoja,
}: Props) {
  const [foco, setFoco] = useState({ r: 0, c: 0 });
  const r0 = Math.min(foco.r, Math.max(linhas.length - 1, 0));

  function mover(e: KeyboardEvent<HTMLTableSectionElement>) {
    const passos: Record<string, [number, number]> = {
      ArrowUp: [-1, 0],
      ArrowDown: [1, 0],
      ArrowLeft: [0, -1],
      ArrowRight: [0, 1],
    };
    let { r, c } = { r: r0, c: foco.c };
    if (passos[e.key]) {
      r += passos[e.key][0];
      c += passos[e.key][1];
    } else if (e.key === "Home") c = 0;
    else if (e.key === "End") c = produtos.length - 1;
    else return;
    e.preventDefault();
    r = Math.max(0, Math.min(linhas.length - 1, r));
    c = Math.max(0, Math.min(produtos.length - 1, c));
    setFoco({ r, c });
    (
      e.currentTarget.querySelector(
        `[data-rc="${r}-${c}"]`,
      ) as HTMLElement | null
    )?.focus();
  }

  if (!linhas.length)
    return <p className="fit-vazio muted">Nenhum lead com esses filtros.</p>;

  return (
    // biome-ignore lint/a11y/useSemanticElements: trocar por section alteraria DOM e estilo; o role já expõe a região
    <div
      className="fit-matriz-wrap"
      role="region"
      aria-label="Matriz de fit"
      tabIndex={-1}
    >
      <table className="fit-matriz">
        <caption className="sr-only">
          Notas de fit por lead e oferta do portfólio. Use as setas para navegar
          entre células e Enter para ver a justificativa.
        </caption>
        <thead>
          <tr>
            <th scope="col" className="fit-col-loja">
              Lead
            </th>
            <th scope="col" className="fit-col-perfil">
              Tipo de negócio
            </th>
            <th scope="col" className="fit-col-perfil">
              Segmento
            </th>
            <th scope="col" className="fit-col-perfil">
              Porte
            </th>
            {produtos.map((p) => (
              <th key={p.nome} scope="col" className="fit-col-prod">
                <button
                  type="button"
                  title={`${p.nome}: ver leads ordenados`}
                  onClick={() => aoVerProduto(p.nome)}
                >
                  <span>{nomeCurto(p.nome)}</span>
                </button>
              </th>
            ))}
          </tr>
        </thead>
        <tbody onKeyDown={mover}>
          {linhas.map((l, r) => (
            <tr key={l.id}>
              <th scope="row" className="fit-col-loja">
                <button
                  type="button"
                  className="fit-loja"
                  title="Ver produtos ordenados para este lead"
                  onClick={() => aoVerLoja(l.id)}
                >
                  <b>{nomeLoja(l)}</b>
                  <small>id {l.id}</small>
                </button>
              </th>
              <td className="fit-col-perfil">
                {l.tipo_negocio ? ROTULO_TIPO_NEGOCIO[l.tipo_negocio] : "—"}
              </td>
              <td className="fit-col-perfil">{l.segmento || "—"}</td>
              <td className="fit-col-perfil">
                {ROTULO_PORTE_FILTRO[porteDe(l)]}
              </td>
              {produtos.map((p, c) => {
                const cel = l.celulas[p.nome] ?? null;
                return (
                  <td key={p.nome}>
                    <button
                      type="button"
                      data-rc={`${r}-${c}`}
                      tabIndex={r === r0 && c === foco.c ? 0 : -1}
                      className="fit-cel fit-nota"
                      style={estiloCelula(cel)}
                      aria-label={`${nomeLoja(l)} × ${p.nome}: ${descreverCelula(cel)}`}
                      title={`${p.nome}: ${descreverCelula(cel)}`}
                      onFocus={() => setFoco({ r, c })}
                      onClick={() => aoAbrir(l, p)}
                    >
                      {textoCelula(cel)}
                    </button>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
