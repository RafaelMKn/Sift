import { Link, useParams } from "react-router-dom";
import { api } from "../api";
import { useCarregar } from "../hooks";
import { RaioX } from "./loja/RaioX";
import "./Loja.css";

export default function Loja() {
  const { id = "" } = useParams();
  const {
    dados: loja,
    erro,
    carregando,
    recarregar,
  } = useCarregar(() => api.loja(id), [id]);

  return (
    <div className="page loja-page">
      <nav className="loja-voltar" aria-label="Localização">
        <Link to="/">Fila</Link>
        <svg
          className="ds-icon"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.65"
          aria-hidden="true"
        >
          <path d="m9 6 6 6-6 6" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
        <span aria-current="page">Raio-X · {id}</span>
      </nav>
      {carregando && !loja ? (
        <div className="card loja-estado" role="status">
          <div className="loja-skel" />
          <div className="loja-skel curto" />
          <p className="muted">Carregando o Raio-X…</p>
        </div>
      ) : erro ? (
        /não encontrad|404/i.test(erro) ? (
          <div className="card loja-estado">
            <h1 className="page-title">Lead não encontrado</h1>
            <p>
              Não existe lead com o ID <span className="mono">{id}</span> na
              fila nem nas consultas desta pasta de saída.
            </p>
            <div className="loja-acoes">
              <Link className="btn" to="/">
                Ver a fila
              </Link>
              <Link className="btn ghost" to="/consulta">
                Consultar uma URL
              </Link>
            </div>
          </div>
        ) : (
          <div className="card loja-estado">
            <h1 className="page-title">Não foi possível carregar o Raio-X</h1>
            <p className="loja-erro">{erro}</p>
            <div className="loja-acoes">
              <button type="button" className="btn" onClick={recarregar}>
                Tentar de novo
              </button>
            </div>
          </div>
        )
      ) : loja ? (
        <RaioX loja={loja} />
      ) : null}
    </div>
  );
}
