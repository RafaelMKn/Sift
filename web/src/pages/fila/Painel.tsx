import { Link } from "react-router-dom";
import {
  type Loja,
  ROTULO_DIMENSAO,
  ROTULO_PORTE,
  ROTULO_TIPO_NEGOCIO,
} from "../../api";
import { StatusTag } from "../../components/StatusTag";
import { Ico } from "./icones";
import {
  DIMENSOES,
  encurtar,
  ROTULO_ESTADO_DIM,
  ROTULO_GRAVIDADE,
} from "./util";

export function Painel({ loja, id }: { loja: Loja | null; id?: string }) {
  if (!loja) {
    return (
      <aside
        className="card inspector fila-painel vazio"
        id={id}
        tabIndex={-1}
        aria-label="Lead selecionado"
      >
        <div className="inspector-head">
          <h2>Lead selecionado</h2>
          <Ico nome="panel" />
        </div>
        <p className="inspector-empty muted">
          Selecione um lead na fila para ver status, evidências e alertas.
        </p>
      </aside>
    );
  }
  const l = loja;
  return (
    <aside
      className="card inspector fila-painel"
      id={id}
      tabIndex={-1}
      aria-label={`Lead selecionado: ${l.dominio || l.url_bruta}`}
    >
      <div className="inspector-head" aria-hidden="true">
        <span className="inspector-titulo">Lead selecionado</span>
        <Ico nome="panel" />
      </div>
      <div className="inspector-body">
        <StatusTag status={l.status} />
        {l.motivo_status && (
          <p className="fila-painel-motivo">{l.motivo_status}</p>
        )}
        <h2 className="inspector-nome">{l.dominio || l.url_bruta}</h2>
        <div className="fila-painel-url mono">
          id {l.id} · {l.url_bruta}
        </div>
        {l.url_final && l.url_final !== l.url_limpa && (
          <div className="fila-painel-url mono">final: {l.url_final}</div>
        )}

        <dl className="fila-painel-nums">
          <div>
            <dt>Posição</dt>
            <dd className="num">{l.posicao != null ? `${l.posicao}º` : "—"}</dd>
          </div>
          <div>
            <dt>Potencial</dt>
            <dd className={`num${l.potencial == null ? " pend" : " destaque"}`}>
              {l.potencial ?? "pendente"}
            </dd>
          </div>
          <div>
            <dt>Porte</dt>
            <dd className={`txt${l.porte ? "" : " pend"}`}>
              {l.porte ? ROTULO_PORTE[l.porte] : "pendente"}
            </dd>
          </div>
        </dl>
        {l.tipo_negocio && (
          <p className="fila-painel-just">
            <b>Tipo de negócio:</b> {ROTULO_TIPO_NEGOCIO[l.tipo_negocio]}
          </p>
        )}
        {l.segmento && (
          <p className="fila-painel-just">
            <b>Segmento:</b> {l.segmento}
          </p>
        )}
        {l.potencial != null && l.potencial_justificativa && (
          <p className="fila-painel-just">
            <b>Por que esse potencial:</b> {l.potencial_justificativa}
          </p>
        )}
        {(l.porte || l.segmento) && l.segmento_porte_justificativa && (
          <p className="fila-painel-just">
            <b>Por que esse segmento/porte:</b> {l.segmento_porte_justificativa}
          </p>
        )}
        {l.segmento_porte_trecho && (
          <blockquote>“{encurtar(l.segmento_porte_trecho, 180)}”</blockquote>
        )}

        <h3>Dimensões</h3>
        <ul className="fila-dims-lista">
          {DIMENSOES.map((d) => {
            const a = l.dimensoes[d];
            const ev = a.evidencias[0];
            return (
              <li key={d} className={`est-${a.estado}`}>
                <div className="fila-dims-cab">
                  <b>{ROTULO_DIMENSAO[d]}</b>
                  <span className={`fila-dim-estado est-${a.estado}`}>
                    {ROTULO_ESTADO_DIM[a.estado]}
                  </span>
                </div>
                {a.estado === "liberada" && ev && (
                  <blockquote>
                    “{encurtar(ev.trecho, 180)}”
                    <cite>
                      {ev.tipo === "observado"
                        ? "observado na página"
                        : "estimado"}
                      {a.evidencias.length > 1
                        ? ` · +${a.evidencias.length - 1} evidência(s)`
                        : ""}
                    </cite>
                  </blockquote>
                )}
                {a.estado === "liberada" && !ev && (
                  <p className="muted">Liberada sem trecho registrado.</p>
                )}
                {a.estado !== "liberada" && (
                  <p className="muted">
                    {a.motivo || "Sem motivo registrado."}
                  </p>
                )}
              </li>
            );
          })}
        </ul>

        <h3>
          Alertas e fontes{" "}
          <span className="muted num">({l.alertas.length})</span>
        </h3>
        {l.alertas.length === 0 ? (
          <p className="muted">Nenhum alerta.</p>
        ) : (
          <ul className="fila-alertas">
            {l.alertas.map((a, i) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: lista sem identificador estável, substituída por inteiro e sem reordenação
              <li key={i} className={`grav-${a.gravidade}`}>
                <p>{a.texto}</p>
                {a.trecho && (
                  <blockquote>“{encurtar(a.trecho, 160)}”</blockquote>
                )}
                <div className="fila-alerta-src">
                  <span>
                    {ROTULO_GRAVIDADE[a.gravidade]} · {a.origem}
                  </span>
                  {a.fonte ? (
                    <a href={a.fonte} target="_blank" rel="noopener noreferrer">
                      ver fonte
                      <span className="sr-only"> (abre em nova aba)</span>
                    </a>
                  ) : (
                    <span>sem página de origem</span>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}

        <Link
          className="btn fila-painel-btn"
          to={`/lojas/${encodeURIComponent(l.id)}`}
        >
          Abrir Raio-X completo
          <Ico nome="arrow" />
        </Link>
      </div>
    </aside>
  );
}
