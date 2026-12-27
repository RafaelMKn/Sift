import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { AvisoDeErro, BarraDeAtualizacao } from "../execucoes/Avisos";
import { BlocoDaAnalise } from "../execucoes/BlocoDaAnalise";
import { Controles } from "../execucoes/Controles";
import { useMonitor } from "../execucoes/contexto";
import { lerInvestigacao } from "../execucoes/investigacao";
import {
  andamentoDaMeta,
  lugarDe,
  nomeDe,
  objetivoDe,
  situacaoDe,
} from "../execucoes/investigacaoFrases";
import { LimiteDaInvestigacao } from "../execucoes/LimiteDaInvestigacao";
import { EstadoTag, instante } from "../execucoes/rotulos";
import {
  type AcaoDeControle,
  type DetalheDaExecucao,
  ESTADO_DESCONHECIDO,
  type EstadoMonitorado,
  ehTerminal,
} from "../execucoes/tipos";
import { useAcoes } from "../execucoes/useAcoes";
import { controlesDaEmpresa } from "../prospeccao/investigacao/controles";
import {
  type DetalheDaInvestigacao,
  situacaoDoDetalhe,
  useDetalheDaInvestigacao,
} from "../prospeccao/investigacao/useDetalheDaInvestigacao";
import "./Execucoes.css";
import "./Prospectar.css";
import "./Investigacao.css";

/** Duplicar uma investigação não existe no contrato: duplica-se a prospecção. */
const ACOES: readonly AcaoDeControle[] = ["pausar", "retomar", "cancelar"];

/**
 * Execução terminada não reabre, então "Retomar" nem aparece. Quem decide é o estado: uma parada
 * que precisa de ação (`precisa_de_acao`) ocorre tanto na pausada quanto na concluída.
 */
const acoesNo = (estado: EstadoMonitorado): readonly AcaoDeControle[] =>
  ehTerminal(estado) ? ACOES.filter((acao) => acao !== "retomar") : ACOES;

function Datas({ execucao }: Pick<DetalheDaExecucao, "execucao">) {
  const parou = ehTerminal(execucao.estado);
  return (
    <dl className="exec-resumo">
      <div>
        <dt>Criada</dt>
        <dd>
          {execucao.criada_em ? instante(execucao.criada_em) : "Não informado"}
        </dd>
      </div>
      <div>
        <dt>Começou</dt>
        <dd>
          {execucao.iniciada_em ? instante(execucao.iniciada_em) : "Ainda não"}
        </dd>
      </div>
      <div>
        <dt>Terminou</dt>
        <dd>
          {execucao.terminada_em
            ? instante(execucao.terminada_em)
            : parou
              ? "Não informado"
              : "Ainda não"}
        </dd>
      </div>
    </dl>
  );
}

function Detalhe({
  dados,
  aoRecarregar,
}: {
  dados: DetalheDaInvestigacao;
  aoRecarregar: () => void;
}) {
  const { execucao } = dados;
  const investigacao = dados.investigacao ?? lerInvestigacao(null);
  const { rotulo, frase } = situacaoDe(execucao.estado, investigacao);
  return (
    <>
      <div className="iv-situacao" role="status">
        <EstadoTag rotulo={rotulo} />
        <span>{frase}</span>
      </div>
      <Datas execucao={execucao} />
      <div className="iv-blocos">
        <section className="card exec-bloco" aria-labelledby="iv-meta">
          <h2 id="iv-meta">Meta</h2>
          <p>{objetivoDe(investigacao)}</p>
          <p>
            <strong>{andamentoDaMeta(execucao.estado, investigacao)}</strong>
          </p>
        </section>
        <BlocoDaAnalise
          analise={investigacao.analise}
          situacao={situacaoDoDetalhe(dados)}
          aoRecarregar={aoRecarregar}
        />
        <LimiteDaInvestigacao orcamento={investigacao.orcamento} destaEmpresa />
      </div>
    </>
  );
}

function Cabecalho({
  dados,
  aoPedir,
}: {
  dados: DetalheDaExecucao | null;
  aoPedir: (acao: AcaoDeControle) => Promise<void>;
}) {
  const titulo = useRef<HTMLHeadingElement>(null);
  useEffect(() => titulo.current?.focus(), []);
  const candidato = dados?.investigacao?.candidato;
  return (
    <header className="page-head">
      <div>
        <h1 ref={titulo} tabIndex={-1}>
          {dados
            ? nomeDe(candidato?.nome ?? null)
            : "Investigação de uma empresa"}
        </h1>
        {dados && (
          <p>{lugarDe(candidato?.municipio ?? null, candidato?.uf ?? null)}</p>
        )}
      </div>
      {dados && dados.execucao.estado !== ESTADO_DESCONHECIDO && (
        <Controles
          estado={dados.execucao.estado}
          aoPedir={aoPedir}
          acoes={acoesNo(dados.execucao.estado)}
          assunto="investigação"
        />
      )}
    </header>
  );
}

function Tela({ prospeccao, id }: { prospeccao: string; id: string }) {
  const { fonte: tarefas, intervaloPadraoMs } = useMonitor();
  const fonte = useMemo(() => controlesDaEmpresa(tarefas), [tarefas]);
  const [intervalo, setIntervalo] = useState(intervaloPadraoMs);
  const detalhe = useDetalheDaInvestigacao(
    () => fonte.detalhar(id),
    prospeccao,
    intervalo,
  );
  const { resultado, pedir } = useAcoes(fonte, id, detalhe, null);
  const { dados, erro } = detalhe;
  const naoEncontrada = detalhe.codigoDoErro === "nao_encontrada";

  return (
    <div className="page prospectar execucoes investigacao">
      <p className="iv-voltar">
        <Link to={`/prospectar/${encodeURIComponent(prospeccao)}/investigacao`}>
          ← Todas as empresas
        </Link>
      </p>
      <Cabecalho dados={dados} aoPedir={pedir} />
      {resultado.erro && (
        <p className="exec-aviso erro" role="alert">
          {resultado.erro}
        </p>
      )}
      <BarraDeAtualizacao
        intervaloMs={intervalo}
        aoMudarIntervalo={setIntervalo}
        atualizadoEm={detalhe.atualizadoEm}
        aoAtualizar={detalhe.recarregar}
      />
      {naoEncontrada && (
        <div className="empty-state">
          <h2>Investigação não encontrada</h2>
          <p>Volte para a lista e escolha uma empresa.</p>
        </div>
      )}
      {erro && !naoEncontrada && (
        <AvisoDeErro
          titulo={
            dados
              ? "Não foi possível atualizar esta investigação."
              : "Não foi possível carregar esta investigação."
          }
          detalhe={`${erro}${dados ? " Mostrando a última situação carregada." : ""}`}
          aoTentarDeNovo={detalhe.recarregar}
        />
      )}
      {!dados && !erro && (
        <p role="status" className="muted">
          Carregando a investigação…
        </p>
      )}
      {dados && <Detalhe dados={dados} aoRecarregar={detalhe.recarregar} />}
    </div>
  );
}

/** A investigação de uma empresa: situação, meta, análise, gasto e os controles (#357). */
export default function InvestigacaoDaEmpresa() {
  const { id = "", execucao = "" } = useParams();
  return <Tela key={execucao} prospeccao={id} id={execucao} />;
}
