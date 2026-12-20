import { useState } from "react";
import { Link } from "react-router-dom";
import { AvisoDeErro, BarraDeAtualizacao } from "../execucoes/Avisos";
import { useMonitor } from "../execucoes/contexto";
import {
  EstadoTag,
  instante,
  rotuloDaOrigem,
  rotuloDoEstado,
} from "../execucoes/rotulos";
import { type Execucao, ehTerminal } from "../execucoes/tipos";
import { useRecurso } from "../execucoes/useRecurso";
import "./Execucoes.css";

function Tabela({ execucoes }: { execucoes: readonly Execucao[] }) {
  return (
    <div className="card exec-tabela">
      <table aria-label="Execuções">
        <thead>
          <tr>
            <th scope="col">Execução</th>
            <th scope="col">Estado</th>
            <th scope="col">Origem</th>
            <th scope="col">Criada</th>
            <th scope="col">Terminada</th>
            <th scope="col">Motivo de parada</th>
          </tr>
        </thead>
        <tbody>
          {execucoes.map((e) => (
            <tr key={e.investigation_run_id}>
              <th scope="row">
                <Link
                  to={`/execucoes/${encodeURIComponent(e.investigation_run_id)}`}
                  className="mono"
                >
                  {e.investigation_run_id}
                </Link>
              </th>
              <td>
                <EstadoTag rotulo={rotuloDoEstado(e.estado)} />
              </td>
              <td>{rotuloDaOrigem(e.tipo_origem)}</td>
              <td>{instante(e.criada_em, false)}</td>
              <td>{instante(e.terminada_em, false)}</td>
              <td>
                {ehTerminal(e.estado) ? (e.motivo ?? e.erro ?? "—") : "—"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function Execucoes() {
  const { fonte, intervaloPadraoMs } = useMonitor();
  const [intervalo, setIntervalo] = useState(intervaloPadraoMs);
  const lista = useRecurso(() => fonte.listar(), { intervaloMs: intervalo });
  const { dados, erro, carregando } = lista;

  return (
    <div className="page execucoes">
      <header className="page-head">
        <div>
          <h1>Execuções</h1>
          <p>
            Acompanhe o que cada execução encontrou, investigou e por que parou.
          </p>
        </div>
      </header>
      <BarraDeAtualizacao
        intervaloMs={intervalo}
        aoMudarIntervalo={setIntervalo}
        atualizadoEm={lista.atualizadoEm}
        aoAtualizar={lista.recarregar}
      />
      {erro && !dados && (
        <AvisoDeErro
          titulo="Não foi possível carregar as execuções."
          detalhe={erro}
          aoTentarDeNovo={lista.recarregar}
        />
      )}
      {erro && dados && (
        <AvisoDeErro
          titulo="Não foi possível atualizar a lista."
          detalhe={`${erro} Mostrando a última lista carregada.`}
          aoTentarDeNovo={lista.recarregar}
        />
      )}
      {carregando && !dados && !erro && (
        <p role="status" className="muted">
          Carregando execuções…
        </p>
      )}
      {dados && dados.length === 0 && (
        <div className="empty-state">
          <h2>Nenhuma execução ainda</h2>
          <p>As execuções aparecem aqui assim que forem criadas.</p>
        </div>
      )}
      {dados && dados.length > 0 && <Tabela execucoes={dados} />}
    </div>
  );
}
