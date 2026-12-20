import { useEffect, useRef, useState } from "react";
import { mensagemDoErro } from "../execucoes/fonte";
import { useProspeccao } from "../prospeccao/contexto";
import { ErroFonte } from "../prospeccao/fonte";
import type { Prospeccao, ResultadoDaSelecao } from "../prospeccao/tiposApi";
import { useEnvioUnico } from "./ProspectarEnvio";
import { AvisoDaPagina } from "./ProspectarPrevia";
import { plural } from "./ProspectarResumo";

export const ROTULO_DO_MODO = {
  automatica: "automático",
  manual: "manual",
} as const;

/**
 * Como a seleção que já existe foi feita, para o 409: lido da própria prospecção, nunca
 * do pedido que a pessoa acabou de fazer.
 */
async function comoFoiFeita(
  fonte: ReturnType<typeof useProspeccao>["fonte"],
  id: string,
): Promise<string> {
  try {
    const feita = await fonte.ler(id);
    if (feita.modo_selecao === null || feita.total_selecionados === null)
      return "";
    return ` Ela foi feita no modo ${ROTULO_DO_MODO[feita.modo_selecao]}, com ${plural(feita.total_selecionados, "candidato", "candidatos")}.`;
  } catch {
    return "";
  }
}

/**
 * A seleção. Manual e automática são a mesma operação da fonte (`selecionar`), só com o
 * `modo` do pedido diferente: a automática leva todos os candidatos da prévia e a manual,
 * os marcados. Repetir a mesma seleção devolve sucesso sem criar nada de novo; uma seleção
 * diferente da feita é recusada com o motivo (409).
 */
export function ProspectarSelecao({
  prospeccao,
  manual,
  selecionados,
  aoSelecionada,
}: {
  prospeccao: Prospeccao;
  manual: boolean;
  selecionados: ReadonlySet<string>;
  aoSelecionada: (resultado: ResultadoDaSelecao) => void;
}) {
  const { fonte } = useProspeccao();
  const [erro, setErro] = useState<string | null>(null);
  const { ocupado, enviar, gesto } = useEnvioUnico();
  const botao = useRef<HTMLButtonElement>(null);
  const devolverFoco = useRef(false);

  // Botão desabilitado perde o foco; ao fim do pedido ele volta para o botão.
  useEffect(() => {
    if (ocupado || !devolverFoco.current) return;
    devolverFoco.current = false;
    botao.current?.focus();
  }, [ocupado]);

  const semCandidatos = prospeccao.total === 0;
  const semSelecao = manual && selecionados.size === 0;

  const selecionar = () => {
    if (semCandidatos || semSelecao) return;
    setErro(null);
    devolverFoco.current = true;
    void enviar(
      async (concluir) => {
        const resultado = await fonte.selecionar(
          prospeccao.prospecting_run_id,
          manual
            ? { modo: "manual", identidades: [...selecionados] }
            : { modo: "automatica" },
        );
        concluir();
        aoSelecionada(resultado);
      },
      async (e) => {
        const detalhe =
          e instanceof ErroFonte && e.codigo === "selecao_ja_feita"
            ? await comoFoiFeita(fonte, prospeccao.prospecting_run_id)
            : "";
        setErro(`${mensagemDoErro(e)}${detalhe}`);
      },
    );
  };

  return (
    <section aria-labelledby="pq-selecao" className="card pq-inicio">
      <h2 id="pq-selecao">Seleção</h2>
      <p>
        Selecionar cria uma execução na fila para cada candidato escolhido; os
        ambíguos ficam de fora. O início de cada execução é do executor, não
        desta tela.
      </p>
      {manual ? (
        <p id="pq-dica-selecao" className="muted" aria-live="polite">
          {semSelecao
            ? "Nenhum candidato selecionado. Escolha ao menos um na prévia."
            : `${plural(selecionados.size, "candidato selecionado", "candidatos selecionados")}.`}
        </p>
      ) : (
        <p id="pq-dica-selecao" className="muted">
          {semCandidatos
            ? "A prévia não tem candidatos para selecionar."
            : `Aprovação automática: os ${plural(prospeccao.total, "candidato", "candidatos")} da prévia serão selecionados.`}
        </p>
      )}
      {erro && (
        <AvisoDaPagina titulo="A seleção não foi feita." detalhe={erro} />
      )}
      <div className="pq-acoes">
        <button
          ref={botao}
          type="button"
          className="btn"
          disabled={semCandidatos || semSelecao || ocupado}
          aria-busy={ocupado}
          aria-describedby="pq-dica-selecao"
          onClick={gesto(selecionar)}
        >
          {ocupado
            ? "Selecionando…"
            : manual
              ? "Selecionar os escolhidos"
              : "Selecionar todos os candidatos"}
        </button>
      </div>
    </section>
  );
}
