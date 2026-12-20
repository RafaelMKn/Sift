import { useId } from "react";
import { instante, rotuloDoIntervalo } from "./rotulos";

/** Erro com saída: diz o que falhou e oferece tentar de novo. */
export function AvisoDeErro({
  titulo,
  detalhe,
  aoTentarDeNovo,
}: {
  titulo: string;
  detalhe: string;
  aoTentarDeNovo: () => void;
}) {
  return (
    <div className="card exec-aviso erro" role="alert">
      <div>
        <strong>{titulo}</strong>
        <p className="muted">{detalhe}</p>
      </div>
      <button type="button" className="btn ghost sm" onClick={aoTentarDeNovo}>
        Tentar de novo
      </button>
    </div>
  );
}

const OPCOES_BASE = [0, 2000, 5000, 10000, 30000];

export function BarraDeAtualizacao({
  intervaloMs,
  aoMudarIntervalo,
  atualizadoEm,
  aoAtualizar,
}: {
  intervaloMs: number;
  aoMudarIntervalo: (ms: number) => void;
  atualizadoEm: Date | null;
  aoAtualizar: () => void;
}) {
  const id = useId();
  const opcoes = [...new Set([...OPCOES_BASE, intervaloMs])].sort(
    (a, b) => a - b,
  );
  return (
    <div className="exec-barra">
      <label htmlFor={id}>Atualizar a cada</label>
      <select
        id={id}
        className="input"
        value={intervaloMs}
        onChange={(e) => aoMudarIntervalo(Number(e.target.value))}
      >
        {opcoes.map((ms) => (
          <option key={ms} value={ms}>
            {rotuloDoIntervalo(ms)}
          </option>
        ))}
      </select>
      <button type="button" className="btn ghost sm" onClick={aoAtualizar}>
        Atualizar agora
      </button>
      <span className="muted" aria-live="off">
        {atualizadoEm
          ? `Última atualização: ${instante(atualizadoEm.toISOString())}`
          : "Ainda sem atualização."}
      </span>
    </div>
  );
}
