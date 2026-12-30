import { type ComponentProps, useEffect, useRef, useState } from "react";
import { Link, Navigate, useParams } from "react-router-dom";
import { AvisoDeErro, BarraDeAtualizacao } from "../execucoes/Avisos";
import { Controles } from "../execucoes/Controles";
import { useMonitor } from "../execucoes/contexto";
import { Eventos } from "../execucoes/Eventos";
import { Funil, OrcamentoDaExecucao } from "../execucoes/FunilDaExecucao";
import type { ConsultaDeItens, FonteDeExecucoes } from "../execucoes/fonte";
import { type ControleDosItens, Itens } from "../execucoes/Itens";
import { rotaDaEmpresa } from "../execucoes/investigacao";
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
  type Execucao,
  ehTerminal,
} from "../execucoes/tipos";
import { type Resultado, useAcoes } from "../execucoes/useAcoes";
import { useEventos } from "../execucoes/useEventos";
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

/**
 * O que o pedido devolveu. Depois de duplicar, o foco vem para a mensagem (e não
 * para outro controle), a menos que a pessoa já tenha ido para outro lugar.
 */
function ResultadoDoPedido({ resultado }: { resultado: Resultado }) {
  const mensagem = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (!resultado.duplicar) return;
    const atual = document.activeElement;
    if (atual === document.body || atual?.closest(".exec-controles"))
      mensagem.current?.focus();
  }, [resultado]);
  return (
    <div aria-live="polite">
      {resultado.erro && (
        <p
          ref={mensagem}
          tabIndex={-1}
          className="exec-aviso erro"
          role="alert"
        >
          {resultado.erro}
        </p>
      )}
      {resultado.duplicada && (
        <p ref={mensagem} tabIndex={-1} className="exec-aviso" role="status">
          Pesquisa duplicada.{" "}
          <Link to={`/execucoes/${encodeURIComponent(resultado.duplicada)}`}>
            Abrir a execução nova
          </Link>
        </p>
      )}
    </div>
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
  aoRecarregarDetalhe,
}: {
  detalhe: DetalheDaExecucao;
  eventos: ComponentProps<typeof Eventos>;
  itens: ComponentProps<typeof Itens>;
  aoRecarregarDetalhe: () => void;
}) {
  return (
    <div className="exec-grade">
      <Funil
        itens={detalhe.itens}
        progresso={detalhe.progresso}
        funil={detalhe.funil}
        funilInvalido={detalhe.funilInvalido}
        aoTentarDeNovo={aoRecarregarDetalhe}
      />
      <OrcamentoDaExecucao orcamento={detalhe.orcamento} />
      <MotivoDeParada execucao={detalhe.execucao} />
      <Eventos {...eventos} />
      <ResultadosParciais itens={detalhe.itens} />
      <Itens {...itens} />
    </div>
  );
}

/** Uma investigação tem a tela dela, com frases no lugar dos códigos que esta mostra (#357). */
function rotaPropria(dados: DetalheDaExecucao | null): string | null {
  const prospeccao = dados?.execucao.prospecting_run_id;
  return dados?.investigacao && prospeccao
    ? rotaDaEmpresa(prospeccao, dados.execucao.investigation_run_id)
    : null;
}

/** `itens` é opcional na fonte; o bloco só recebe o leitor quando ela o tem. */
function lerItens(
  fonte: FonteDeExecucoes,
  id: string,
  consulta: ConsultaDeItens,
) {
  return fonte.itens?.(id, consulta) ?? Promise.reject(new Error("sem itens"));
}

function Monitor({ id }: { id: string }) {
  const { fonte, intervaloPadraoMs } = useMonitor();
  const [intervalo, setIntervalo] = useState(intervaloPadraoMs);
  const titulo = useRef<HTMLHeadingElement>(null);
  const detalhe = useRecurso(() => fonte.detalhar(id), {
    intervaloMs: intervalo,
    // Terminada, a execução não muda mais: não sai nenhuma leitura de polling.
    parar: (d) => ehTerminal(d.execucao.estado),
  });
  const terminou = detalhe.dados
    ? ehTerminal(detalhe.dados.execucao.estado)
    : false;
  const eventos = useEventos(fonte, id, intervalo, terminou);
  const temEventos = Boolean(fonte.eventos);
  const itens = useRef<ControleDosItens>(null);
  const { resultado, pedir } = useAcoes(
    fonte,
    id,
    detalhe,
    temEventos ? eventos : null,
  );
  const acoes = acoesDaFonte(fonte);

  useEffect(() => {
    titulo.current?.focus();
  }, []);

  const dados = detalhe.dados;
  const naoEncontrada = detalhe.codigoDoErro === "nao_encontrada";
  const outraTela = rotaPropria(dados);

  function atualizar() {
    detalhe.recarregar();
    if (temEventos) eventos.recarregar();
    itens.current?.atualizar();
  }

  if (outraTela) return <Navigate to={outraTela} replace />;
  return (
    <div className="page execucoes">
      <Voltar />
      <header className="page-head">
        <div>
          <h1 ref={titulo} tabIndex={-1}>
            Execução {id}
          </h1>
          {dados && (
            <EstadoTag rotulo={rotuloDoEstado(dados.execucao.estado)} />
          )}
        </div>
        {dados && dados.execucao.estado !== ESTADO_DESCONHECIDO && (
          <Controles
            estado={dados.execucao.estado}
            aoPedir={pedir}
            acoes={acoes}
          />
        )}
      </header>
      <ResultadoDoPedido resultado={resultado} />
      {dados && <AvisoDeEstadoDesconhecido execucao={dados.execucao} />}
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
            eventos={{
              eventos: eventos.dados,
              disponivel: temEventos,
              erro: eventos.erro,
              aoTentarDeNovo: eventos.recarregar,
            }}
            itens={{
              ler: fonte.itens
                ? (consulta) => lerItens(fonte, id, consulta)
                : null,
              intervaloMs: intervalo,
              terminou,
              controle: itens,
            }}
            aoRecarregarDetalhe={detalhe.recarregar}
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
