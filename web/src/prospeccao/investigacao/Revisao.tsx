import { type MouseEvent, useEffect, useRef } from "react";
import { dados } from "../../execucoes/investigacaoFrases";
import { semRepeticao } from "../../execucoes/teclado";
import { AvisoDaPagina } from "../../pages/ProspectarPrevia";
import { plural } from "../../pages/ProspectarResumo";
import type { LimitesDaInvestigacao, PedidoDeInicio } from "./tipos";

/** O que a pessoa precisa saber antes de confirmar um limite que não muda depois. */
function avisosDe(
  limites: LimitesDaInvestigacao,
  comSite: number,
  semSite: number,
  bytesPorEmpresa: number,
): string[] {
  const avisos: string[] = [];
  if (limites.tokens === 0)
    avisos.push(
      "Sem tokens de IA, o Sift não vai sugerir oportunidades com IA nesta prospecção. Isto não muda depois.",
    );
  if (comSite === 0)
    avisos.push(
      "Nenhuma empresa tem site. Nada será lido até você informar um.",
    );
  if (semSite > 0 && comSite > 0)
    avisos.push(
      `${plural(semSite, "empresa fica", "empresas ficam")} aguardando o site. Você pode informar depois.`,
    );
  if (limites.bytes < bytesPorEmpresa)
    avisos.push(
      `O limite de dados é menor do que o sugerido para uma empresa, ${dados(bytesPorEmpresa)}. Pode não dar para ler nenhum site.`,
    );
  if (limites.acoes < comSite)
    avisos.push(
      "O limite tem menos ações do que empresas com site. Algumas vão parar sem leitura.",
    );
  return avisos;
}

/** A revisão e o único botão que envia. Voltar mantém tudo o que foi preenchido. */
export function Revisao({
  pedido,
  semSite,
  bytesPorEmpresa,
  ocupado,
  erro,
  leituraAtiva,
  aoConfirmar,
  aoVoltar,
}: {
  pedido: PedidoDeInicio;
  semSite: number;
  /** A parte de uma empresa na sugestão de dados. */
  bytesPorEmpresa: number;
  ocupado: boolean;
  erro: string | null;
  leituraAtiva: boolean;
  /** Já com a proteção do duplo clique. */
  aoConfirmar: (e: MouseEvent) => void;
  aoVoltar: () => void;
}) {
  const titulo = useRef<HTMLHeadingElement>(null);
  const botao = useRef<HTMLButtonElement>(null);
  const devolverFoco = useRef(false);
  const limites = pedido.confirmacao_orcamento;
  const comSite = pedido.sites.length;
  const avisos = avisosDe(limites, comSite, semSite, bytesPorEmpresa);

  // O foco vai ao título, não ao botão: Enter segurado no passo anterior não confirma nada.
  useEffect(() => titulo.current?.focus(), []);

  // Botão desabilitado perde o foco; se o pedido falhar, ele volta para o botão.
  useEffect(() => {
    if (ocupado) {
      devolverFoco.current = true;
      return;
    }
    if (!devolverFoco.current) return;
    devolverFoco.current = false;
    botao.current?.focus();
  }, [ocupado]);

  return (
    <section aria-labelledby="iv-revisao" className="card pq-inicio">
      <h2 id="iv-revisao" ref={titulo} tabIndex={-1}>
        Revise e confirme
      </h2>
      <dl className="pq-resumo-plano">
        <div>
          <dt>Ações</dt>
          <dd>até {limites.acoes.toLocaleString("pt-BR")}</dd>
        </div>
        <div>
          <dt>Dados</dt>
          <dd>até {dados(limites.bytes)}</dd>
        </div>
        <div>
          <dt>Tokens de IA</dt>
          <dd>
            {limites.tokens === 0
              ? "nenhum"
              : `até ${limites.tokens.toLocaleString("pt-BR")}`}
          </dd>
        </div>
        <div>
          <dt>Empresas com site</dt>
          <dd>{comSite.toLocaleString("pt-BR")}</dd>
        </div>
        <div>
          <dt>Empresas aguardando o site</dt>
          <dd>{semSite.toLocaleString("pt-BR")}</dd>
        </div>
      </dl>
      {avisos.length > 0 && (
        <div className="pq-aviso">
          <ul>
            {avisos.map((a) => (
              <li key={a}>{a}</li>
            ))}
          </ul>
        </div>
      )}
      <p>
        Depois de confirmar, o limite não muda.{" "}
        {leituraAtiva
          ? "A leitura de sites está ligada: confirmar começa a ler os sites informados."
          : "Com o leitor de sites desligado, confirmar não inicia leituras reais."}
        {!erro && !ocupado && " Nada foi enviado até aqui."}
      </p>
      {erro && (
        <AvisoDaPagina titulo="Não foi possível confirmar." detalhe={erro} />
      )}
      <div className="pq-acoes">
        <button
          ref={botao}
          type="button"
          className="btn"
          disabled={ocupado}
          aria-busy={ocupado}
          onKeyDown={semRepeticao}
          onClick={aoConfirmar}
        >
          {ocupado ? "Confirmando…" : "Confirmar limite e começar"}
        </button>
        <button
          type="button"
          className="btn ghost"
          disabled={ocupado}
          onKeyDown={semRepeticao}
          onClick={aoVoltar}
        >
          Voltar e mudar
        </button>
      </div>
    </section>
  );
}
