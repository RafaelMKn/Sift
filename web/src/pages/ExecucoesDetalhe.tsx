import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { AvisoDeErro, BarraDeAtualizacao } from "../execucoes/Avisos";
import { Controles } from "../execucoes/Controles";
import { useMonitor } from "../execucoes/contexto";
import { EventosPorFonte } from "../execucoes/Eventos";
import { Funil, OrcamentoDaExecucao } from "../execucoes/Funil";
import {
  calcularFunil,
  maiorSequencia,
  mesclarEventos,
} from "../execucoes/funil";
import { ResultadosParciais } from "../execucoes/ResultadosParciais";
import {
  EstadoTag,
  instante,
  ROTULO_EXECUCAO,
  ROTULO_ORIGEM,
} from "../execucoes/rotulos";
import {
  type DetalheDaExecucao,
  type EventoDeExecucao,
  type Execucao,
  ehTerminal,
} from "../execucoes/tipos";
import { useAcoes } from "../execucoes/useAcoes";
import { useRecurso } from "../execucoes/useRecurso";
import "./Execucoes.css";

function Voltar() {
  return (
    <p>
      <Link to="/execucoes">← Todas as execuções</Link>
    </p>
  );
}

function Resumo({ execucao }: { execucao: Execucao }) {
  return (
    <dl className="exec-resumo">
      <div>
        <dt>Origem</dt>
        <dd>
          {ROTULO_ORIGEM[execucao.tipo_origem]}
          {execucao.prospecting_run_id && (
            <span className="mono"> ({execucao.prospecting_run_id})</span>
          )}
        </dd>
      </div>
      <div>
        <dt>Criada</dt>
        <dd>{instante(execucao.criada_em)}</dd>
      </div>
      <div>
        <dt>Iniciada</dt>
        <dd>{instante(execucao.iniciada_em)}</dd>
      </div>
      <div>
        <dt>Terminada</dt>
        <dd>{instante(execucao.terminada_em)}</dd>
      </div>
    </dl>
  );
}

function MotivoDeParada({ execucao }: { execucao: Execucao }) {
  const parou = ehTerminal(execucao.estado);
  return (
    <section className="card exec-bloco" aria-labelledby="exec-motivo">
      <h2 id="exec-motivo">Motivo de parada</h2>
      {parou ? (
        <p>{execucao.motivo ?? "A execução parou sem motivo registrado."}</p>
      ) : (
        <p className="muted">A execução ainda não parou.</p>
      )}
    </section>
  );
}

function Painel({
  detalhe,
  eventos,
  erroEventos,
  aoRecarregarEventos,
}: {
  detalhe: DetalheDaExecucao;
  eventos: readonly EventoDeExecucao[];
  erroEventos: string | null;
  aoRecarregarEventos: () => void;
}) {
  return (
    <div className="exec-grade">
      <Funil funil={calcularFunil(detalhe.itens)} />
      <OrcamentoDaExecucao orcamento={detalhe.orcamento} />
      <MotivoDeParada execucao={detalhe.execucao} />
      {erroEventos && (
        <AvisoDeErro
          titulo="Não foi possível carregar os eventos."
          detalhe={`${erroEventos} O resto da tela segue atualizado.`}
          aoTentarDeNovo={aoRecarregarEventos}
        />
      )}
      <EventosPorFonte eventos={eventos} />
      <ResultadosParciais itens={detalhe.itens} />
    </div>
  );
}

function Monitor({ id }: { id: string }) {
  const { fonte, intervaloPadraoMs } = useMonitor();
  const [intervalo, setIntervalo] = useState(intervaloPadraoMs);
  const titulo = useRef<HTMLHeadingElement>(null);
  const detalhe = useRecurso(() => fonte.detalhar(id), {
    intervaloMs: intervalo,
  });
  const ultima = useRef(0);
  const eventos = useRecurso<EventoDeExecucao[]>(
    () => fonte.eventos(id, ultima.current),
    {
      intervaloMs: intervalo,
      combinar: (antes, novos) => {
        const todos = mesclarEventos(antes ?? [], novos);
        ultima.current = maiorSequencia(todos);
        return todos;
      },
    },
  );
  const { resultado, pedir } = useAcoes(fonte, id, detalhe, eventos);

  useEffect(() => {
    titulo.current?.focus();
  }, []);

  const dados = detalhe.dados;
  const naoEncontrada = detalhe.codigoDoErro === "nao_encontrada";

  function atualizar() {
    detalhe.recarregar();
    eventos.recarregar();
  }

  return (
    <div className="page execucoes">
      <Voltar />
      <header className="page-head">
        <div>
          <h1 ref={titulo} tabIndex={-1}>
            Execução {id}
          </h1>
          {dados && (
            <EstadoTag rotulo={ROTULO_EXECUCAO[dados.execucao.estado]} />
          )}
        </div>
        {dados && <Controles estado={dados.execucao.estado} aoPedir={pedir} />}
      </header>
      <div aria-live="polite">
        {resultado.erro && (
          <p className="exec-aviso erro" role="alert">
            {resultado.erro}
          </p>
        )}
        {resultado.duplicada && (
          <p className="exec-aviso" role="status">
            Pesquisa duplicada.{" "}
            <Link to={`/execucoes/${encodeURIComponent(resultado.duplicada)}`}>
              Abrir a execução nova
            </Link>
          </p>
        )}
      </div>
      <BarraDeAtualizacao
        intervaloMs={intervalo}
        aoMudarIntervalo={setIntervalo}
        atualizadoEm={detalhe.atualizadoEm}
        aoAtualizar={atualizar}
      />
      {naoEncontrada && (
        <div className="empty-state">
          <h2>Execução não encontrada</h2>
          <p>Nenhuma execução tem o id {id}.</p>
        </div>
      )}
      {detalhe.erro && !naoEncontrada && (
        <AvisoDeErro
          titulo={
            dados
              ? "Não foi possível atualizar a execução."
              : "Não foi possível carregar a execução."
          }
          detalhe={`${detalhe.erro}${dados ? " Mostrando os últimos dados carregados." : ""}`}
          aoTentarDeNovo={detalhe.recarregar}
        />
      )}
      {!dados && !detalhe.erro && (
        <p role="status" className="muted">
          Carregando a execução…
        </p>
      )}
      {dados && (
        <>
          <Resumo execucao={dados.execucao} />
          <Painel
            detalhe={dados}
            eventos={eventos.dados ?? []}
            erroEventos={eventos.erro}
            aoRecarregarEventos={eventos.recarregar}
          />
        </>
      )}
    </div>
  );
}

export default function ExecucoesDetalhe() {
  const { id = "" } = useParams();
  return <Monitor key={id} id={id} />;
}
