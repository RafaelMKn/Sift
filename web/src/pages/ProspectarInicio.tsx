import { type MouseEvent, useEffect, useRef, useState } from "react";
import { mensagemDoErro } from "../execucoes/fonte";
import { useProspeccao } from "../prospeccao/contexto";
import {
  type ConfirmacaoDeOrcamento,
  ErroFonte,
  type ProspeccaoIniciada,
  type SelecaoDoPedido,
} from "../prospeccao/fonte";
import { TEXTO_DA_META } from "../prospeccao/rotulos";
import type { QueryPlan } from "../prospeccao/tipos";
import { AvisoDaPagina } from "./ProspectarPrevia";

const plural = (n: number, um: string, varios: string) =>
  `${n.toLocaleString("pt-BR")} ${n === 1 ? um : varios}`;

/**
 * O passo explícito do orçamento e o botão de iniciar. Manual e automático
 * chamam a mesma `iniciar` da fonte; só a seleção do pedido muda. Um segundo
 * clique é ignorado: enquanto o pedido não volta, depois que ele deu certo e no
 * segundo clique de um duplo clique (`detail > 1`), mesmo que a fonte responda na
 * hora e solte a trava entre os dois cliques.
 */
export function ProspectarInicio({
  sha,
  plano,
  manual,
  selecionados,
  aoIniciada,
}: {
  sha: string;
  plano: QueryPlan;
  manual: boolean;
  selecionados: ReadonlySet<string>;
  aoIniciada: (iniciada: ProspeccaoIniciada) => void;
}) {
  const { fonte } = useProspeccao();
  const [confirmacao, setConfirmacao] = useState<ConfirmacaoDeOrcamento | null>(
    null,
  );
  const [ocupado, setOcupado] = useState<"confirmar" | "iniciar" | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const trava = useRef(false);
  const concluido = useRef(false);
  const botao = useRef<HTMLButtonElement>(null);
  const botaoDoOrcamento = useRef<HTMLButtonElement>(null);
  const aviso = useRef<HTMLParagraphElement>(null);
  const devolverFoco = useRef<"botao" | "aviso" | null>(null);

  // Botão desabilitado perde o foco; ao fim do pedido ele volta para o próximo controle útil.
  useEffect(() => {
    if (ocupado !== null || !devolverFoco.current) return;
    const alvo =
      devolverFoco.current === "botao"
        ? botao.current
        : (aviso.current ?? botaoDoOrcamento.current);
    devolverFoco.current = null;
    alvo?.focus();
  }, [ocupado]);

  const semSelecao = manual && selecionados.size === 0;

  async function executar(
    tipo: "confirmar" | "iniciar",
    foco: "botao" | "aviso",
    acao: () => Promise<void>,
  ) {
    if (trava.current || concluido.current) return;
    trava.current = true;
    devolverFoco.current = foco;
    setErro(null);
    setOcupado(tipo);
    try {
      await acao();
    } catch (e) {
      setErro(`Não foi possível ${tipo}: ${mensagemDoErro(e)}`);
      if (e instanceof ErroFonte && e.codigo === "orcamento_nao_confirmado")
        setConfirmacao(null);
    } finally {
      trava.current = false;
      setOcupado(null);
    }
  }

  const confirmar = (e: MouseEvent) =>
    e.detail > 1
      ? undefined
      : executar("confirmar", "aviso", async () => {
          setConfirmacao(await fonte.confirmarOrcamento(sha, plano.orcamento));
        });

  const iniciar = (e: MouseEvent) =>
    e.detail > 1 || !confirmacao || semSelecao
      ? undefined
      : executar("iniciar", "botao", async () => {
          const selecao: SelecaoDoPedido = manual
            ? {
                modo: "manual",
                identidades: (await fonte.selecionar(sha, [...selecionados]))
                  .identidades,
              }
            : { modo: "automatica" };
          const iniciada = await fonte.iniciar({
            plano_sha256: sha,
            confirmacao,
            selecao,
          });
          concluido.current = true;
          aoIniciada(iniciada);
        });

  return (
    <section aria-labelledby="pq-inicio" className="card pq-inicio">
      <h2 id="pq-inicio">Orçamento e início</h2>
      <p>
        Esta prospecção pode ler até{" "}
        <strong>{plural(plano.orcamento, "registro", "registros")}</strong> das
        fontes para tentar chegar a{" "}
        <strong>{plural(plano.meta, "candidato", "candidatos")}</strong>.{" "}
        {TEXTO_DA_META}
      </p>
      {confirmacao ? (
        <p ref={aviso} tabIndex={-1} role="status" className="pq-ok">
          Orçamento de {plural(confirmacao.orcamento, "registro", "registros")}{" "}
          confirmado.
        </p>
      ) : (
        <div className="pq-acoes">
          <button
            ref={botaoDoOrcamento}
            type="button"
            className="btn ghost"
            aria-busy={ocupado === "confirmar"}
            disabled={ocupado !== null}
            onClick={confirmar}
          >
            {ocupado === "confirmar"
              ? "Confirmando…"
              : `Confirmar orçamento de ${plural(plano.orcamento, "registro", "registros")}`}
          </button>
        </div>
      )}
      {manual && (
        <p id="pq-dica-selecao" className="muted" aria-live="polite">
          {semSelecao
            ? "Nenhum candidato selecionado. Escolha ao menos um na prévia."
            : `${plural(selecionados.size, "candidato selecionado", "candidatos selecionados")}.`}
        </p>
      )}
      {erro && (
        <AvisoDaPagina titulo="A prospecção não começou." detalhe={erro} />
      )}
      <div className="pq-acoes">
        <button
          ref={botao}
          type="button"
          className="btn"
          disabled={!confirmacao || semSelecao || ocupado !== null}
          aria-busy={ocupado === "iniciar"}
          aria-describedby={manual ? "pq-dica-selecao" : undefined}
          onClick={iniciar}
        >
          {ocupado === "iniciar" ? "Iniciando…" : "Iniciar prospecção"}
        </button>
        {!confirmacao && (
          <span className="muted">
            Confirme o orçamento para poder iniciar.
          </span>
        )}
      </div>
    </section>
  );
}
