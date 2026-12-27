import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { resumoDaAnalise } from "../../execucoes/analiseFrases";
import { RecarregarAnalise } from "../../execucoes/BlocoDaAnalise";
import { type Investigacao, rotaDaEmpresa } from "../../execucoes/investigacao";
import {
  lugarDe,
  nomeDe,
  situacaoDe,
} from "../../execucoes/investigacaoFrases";
import { LimiteDaInvestigacao } from "../../execucoes/LimiteDaInvestigacao";
import { EstadoTag } from "../../execucoes/rotulos";
import { plural } from "../../pages/ProspectarResumo";
import type { EmpresaEscolhida } from "./empresas";
import { ErroDaInvestigacao } from "./erros";
import { InformarSite } from "./InformarSite";
import type {
  InicioDaInvestigacao,
  InvestigacaoListada,
  PedidoDeInicio,
  SiteInformado,
} from "./tipos";
import {
  type ListaDeInvestigacoes,
  listaParou,
  type SituacaoLida,
} from "./useInvestigacoes";

const esperaSite = ({ estado, investigacao }: InvestigacaoListada) =>
  estado === "na_fila" && investigacao.aguardando === "site";

/** Acha a empresa da prévia pela `identidade`; enquanto a resposta não a traz, pela execução. */
function ligarEscolhidas(empresas: readonly EmpresaEscolhida[]) {
  const porIdentidade = new Map(empresas.map((e) => [e.identidade, e]));
  const porExecucao = new Map(empresas.map((e) => [e.investigation_run_id, e]));
  return ({ investigation_run_id, investigacao }: InvestigacaoListada) =>
    porIdentidade.get(investigacao.candidato.identidade ?? "") ??
    porExecucao.get(investigation_run_id);
}

/** Quantas empresas da lista há em cada situação: "Na fila: 3. Pausada: 1." */
function resumoDasSituacoes(itens: readonly InvestigacaoListada[]): string {
  const contagem = new Map<string, number>();
  for (const { estado, investigacao } of itens) {
    const { texto } = situacaoDe(estado, investigacao).rotulo;
    contagem.set(texto, (contagem.get(texto) ?? 0) + 1);
  }
  return [...contagem]
    .map(([texto, n]) => `${texto}: ${n.toLocaleString("pt-BR")}.`)
    .join(" ");
}

/** Por que a lista parou de ser conferida sem todas as análises; nulo se não há o que dizer. */
function avisoDaAnalise(dados: SituacaoLida): string | null {
  if (!listaParou(dados)) return null;
  const faltam = dados.analises.filter((a) => a === "nao_apareceu").length;
  if (faltam > 0)
    return `A análise de ${plural(faltam, "empresa", "empresas")} ainda não apareceu. A tela parou de conferir sozinha.`;
  return dados.analises.includes("leitura_desligada")
    ? resumoDaAnalise("leitura_desligada", null)
    : null;
}

/** A contagem por situação, anunciada quando muda, e o que fazer quando falta a análise. */
function ResumoDaLista({ lista }: { lista: ListaDeInvestigacoes }) {
  const aviso = lista.dados && avisoDaAnalise(lista.dados);
  return (
    <>
      <p role="status" className="muted">
        {resumoDasSituacoes(lista.dados?.itens ?? [])}
        {aviso && ` ${aviso}`}
      </p>
      {aviso && <RecarregarAnalise aoClicar={lista.recarregar} />}
    </>
  );
}

/** O nome e o lugar da resposta; o que ela não trouxe vem da prévia. */
function quem(
  { candidato }: Investigacao,
  escolhida: EmpresaEscolhida | undefined,
) {
  return {
    nome: nomeDe(candidato.nome ?? escolhida?.nome ?? null),
    lugar: lugarDe(
      candidato.municipio ?? escolhida?.municipio ?? null,
      candidato.uf ?? escolhida?.uf ?? null,
    ),
  };
}

interface SiteDaLista {
  /** O formulário do site desta empresa está aberto. */
  aberto: boolean;
  /** Os limites confirmados vieram inteiros; sem eles não há como montar o pedido. */
  completo: boolean;
  grupo: string;
  aoAbrir: () => void;
  aoFechar: () => void;
  aoSalvar: (site: SiteInformado, nome: string) => Promise<void>;
}

/** O que a pessoa pode fazer numa empresa que espera o site: abrir o formulário e enviar. */
function InformarNaLista({
  site,
  run,
  nome,
  escolhida,
}: {
  site: SiteDaLista;
  run: string;
  nome: string;
  escolhida: EmpresaEscolhida | undefined;
}) {
  if (escolhida === undefined || !site.completo)
    return (
      <p className="muted">
        Não dá para informar o site agora, porque a resposta veio incompleta.
        Atualize a lista.
      </p>
    );
  if (site.aberto)
    return (
      <InformarSite
        grupo={site.grupo}
        empresa={escolhida}
        enviar={(novo) => site.aoSalvar(novo, nome)}
        aoFechar={site.aoFechar}
      />
    );
  return (
    <button
      type="button"
      className="btn ghost sm"
      data-informar={run}
      onClick={site.aoAbrir}
    >
      Informar o site <span className="sr-only">de {nome}</span>
    </button>
  );
}

function Empresa({
  prospeccaoId,
  item,
  escolhida,
  site,
}: {
  prospeccaoId: string;
  item: InvestigacaoListada;
  escolhida: EmpresaEscolhida | undefined;
  site: SiteDaLista;
}) {
  const { nome, lugar } = quem(item.investigacao, escolhida);
  const { rotulo, frase } = situacaoDe(item.estado, item.investigacao);
  const run = item.investigation_run_id;
  return (
    <li className="card iv-linha">
      <div className="iv-quem">
        <Link to={rotaDaEmpresa(prospeccaoId, run)}>{nome}</Link>
        <span className="muted">{lugar}</span>
      </div>
      <div className="iv-situacao">
        <EstadoTag rotulo={rotulo} />
        <span>{frase}</span>
      </div>
      {(esperaSite(item) || site.aberto) && (
        <InformarNaLista
          site={site}
          run={run}
          nome={nome}
          escolhida={escolhida}
        />
      )}
    </li>
  );
}

/** O fim da lista: o que não pôde ser lido, quantas aparecem e o botão da página seguinte. */
function FimDaLista({ lista }: { lista: ListaDeInvestigacoes }) {
  const { dados, carregandoMais, carregarMais } = lista;
  if (dados === null) return null;
  const { ilegiveis, total, itens, proximo } = dados;
  return (
    <>
      {ilegiveis > 0 && (
        <p className="exec-aviso">
          {plural(ilegiveis, "empresa veio", "empresas vieram")} sem
          identificação e não {ilegiveis === 1 ? "aparece" : "aparecem"} na
          lista.
        </p>
      )}
      {total !== null && (
        <p className="muted" role="status">
          Mostrando {itens.length.toLocaleString("pt-BR")} de{" "}
          {plural(total, "empresa", "empresas")}.
        </p>
      )}
      {proximo !== null && (
        <button
          type="button"
          className="btn ghost"
          aria-disabled={carregandoMais}
          aria-busy={carregandoMais}
          onClick={(e) => {
            // O segundo clique de um duplo clique não pede outra página (L-071).
            if (!carregandoMais && e.detail <= 1) carregarMais();
          }}
        >
          {carregandoMais ? "Carregando…" : "Carregar mais empresas"}
        </button>
      )}
    </>
  );
}

/** Qual formulário de site está aberto, e o aviso que ele deixa ao fechar. */
function useSiteAberto(
  { dados, recarregar }: ListaDeInvestigacoes,
  enviar: (site: SiteInformado) => Promise<InicioDaInvestigacao>,
) {
  const [aberto, setAberto] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [aviso, setAviso] = useState<{ texto: string } | null>(null);
  const tentou = useRef(false);
  const item = dados?.itens.find((i) => i.investigation_run_id === aberto);
  // O formulário vale só enquanto a empresa espera o site (L-110). Com o pedido no ar ele fica:
  // a mudança pode ser a que o próprio pedido fez.
  const mudou =
    aberto !== null && !enviando && !(item !== undefined && esperaSite(item));
  useEffect(() => {
    if (!mudou) return;
    setAberto(null);
    setAviso({
      texto: tentou.current
        ? "A situação da empresa mudou, e o formulário do site foi fechado. Confira a lista."
        : "A situação da empresa mudou, e o formulário do site foi fechado. Nada foi enviado.",
    });
  }, [mudou]);
  return {
    aberto: mudou ? null : aberto,
    aviso,
    abrir(run: string) {
      tentou.current = false;
      setAviso(null);
      setAberto(run);
    },
    fechar: () => setAberto(null),
    async salvar(site: SiteInformado, nome: string) {
      tentou.current = true;
      setEnviando(true);
      try {
        const { sites_gravados } = await enviar(site);
        setAberto(null);
        setAviso({
          texto:
            sites_gravados === 0
              ? `O site de ${nome} já estava salvo. Nada mudou.`
              : `Site de ${nome} salvo. Ela entra na fila.`,
        });
      } finally {
        setEnviando(false);
        recarregar();
      }
    },
  };
}

/** A situação de cada empresa depois da confirmação, com o gasto de todas no alto. */
export function AcompanharInvestigacao({
  prospeccaoId,
  lista,
  empresas,
  enviar,
}: {
  prospeccaoId: string;
  lista: ListaDeInvestigacoes;
  empresas: readonly EmpresaEscolhida[];
  enviar: (pedido: PedidoDeInicio) => Promise<InicioDaInvestigacao>;
}) {
  const itens = lista.dados?.itens ?? [];
  const confirmado = lista.dados?.orcamento.confirmado ?? null;
  const orcamento =
    itens.find((i) => i.investigacao.orcamento)?.investigacao.orcamento ?? null;
  // O pedido repete os limites que o servidor guardou, não os que esta tela lembra.
  const limites = confirmado === "incompleto" ? null : confirmado;
  const escolhidaDe = ligarEscolhidas(empresas);
  const site = useSiteAberto(lista, async (novo) => {
    if (limites === null) throw new ErroDaInvestigacao("resposta_inesperada");
    return enviar({ confirmacao_orcamento: limites, sites: [novo] });
  });
  const mensagem = useRef<HTMLParagraphElement>(null);
  const caixa = useRef<HTMLUListElement>(null);
  const voltarPara = useRef<string | null>(null);

  useEffect(() => {
    if (site.aviso) mensagem.current?.focus();
  }, [site.aviso]);

  // "Fechar sem salvar" devolve o foco ao botão que abriu o formulário.
  useEffect(() => {
    if (site.aberto !== null || voltarPara.current === null) return;
    const run = voltarPara.current;
    voltarPara.current = null;
    for (const botao of caixa.current?.querySelectorAll<HTMLElement>(
      "[data-informar]",
    ) ?? [])
      if (botao.dataset.informar === run) botao.focus();
  }, [site.aberto]);

  return (
    <>
      <LimiteDaInvestigacao orcamento={orcamento} />
      <section aria-labelledby="iv-acompanhar" className="iv-lista">
        <h2 id="iv-acompanhar" tabIndex={-1}>
          Empresas
        </h2>
        <ResumoDaLista lista={lista} />
        {site.aviso && (
          <p ref={mensagem} tabIndex={-1} role="status" className="exec-aviso">
            {site.aviso.texto}
          </p>
        )}
        <ul className="iv-linhas" ref={caixa}>
          {itens.map((item, posicao) => {
            const run = item.investigation_run_id;
            return (
              <Empresa
                key={run}
                prospeccaoId={prospeccaoId}
                item={item}
                escolhida={escolhidaDe(item)}
                site={{
                  aberto: site.aberto === run,
                  completo: limites !== null,
                  grupo: `iv-informar-${posicao}`,
                  aoAbrir: () => site.abrir(run),
                  aoFechar: () => {
                    voltarPara.current = run;
                    site.fechar();
                  },
                  aoSalvar: site.salvar,
                }}
              />
            );
          })}
        </ul>
        <FimDaLista lista={lista} />
      </section>
    </>
  );
}
