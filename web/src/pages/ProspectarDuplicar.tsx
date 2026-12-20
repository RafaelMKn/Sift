import { useEffect, useRef, useState } from "react";
import { mensagemDoErro } from "../execucoes/fonte";
import { useProspeccao } from "../prospeccao/contexto";
import type { Prospeccao } from "../prospeccao/tiposApi";
import { useEnvioUnico } from "./ProspectarEnvio";
import { AvisoDaPagina } from "./ProspectarPrevia";
import { plural } from "./ProspectarResumo";

/**
 * Duplicar cria outra prospecção do mesmo plano congelado. A cópia lê as fontes de novo,
 * então pede a confirmação do orçamento outra vez, contra o plano congelado (não contra o
 * que o formulário tem agora). Antes da confirmação, nada sai.
 */
export function ProspectarDuplicar({
  prospeccao,
  aoDuplicada,
}: {
  prospeccao: Prospeccao;
  aoDuplicada: (copia: Prospeccao) => void;
}) {
  const { fonte } = useProspeccao();
  const [aberto, setAberto] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const { ocupado, enviar, gesto } = useEnvioUnico();
  const titulo = useRef<HTMLHeadingElement>(null);
  const { meta, orcamento } = prospeccao.plano;

  useEffect(() => {
    if (aberto) titulo.current?.focus();
  }, [aberto]);

  const duplicar = () => {
    setErro(null);
    void enviar(
      async (concluir) => {
        const copia = await fonte.duplicar(prospeccao.prospecting_run_id, {
          meta,
          orcamento,
        });
        concluir();
        aoDuplicada(copia);
      },
      (e) => setErro(mensagemDoErro(e)),
    );
  };

  if (!aberto)
    return (
      <button
        type="button"
        className="btn ghost sm"
        onClick={() => setAberto(true)}
      >
        Duplicar prospecção
      </button>
    );
  return (
    <section aria-labelledby="pq-duplicar" className="card pq-duplicar">
      <h3 id="pq-duplicar" ref={titulo} tabIndex={-1}>
        Duplicar prospecção
      </h3>
      <p>
        A cópia usa o mesmo plano e lê as fontes de novo: até{" "}
        <strong>{plural(orcamento, "registro", "registros")}</strong> para
        chegar a <strong>{plural(meta, "candidato", "candidatos")}</strong>. A
        original não muda. Confirme o orçamento do plano congelado para
        duplicar.
      </p>
      {erro && (
        <AvisoDaPagina
          titulo="A prospecção não foi duplicada."
          detalhe={erro}
        />
      )}
      <div className="pq-acoes">
        <button
          type="button"
          className="btn"
          disabled={ocupado}
          aria-busy={ocupado}
          onClick={gesto(duplicar)}
        >
          {ocupado
            ? "Duplicando…"
            : `Confirmar orçamento de ${plural(orcamento, "registro", "registros")} e duplicar`}
        </button>
        <button
          type="button"
          className="btn ghost"
          disabled={ocupado}
          onClick={() => setAberto(false)}
        >
          Cancelar
        </button>
      </div>
    </section>
  );
}
