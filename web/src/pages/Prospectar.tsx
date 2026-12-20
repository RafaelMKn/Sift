import { useEffect, useRef, useState } from "react";
import {
  VALORES_INICIAIS,
  type ValoresDoFormulario,
} from "../prospeccao/formulario";
import type { QueryPlan } from "../prospeccao/tipos";
import type { Prospeccao, ResultadoDaSelecao } from "../prospeccao/tiposApi";
import "./Prospectar.css";
import { ProspectarFormulario } from "./ProspectarFormulario";
import { ProspectarPlano } from "./ProspectarPlano";
import { ProspectarRevisao } from "./ProspectarRevisao";
import { ProspectarSelecionada } from "./ProspectarSelecionada";

/**
 * Em que passo a pessoa está. O plano só vai ao servidor em `plano`, depois de o orçamento
 * ser confirmado; dali em diante a prospecção existe e é identificada pelo seu id.
 */
type Passo =
  | { passo: "formulario" }
  | { passo: "plano"; plano: QueryPlan }
  | { passo: "criada"; prospeccao: Prospeccao }
  | {
      passo: "selecionada";
      prospeccao: Prospeccao;
      resultado: ResultadoDaSelecao;
    };

export default function Prospectar() {
  const [valores, setValores] = useState<ValoresDoFormulario>(VALORES_INICIAIS);
  const [atual, setAtual] = useState<Passo>({ passo: "formulario" });
  const titulo = useRef<HTMLHeadingElement>(null);
  const voltou = useRef(false);

  // Ao voltar ao formulário, o foco vai para o título do formulário.
  useEffect(() => {
    if (atual.passo === "formulario" && voltou.current) {
      voltou.current = false;
      titulo.current?.focus();
    }
  }, [atual]);

  function recomecar(limpar: boolean) {
    voltou.current = true;
    if (limpar) setValores(VALORES_INICIAIS);
    setAtual({ passo: "formulario" });
  }

  const criada = (prospeccao: Prospeccao) =>
    setAtual({ passo: "criada", prospeccao });

  return (
    <div className="page prospectar">
      <header className="page-head">
        <div>
          <h1>Prospectar</h1>
          <p>
            Defina o plano, confirme o orçamento, revise a prévia e selecione os
            candidatos.
          </p>
        </div>
      </header>
      {atual.passo === "selecionada" ? (
        <ProspectarSelecionada
          prospeccao={atual.prospeccao}
          resultado={atual.resultado}
          aoDuplicada={criada}
          aoRecomecar={() => recomecar(true)}
        />
      ) : atual.passo === "criada" ? (
        <ProspectarRevisao
          key={atual.prospeccao.prospecting_run_id}
          prospeccao={atual.prospeccao}
          aprovacao={valores.aprovacao}
          aoEditar={() => recomecar(false)}
          aoDuplicada={criada}
          aoSelecionada={(resultado) =>
            setAtual({
              passo: "selecionada",
              prospeccao: atual.prospeccao,
              resultado,
            })
          }
        />
      ) : atual.passo === "plano" ? (
        <ProspectarPlano
          plano={atual.plano}
          aprovacao={valores.aprovacao}
          aoEditar={() => recomecar(false)}
          aoCriada={criada}
        />
      ) : (
        <>
          <h2 id="pq-plano-titulo" ref={titulo} tabIndex={-1}>
            Plano da prospecção
          </h2>
          <ProspectarFormulario
            valores={valores}
            aoMudar={setValores}
            aoRevisar={(plano) => setAtual({ passo: "plano", plano })}
          />
        </>
      )}
    </div>
  );
}
