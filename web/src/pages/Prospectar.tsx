import { useEffect, useRef, useState } from "react";
import { mensagemDoErro } from "../execucoes/fonte";
import { useProspeccao } from "../prospeccao/contexto";
import type { PlanoCriado, ProspeccaoIniciada } from "../prospeccao/fonte";
import {
  VALORES_INICIAIS,
  type ValoresDoFormulario,
} from "../prospeccao/formulario";
import type { QueryPlan } from "../prospeccao/tipos";
import "./Prospectar.css";
import { ProspectarFormulario } from "./ProspectarFormulario";
import { ProspectarRevisao } from "./ProspectarRevisao";

function Iniciada({
  iniciada,
  aoRecomecar,
}: {
  iniciada: ProspeccaoIniciada;
  aoRecomecar: () => void;
}) {
  const titulo = useRef<HTMLHeadingElement>(null);
  useEffect(() => titulo.current?.focus(), []);
  return (
    <section aria-labelledby="pq-iniciada" className="card pq-iniciada">
      <h2 id="pq-iniciada" ref={titulo} tabIndex={-1}>
        Início simulado da prospecção
      </h2>
      <p role="status">
        O início da prospecção{" "}
        <span className="mono">{iniciada.prospecting_run_id}</span> é simulado,
        com dados de exemplo. Nenhuma execução foi criada e nada aparece em
        Execuções.
      </p>
      <p className="muted">
        O orçamento confirmado seria o limite de leitura de uma execução real.
      </p>
      <div className="pq-acoes">
        <button type="button" className="btn ghost" onClick={aoRecomecar}>
          Nova prospecção
        </button>
      </div>
    </section>
  );
}

export default function Prospectar() {
  const { fonte } = useProspeccao();
  const [valores, setValores] = useState<ValoresDoFormulario>(VALORES_INICIAIS);
  const [criado, setCriado] = useState<PlanoCriado | null>(null);
  const [iniciada, setIniciada] = useState<ProspeccaoIniciada | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const trava = useRef(false);
  const titulo = useRef<HTMLHeadingElement>(null);
  const voltou = useRef(false);

  // Ao voltar da revisão para o formulário, o foco vai para o título do formulário.
  useEffect(() => {
    if (criado === null && iniciada === null && voltou.current) {
      voltou.current = false;
      titulo.current?.focus();
    }
  }, [criado, iniciada]);

  async function revisar(plano: QueryPlan) {
    if (trava.current) return;
    trava.current = true;
    setOcupado(true);
    setErro(null);
    try {
      setCriado(await fonte.criarPlano(plano));
    } catch (e) {
      setErro(mensagemDoErro(e));
    } finally {
      trava.current = false;
      setOcupado(false);
    }
  }

  function recomecar(limpar: boolean) {
    voltou.current = true;
    if (limpar) setValores(VALORES_INICIAIS);
    setCriado(null);
    setIniciada(null);
  }

  return (
    <div className="page prospectar">
      <header className="page-head">
        <div>
          <h1>Prospectar</h1>
          <p>
            Defina o plano, revise a prévia e confirme o orçamento antes de
            iniciar.
          </p>
        </div>
        <span className="tag dot neutral">Dados de exemplo</span>
      </header>
      {iniciada ? (
        <Iniciada iniciada={iniciada} aoRecomecar={() => recomecar(true)} />
      ) : criado ? (
        <ProspectarRevisao
          key={criado.plano_sha256}
          criado={criado}
          aprovacao={valores.aprovacao}
          aoEditar={() => recomecar(false)}
          aoIniciada={setIniciada}
        />
      ) : (
        <>
          <h2 id="pq-plano-titulo" ref={titulo} tabIndex={-1}>
            Plano da prospecção
          </h2>
          <ProspectarFormulario
            valores={valores}
            aoMudar={setValores}
            aoRevisar={(plano) => void revisar(plano)}
            ocupado={ocupado}
            erroDaFonte={erro}
          />
        </>
      )}
    </div>
  );
}
