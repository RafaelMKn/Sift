import { useEffect, useRef, useState } from "react";
import type { Aprovacao } from "../prospeccao/formulario";
import type { Prospeccao, ResultadoDaSelecao } from "../prospeccao/tiposApi";
import { ProspectarDuplicar } from "./ProspectarDuplicar";
import { ProspectarPrevia } from "./ProspectarPrevia";
import { ResumoDoPlano } from "./ProspectarResumo";
import { ProspectarSelecao } from "./ProspectarSelecao";

/** A prospecção criada: o plano congelado, a prévia paginada com seleção e as ações. */
export function ProspectarRevisao({
  prospeccao,
  aprovacao,
  aoEditar,
  aoDuplicada,
  aoSelecionada,
}: {
  prospeccao: Prospeccao;
  aprovacao: Aprovacao;
  aoEditar: () => void;
  aoDuplicada: (copia: Prospeccao) => void;
  aoSelecionada: (resultado: ResultadoDaSelecao) => void;
}) {
  const [selecionados, setSelecionados] = useState<ReadonlySet<string>>(
    new Set(),
  );
  const titulo = useRef<HTMLHeadingElement>(null);
  const manual = aprovacao === "manual";
  const { plano, plano_sha256: sha } = prospeccao;

  useEffect(() => titulo.current?.focus(), []);

  function alternar(identidade: string, marcado: boolean) {
    setSelecionados((antes) => {
      const depois = new Set(antes);
      if (marcado) depois.add(identidade);
      else depois.delete(identidade);
      return depois;
    });
  }

  return (
    <div className="pq-revisao">
      <section aria-labelledby="pq-criada" className="card pq-plano">
        <h2 id="pq-criada" ref={titulo} tabIndex={-1}>
          Prospecção criada
        </h2>
        <ResumoDoPlano plano={plano} aprovacao={aprovacao} />
        <p className="muted">
          Prospecção{" "}
          <span className="mono">{prospeccao.prospecting_run_id}</span>, plano{" "}
          <span className="mono">{sha.slice(0, 12)}</span>
          {prospeccao.duplicada_de && (
            <>
              , duplicada de{" "}
              <span className="mono">{prospeccao.duplicada_de}</span>
            </>
          )}
          . O plano e a prévia ficam congelados; editar o plano e criar de novo
          gera outra prospecção.
        </p>
        <div className="pq-acoes">
          <button type="button" className="btn ghost sm" onClick={aoEditar}>
            Editar plano
          </button>
          <ProspectarDuplicar
            prospeccao={prospeccao}
            aoDuplicada={aoDuplicada}
          />
        </div>
      </section>
      <ProspectarPrevia
        id={prospeccao.prospecting_run_id}
        plano={plano}
        manual={manual}
        selecionados={selecionados}
        aoAlternar={alternar}
        aoEditar={aoEditar}
      />
      <ProspectarSelecao
        prospeccao={prospeccao}
        manual={manual}
        selecionados={selecionados}
        aoSelecionada={aoSelecionada}
      />
    </div>
  );
}
