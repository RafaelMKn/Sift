import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { AvisoDeErro, BarraDeAtualizacao } from "../execucoes/Avisos";
import { Controles } from "../execucoes/Controles";
import { useMonitor } from "../execucoes/contexto";
import { Eventos } from "../execucoes/Eventos";
import { Funil, OrcamentoDaExecucao } from "../execucoes/Funil";
import type { FonteDeExecucoes } from "../execucoes/fonte";
import { maiorSequencia, mesclarEventos } from "../execucoes/funil";
import { Itens, type PropsDosItens } from "../execucoes/Itens";
import { ResultadosParciais } from "../execucoes/ResultadosParciais";
import {
  EstadoTag,
  instante,
  rotuloDaOrigem,
  rotuloDoEstado,
} from "../execucoes/rotulos";
import {
  type AcaoDeControle,
  type DetalheDaExecucao,
  ESTADO_DESCONHECIDO,
  type EventoDeExecucao,
  type Execucao,
  ehTerminal,
} from "../execucoes/tipos";
import { useAcoes } from "../execucoes/useAcoes";
import type { Releitura } from "../execucoes/useItens";
import { type Recurso, useRecurso } from "../execucoes/useRecurso";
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
          {rotuloDaOrigem(execucao.tipo_origem)}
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
        <>
          {!execucao.motivo && !execucao.erro && (
            <p>A execução parou sem motivo registrado.</p>
          )}
          {execucao.motivo && <p>{execucao.motivo}</p>}
          {execucao.erro && execucao.erro !== execucao.motivo && (
            <p>{execucao.erro}</p>
          )}
        </>
      ) : execucao.estado === ESTADO_DESCONHECIDO ? (
        <p className="muted">
          O estado da execução é desconhecido: não dá para dizer se ela parou.
        </p>
      ) : (
        <p className="muted">A execução ainda não parou.</p>
      )}
    </section>
  );
}

function AvisoDeEstadoDesconhecido({ execucao }: { execucao: Execucao }) {
  if (execucao.estado !== ESTADO_DESCONHECIDO) return null;
  const recebido = execucao.estado_recebido;
  return (
    <p className="exec-aviso" role="status">
      Estado desconhecido{recebido ? ` (“${recebido}”)` : ""}. Os controles
      ficam indisponíveis até o servidor informar um estado conhecido.
    </p>
  );
}

/** Os controles que a fonte oferece: duplicar só existe se ela o implementa. */
function acoesDaFonte(fonte: FonteDeExecucoes): AcaoDeControle[] {
  const acoes: AcaoDeControle[] = ["pausar", "retomar", "cancelar"];
  return fonte.duplicar ? [...acoes, "duplicar"] : acoes;
}

function Painel({
  detalhe,
  eventos,
  itens,
}: {
  detalhe: DetalheDaExecucao;
  eventos: Recurso<EventoDeExecucao[]>;
  itens: PropsDosItens;
}) {
  return (
    <div className="exec-grade">
      <Funil
        itens={detalhe.itens}
        funil={detalhe.funil}
        progresso={detalhe.progresso}
      />
      <OrcamentoDaExecucao orcamento={detalhe.orcamento} />
      <MotivoDeParada execucao={detalhe.execucao} />
      <Eventos recurso={eventos} disponivel={Boolean(itens.fonte.eventos)} />
      <Itens {...itens} />
      <ResultadosParciais itens={detalhe.itens} />
    </div>
  );
}

/** Os eventos da execução: cada leitura pede só o que vem depois da última sequência. */
function useEventos(
  fonte: FonteDeExecucoes,
  id: string,
  intervaloMs: number,
  terminou: boolean,
): Recurso<EventoDeExecucao[]> {
  const ultima = useRef(0);
  const recurso = useRecurso<EventoDeExecucao[]>(
    fonte.eventos
      ? () => fonte.eventos?.(id, ultima.current) ?? Promise.resolve([])
      : null,
    {
      intervaloMs,
      parar: () => terminou,
      combinar: (antes, novos) => {
        const todos = mesclarEventos(antes ?? [], novos);
        ultima.current = maiorSequencia(todos);
        return todos;
      },
    },
  );
  // A última leitura do polling pode ter saído antes do fim da execução: sem
  // mais uma, os eventos finais nunca apareceriam.
  const { recarregar } = recurso;
  useEffect(() => {
    if (terminou) recarregar();
  }, [terminou, recarregar]);
  return recurso;
}

function Monitor({ id }: { id: string }) {
  const { fonte, intervaloPadraoMs } = useMonitor();
  const [intervalo, setIntervalo] = useState(intervaloPadraoMs);
  const [releitura, setReleitura] = useState<Releitura>({ doInicio: false });
  const titulo = useRef<HTMLHeadingElement>(null);
  const detalhe = useRecurso(() => fonte.detalhar(id), {
    intervaloMs: intervalo,
    // Terminada, a execução não muda mais: não sai nenhuma leitura de polling.
    parar: (d) => ehTerminal(d.execucao.estado),
  });
  const terminou =
    detalhe.dados !== null && ehTerminal(detalhe.dados.execucao.estado);
  const eventos = useEventos(fonte, id, intervalo, terminou);

  function reler(doInicio: boolean) {
    detalhe.recarregar();
    eventos.recarregar();
    setReleitura({ doInicio });
  }

  const { resultado, pedir } = useAcoes(fonte, id, detalhe, () => reler(false));
  const acoes = acoesDaFonte(fonte);

  useEffect(() => {
    titulo.current?.focus();
  }, []);

  const dados = detalhe.dados;
  const naoEncontrada = detalhe.codigoDoErro === "nao_encontrada";

  return (
    <div className="page execucoes">
      <Voltar />
      <header className="page-head">
        <div>
          <h1 ref={titulo} tabIndex={-1}>
            Execução {id}
          </h1>
          <div aria-live="polite">
            {dados && (
              <EstadoTag rotulo={rotuloDoEstado(dados.execucao.estado)} />
            )}
          </div>
        </div>
        {dados && dados.execucao.estado !== ESTADO_DESCONHECIDO && (
          <Controles
            estado={dados.execucao.estado}
            aoPedir={pedir}
            acoes={acoes}
          />
        )}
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
      {dados && <AvisoDeEstadoDesconhecido execucao={dados.execucao} />}
      <BarraDeAtualizacao
        intervaloMs={intervalo}
        aoMudarIntervalo={setIntervalo}
        atualizadoEm={detalhe.atualizadoEm}
        aoAtualizar={() => reler(true)}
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
            eventos={eventos}
            itens={{ id, fonte, intervaloMs: intervalo, terminou, releitura }}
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
