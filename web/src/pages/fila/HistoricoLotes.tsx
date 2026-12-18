import { useState } from "react";
import { api, type HistoricoLotesResposta, type Lote } from "../../api";
import { formatarData } from "./util";

const ESTADOS: Record<Lote["estado"], { texto: string; classe: string }> = {
  na_fila: { texto: "Na fila", classe: "neutral" },
  rodando: { texto: "Rodando", classe: "info" },
  concluido: { texto: "Concluído", classe: "ok" },
  falhou: { texto: "Falhou", classe: "err" },
};

interface Props {
  historico: HistoricoLotesResposta | null;
  carregando: boolean;
  erroLeitura: string | null;
  recarregar: () => void;
  aoAtivar: () => void;
}

export function HistoricoLotes({
  historico,
  carregando,
  erroLeitura,
  recarregar,
  aoAtivar,
}: Props) {
  const [ativando, setAtivando] = useState<string | null>(null);
  const [erroAtivacao, setErroAtivacao] = useState<string | null>(null);

  async function ativar(loteId: string) {
    setAtivando(loteId);
    setErroAtivacao(null);
    try {
      await api.ativarLote(loteId);
      aoAtivar();
    } catch (e) {
      setErroAtivacao(
        e instanceof Error ? e.message : "Não foi possível ativar o lote.",
      );
    } finally {
      setAtivando(null);
    }
  }

  return (
    <section
      className="card fila-lotes-card"
      aria-labelledby="fila-historico-titulo"
    >
      <h2 id="fila-historico-titulo">Histórico de lotes</h2>
      {erroLeitura && (
        <div className="fila-erro-inline" role="alert">
          <p>Não foi possível carregar o histórico: {erroLeitura}</p>
          <button type="button" className="btn sm ghost" onClick={recarregar}>
            Tentar de novo
          </button>
        </div>
      )}
      {erroAtivacao && (
        <p className="fila-erro-inline" role="alert">
          {erroAtivacao}
        </p>
      )}
      {carregando && !historico && (
        <p className="muted" role="status">
          Carregando os lotes…
        </p>
      )}
      {historico?.lotes.length === 0 && (
        <p className="muted">Ainda não há lotes no histórico.</p>
      )}
      {historico && historico.lotes.length > 0 && (
        <ul className="fila-historico-lista">
          {historico.lotes.map((lote) => {
            const ativo = lote.lote_id === historico.ativo;
            const estado = ESTADOS[lote.estado];
            return (
              <li key={lote.lote_id}>
                <div className="fila-historico-info">
                  <b>{lote.arquivo_original}</b>
                  <p className="muted">
                    <time dateTime={lote.criado_em}>
                      {formatarData(lote.criado_em)}
                    </time>{" "}
                    · {lote.total_urls} URLs
                    {lote.ignoradas > 0 &&
                      ` · ${lote.ignoradas} linhas ignoradas`}
                  </p>
                  {lote.estado === "falhou" && lote.erro && (
                    <p className="fila-erro-inline">{lote.erro}</p>
                  )}
                </div>
                <div className="fila-historico-acoes">
                  <span className={`tag ${estado.classe}`}>{estado.texto}</span>
                  {ativo && <span className="tag p">Ativo</span>}
                  {!ativo && lote.estado === "concluido" && (
                    <button
                      type="button"
                      className="btn sm ghost"
                      disabled={!!ativando || carregando}
                      onClick={() => void ativar(lote.lote_id)}
                    >
                      {ativando === lote.lote_id
                        ? "Ativando…"
                        : "Usar este lote"}
                    </button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
