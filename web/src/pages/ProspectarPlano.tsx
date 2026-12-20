import { useEffect, useRef, useState } from "react";
import { mensagemDoErro } from "../execucoes/fonte";
import { useProspeccao } from "../prospeccao/contexto";
import { ErroFonte } from "../prospeccao/fonte";
import type { Aprovacao } from "../prospeccao/formulario";
import { TEXTO_DA_META } from "../prospeccao/rotulos";
import type { QueryPlan } from "../prospeccao/tipos";
import type { Prospeccao } from "../prospeccao/tiposApi";
import { useEnvioUnico } from "./ProspectarEnvio";
import { AvisoDaPagina } from "./ProspectarPrevia";
import { plural, ResumoDoPlano } from "./ProspectarResumo";

/**
 * A revisão do plano e o passo explícito do orçamento. Nada vai ao servidor antes de a
 * pessoa confirmar o orçamento: criar a prévia lê as fontes, então a confirmação vai no
 * pedido de criar (`confirmacao_orcamento`) e o servidor a confere antes de lê-las.
 */
export function ProspectarPlano({
  plano,
  aprovacao,
  aoEditar,
  aoCriada,
}: {
  plano: QueryPlan;
  aprovacao: Aprovacao;
  aoEditar: () => void;
  aoCriada: (criada: Prospeccao) => void;
}) {
  const { fonte } = useProspeccao();
  const [confirmado, setConfirmado] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const { ocupado, enviar, gesto } = useEnvioUnico();
  const titulo = useRef<HTMLHeadingElement>(null);
  const aviso = useRef<HTMLParagraphElement>(null);
  const botaoDoOrcamento = useRef<HTMLButtonElement>(null);
  const botaoDeCriar = useRef<HTMLButtonElement>(null);
  const devolverFoco = useRef(false);

  useEffect(() => titulo.current?.focus(), []);

  // Botão desabilitado perde o foco; ao fim do pedido ele volta para o próximo controle útil.
  useEffect(() => {
    if (ocupado || !devolverFoco.current) return;
    devolverFoco.current = false;
    (botaoDeCriar.current ?? botaoDoOrcamento.current)?.focus();
  }, [ocupado]);

  function confirmar() {
    setConfirmado(true);
    setErro(null);
    queueMicrotask(() => aviso.current?.focus());
  }

  const criar = () => {
    setErro(null);
    devolverFoco.current = true;
    void enviar(
      async (concluir) => {
        const criada = await fonte.criar(plano, {
          meta: plano.meta,
          orcamento: plano.orcamento,
        });
        concluir();
        aoCriada(criada);
      },
      (e) => {
        setErro(mensagemDoErro(e));
        if (e instanceof ErroFonte && e.codigo === "orcamento_nao_confirmado")
          setConfirmado(false);
      },
    );
  };

  return (
    <div className="pq-revisao">
      <section aria-labelledby="pq-plano" className="card pq-plano">
        <h2 id="pq-plano" ref={titulo} tabIndex={-1}>
          Revisão do plano
        </h2>
        <ResumoDoPlano plano={plano} aprovacao={aprovacao} />
        <p className="muted">
          A validação deste formulário não substitui a do servidor.
        </p>
        <div className="pq-acoes">
          <button
            type="button"
            className="btn ghost sm"
            disabled={ocupado}
            onClick={aoEditar}
          >
            Editar plano
          </button>
        </div>
      </section>
      <section aria-labelledby="pq-orcamento" className="card pq-inicio">
        <h2 id="pq-orcamento">Orçamento e prévia</h2>
        <p>
          Esta prospecção pode ler até{" "}
          <strong>{plural(plano.orcamento, "registro", "registros")}</strong>{" "}
          das fontes para tentar chegar a{" "}
          <strong>{plural(plano.meta, "candidato", "candidatos")}</strong>.{" "}
          {TEXTO_DA_META}
        </p>
        <p className="muted">
          Criar a prévia lê as fontes e congela o plano. Por isso o orçamento é
          confirmado antes: até lá, nada é enviado ao servidor.
        </p>
        {confirmado ? (
          <p ref={aviso} tabIndex={-1} role="status" className="pq-ok">
            Orçamento de {plural(plano.orcamento, "registro", "registros")}{" "}
            confirmado.
          </p>
        ) : (
          <div className="pq-acoes">
            <button
              ref={botaoDoOrcamento}
              type="button"
              className="btn ghost"
              onClick={confirmar}
            >
              {`Confirmar orçamento de ${plural(plano.orcamento, "registro", "registros")}`}
            </button>
          </div>
        )}
        {erro && (
          <AvisoDaPagina titulo="A prévia não foi criada." detalhe={erro} />
        )}
        <div className="pq-acoes">
          <button
            ref={botaoDeCriar}
            type="button"
            className="btn"
            disabled={!confirmado || ocupado}
            aria-busy={ocupado}
            onClick={gesto(criar)}
          >
            {ocupado ? "Criando a prévia…" : "Criar prévia"}
          </button>
          {!confirmado && (
            <span className="muted">
              Confirme o orçamento para poder criar a prévia.
            </span>
          )}
        </div>
      </section>
    </div>
  );
}
