import { useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import type { FitProduto, LinhaFit, Produto } from "../../api";
import { EstadoTag, Nota } from "./Celula";
import {
  CriteriosDaOferta,
  doRegistro,
  ResultadosDosCriterios,
} from "./Criterios";
import {
  AVISO_DE_CRITERIOS_ANTIGOS,
  contaDoRegistro,
  deCriteriosAntigos,
  evidenciasAParte,
} from "./conta";
import {
  criteriosDaOferta,
  ehLink,
  hostDe,
  nomeLoja,
  resumoPerfil,
} from "./escala";

export interface Selecao {
  linha: LinhaFit;
  produto: Produto;
}

/** Painel lateral (dialog modal) com a justificativa de um par lead × produto. */
export function PainelCelula({
  selecao,
  aoFechar,
}: {
  selecao: Selecao | null;
  aoFechar: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (selecao && !d.open) d.showModal();
    if (!selecao && d.open) d.close();
  }, [selecao]);

  const celula: FitProduto | null = selecao
    ? (selecao.linha.celulas[selecao.produto.nome] ?? null)
    : null;
  const criterios = celula?.criterios ?? [];
  const evidencias = celula ? evidenciasAParte(celula) : [];

  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: clique no fundo fecha o diálogo nativo; o teclado fecha por Esc
    <dialog
      ref={ref}
      className="fit-painel"
      aria-labelledby="fit-painel-titulo"
      onClose={aoFechar}
      onClick={(e) => {
        if (e.target === ref.current) aoFechar();
      }}
    >
      {selecao && (
        <div className="fit-painel-corpo">
          <header>
            <div>
              <h2 id="fit-painel-titulo">{selecao.produto.nome}</h2>
              <p className="muted">
                <Link to={`/lojas/${encodeURIComponent(selecao.linha.id)}`}>
                  {nomeLoja(selecao.linha)}
                </Link>
                {" · "}id {selecao.linha.id} · {resumoPerfil(selecao.linha)}
              </p>
            </div>
            <button
              className="btn ghost sm"
              type="button"
              onClick={aoFechar}
              // biome-ignore lint/a11y/noAutofocus: foco inicial intencional ao abrir o painel/formulário
              autoFocus
            >
              Fechar
            </button>
          </header>

          <div className="fit-painel-nota">
            <Nota celula={celula} anunciar />
            <div>
              <EstadoTag celula={celula} />
              <p>
                {(celula && contaDoRegistro(celula)) ||
                  celula?.criterio_alcancado ||
                  criterioPadrao(celula, selecao.produto)}
              </p>
            </div>
          </div>
          {celula && deCriteriosAntigos(celula.estado, criterios.length) && (
            <p className="muted">{AVISO_DE_CRITERIOS_ANTIGOS}</p>
          )}

          {criterios.length > 0 && (
            <section>
              <h3>Resultado por critério</h3>
              <ResultadosDosCriterios
                rotulo="Resultado por critério"
                resultados={doRegistro(criterios)}
              />
            </section>
          )}

          <Bloco
            titulo="Por que essa nota"
            texto={celula?.por_que}
            vazio="O agente não registrou justificativa para este par."
          />
          {criterios.length === 0 && (
            <Bloco
              titulo="Por que não outra"
              texto={celula?.por_que_nao}
              vazio="Sem contraponto registrado."
            />
          )}
          <Bloco
            titulo="O que falta verificar"
            texto={celula?.o_que_falta}
            vazio={
              celula
                ? "Nenhuma lacuna registrada."
                : "O agente de compatibilidade ainda não avaliou este par."
            }
          />

          {(criterios.length === 0 || evidencias.length > 0) && (
            <SecaoDeEvidencias
              titulo={criterios.length ? "Outras evidências" : "Evidências"}
              evidencias={evidencias}
            />
          )}

          {criterios.length === 0 && (
            <section className="fit-painel-crit">
              <h3>Critérios do produto</h3>
              <CriteriosDaOferta
                criterios={criteriosDaOferta(selecao.produto)}
              />
            </section>
          )}
        </div>
      )}
    </dialog>
  );
}

function SecaoDeEvidencias({
  titulo,
  evidencias,
}: {
  titulo: string;
  evidencias: NonNullable<FitProduto["evidencias"]>;
}) {
  return (
    <section>
      <h3>{titulo}</h3>
      {evidencias.length ? (
        <ul className="fit-evid">
          {evidencias.map((ev, i) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: lista sem identificador estável, substituída por inteiro e sem reordenação
            <li key={i}>
              <blockquote>{ev.trecho}</blockquote>
              {ehLink(ev.fonte) ? (
                <a href={ev.fonte} target="_blank" rel="noreferrer">
                  {hostDe(ev.fonte)}
                </a>
              ) : (
                <span className="muted">{ev.fonte}</span>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">Nenhuma evidência ligada a este par.</p>
      )}
    </section>
  );
}

function Bloco({
  titulo,
  texto,
  vazio,
}: {
  titulo: string;
  texto?: string | null;
  vazio: string;
}) {
  return (
    <section>
      <h3>{titulo}</h3>
      {texto ? <p>{texto}</p> : <p className="muted">{vazio}</p>}
    </section>
  );
}

function criterioPadrao(c: FitProduto | null, p: Produto): string {
  if (!c || c.estado === "sem_dados")
    return "Nenhum critério alcançado: falta evidência para pontuar.";
  if (c.estado === "revisao") return "Nota suspensa até a revisão humana.";
  if (c.estado === "proibido")
    return "Oferta proibida pela política de elegibilidade.";
  // Só o registro antigo chega aqui: 3 e 7 apontavam o primeiro e o segundo critério.
  const textos = criteriosDaOferta(p);
  const doNumero = c.nota === 3 ? textos[0] : c.nota === 7 ? textos[1] : "";
  return doNumero || "Critério não informado.";
}
