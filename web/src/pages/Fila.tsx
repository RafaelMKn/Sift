import {
  type KeyboardEvent,
  type ReactNode,
  useMemo,
  useRef,
  useState,
} from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  api,
  type Loja,
  ROTULO_DIMENSAO,
  ROTULO_PORTE,
  ROTULO_TIPO_NEGOCIO,
  type StatusIA,
  type StatusServidor,
  type Tarefa,
  type Fila as TFila,
} from "../api";
import { StatusTag } from "../components/StatusTag";
import { useCarregar } from "../hooks";
import { Entrada } from "./fila/Entrada";
import { HistoricoLotes } from "./fila/HistoricoLotes";
import { Ico } from "./fila/icones";
import { Painel } from "./fila/Painel";
import { ProgressoLote, useDisparoLote } from "./fila/Processamento";
import { UploadCsv } from "./fila/UploadCsv";
import {
  DIMENSOES,
  FILTROS,
  type Filtro,
  formatarData,
  gravidadeMax,
  lerCriterio,
  passaBusca,
  passaFiltro,
  ROTULO_ESTADO_DIM,
  SIGLA_DIMENSAO,
} from "./fila/util";
import "./Fila.css";

export default function Fila() {
  const status = useCarregar(api.status);
  const fila = useCarregar(api.fila);
  const tarefas = useCarregar(api.tarefas);
  const lotes = useCarregar(api.lotes);
  const [loteLocal, setLoteLocal] = useState<string | null>(null);
  const [loteTerminado, setLoteTerminado] = useState<string | null>(null);

  const loteRodando = tarefas.dados?.find(
    (t) =>
      t.tipo === "lote" &&
      t.id !== loteTerminado &&
      (t.estado === "na_fila" || t.estado === "rodando"),
  );
  const loteEmAndamento =
    !!loteRodando || (loteLocal !== null && loteLocal !== loteTerminado);
  const loteId = loteRodando?.id ?? loteLocal;

  function recarregarFila() {
    fila.recarregar();
    status.recarregar();
    lotes.recarregar();
  }
  function aoCriarLote(id: string) {
    setLoteLocal(id);
    lotes.recarregar();
  }
  function aoTerminarLote(t: Tarefa) {
    setLoteTerminado(t.id);
    // Em falha ou com aviso, mantém o progresso visível até fechar ou iniciar um novo lote.
    setLoteLocal(t.estado === "falhou" || t.aviso ? t.id : null);
    tarefas.recarregar();
    recarregarFila();
  }
  function fecharLote() {
    setLoteLocal(null);
    tarefas.recarregar();
  }
  function aoErroDisparo() {
    tarefas.recarregar();
    lotes.recarregar();
  }

  const carregando =
    (fila.carregando && !fila.dados) || (status.carregando && !status.dados);
  const erro = fila.erro || status.erro;
  const processamento = {
    loteId,
    aoCriar: aoCriarLote,
    aoTerminar: aoTerminarLote,
    aoFechar: fecharLote,
    aoErro: aoErroDisparo,
  };
  const gestaoLotes = (
    <div className="fila-lotes">
      <UploadCsv
        loteEmAndamento={loteEmAndamento}
        aoCriar={aoCriarLote}
        aoErro={aoErroDisparo}
      />
      <HistoricoLotes
        historico={lotes.dados}
        carregando={lotes.carregando}
        erroLeitura={lotes.erro}
        recarregar={lotes.recarregar}
        aoAtivar={recarregarFila}
      />
    </div>
  );
  return (
    <div className="page fila">
      <Cabecalho
        fila={carregando ? undefined : (fila.dados ?? undefined)}
        acoes={
          !carregando &&
          !!fila.dados?.lojas.length && <Reprocessar {...processamento} />
        }
      />
      {!carregando && !!fila.dados?.lojas.length && (
        <>
          <AvisoIA ia={status.dados?.ia} />
          <Metricas resumo={fila.dados.resumo} />
        </>
      )}
      <Entrada csv={gestaoLotes} />
      {carregando ? (
        <div className="card fila-msg" role="status">
          Carregando a fila…
        </div>
      ) : erro && !fila.dados ? (
        <div className="card fila-msg erro" role="alert">
          <b>Não foi possível carregar a fila.</b>
          <p>{erro}</p>
          <button
            type="button"
            className="btn sm ghost"
            onClick={() => {
              fila.recarregar();
              status.recarregar();
            }}
          >
            Tentar de novo
          </button>
        </div>
      ) : fila.dados?.lojas.length ? (
        <FilaComDados fila={fila.dados} />
      ) : (
        <EstadoVazio status={status.dados} {...processamento} />
      )}
    </div>
  );
}

function Metricas({ resumo }: { resumo: TFila["resumo"] }) {
  const ps = resumo.por_status;
  const metricas = [
    {
      rotulo: "Entradas",
      valor: resumo.total,
      nota: resumo.lote ? "No lote ativo" : undefined,
      icone: "file",
    },
    {
      rotulo: "Raio-X liberado",
      valor: ps.liberada + ps.parcial,
      nota: `${ps.liberada} completas · ${ps.parcial} em parte`,
      icone: "check",
    },
    {
      rotulo: "Falharam",
      valor: ps.falhou,
      nota: ps.duplicada
        ? `+ ${ps.duplicada} ${ps.duplicada === 1 ? "duplicada" : "duplicadas"}`
        : undefined,
      icone: "error",
    },
    {
      rotulo: "Revisão humana",
      valor: ps.revisao_humana,
      nota: "Leads para revisar",
      icone: "person",
    },
    {
      rotulo: "Com alerta",
      valor: resumo.com_alerta,
      nota: "Na coleta ou verificação",
      icone: "alert",
    },
  ] as const;
  return (
    <dl className="stats" aria-label="Indicadores do lote">
      {metricas.map(({ rotulo, valor, nota, icone }) => (
        <div key={rotulo} className="card stat">
          <dt>
            {rotulo}
            <Ico nome={icone} />
          </dt>
          <dd>
            <strong className="num">{valor}</strong>
            {nota && <small>{nota}</small>}
          </dd>
        </div>
      ))}
    </dl>
  );
}

function Cabecalho({ fila, acoes }: { fila?: TFila; acoes?: ReactNode }) {
  const crit = fila ? lerCriterio(fila.resumo.criterio_fila) : null;
  const data = fila?.resumo.rodada
    ? formatarData(fila.resumo.rodada.iniciada_em)
    : "";
  return (
    <div className="page-head fila-head">
      <div>
        <h1>Fila de leads</h1>
        {crit ? (
          <p className="fila-sub">
            {crit.provisorio && (
              <span
                className="tag fila-prov"
                title="A priorização oficial ainda está em aberto"
              >
                Ordem provisória
              </span>
            )}
            <span>{crit.texto}.</span>
            {data && <span> Rodada de {data}.</span>}
          </p>
        ) : (
          <p className="muted">
            Uma linha por entrada da planilha, com status, notas, alertas e a
            evidência de cada um.
          </p>
        )}
        {fila?.resumo.lote && (
          <p className="fila-sub fila-lote-ativo">
            <Ico nome="file" />
            Lote ativo: <b>{fila.resumo.lote.arquivo_original}</b>
          </p>
        )}
      </div>
      {acoes}
    </div>
  );
}

interface PropsLote {
  loteId: string | null;
  aoCriar: (id: string) => void;
  aoTerminar: (t: Tarefa) => void;
  aoFechar: () => void;
  aoErro: () => void;
}

function AvisoIA({ ia }: { ia?: StatusIA }) {
  if (!ia || ia.configurado) return null;
  return (
    <div className="fila-aviso" role="note">
      <b>Provedor de IA indisponível.</b> {ia.motivo_indisponivel} A coleta
      continua, mas a verificação de evidência fica pendente.{" "}
      <Link to="/config">Configurar provedor</Link>
    </div>
  );
}

function EstadoVazio({
  status,
  loteId,
  aoCriar,
  aoTerminar,
  aoFechar,
  aoErro,
}: PropsLote & { status: StatusServidor | null }) {
  const { disparar, enviando, erro } = useDisparoLote(aoCriar, aoErro);
  return (
    <section className="empty-state fila-vazio">
      <h2>Ainda não há resultado para mostrar</h2>
      <p>
        Envie um CSV ou processe a planilha do kit para preencher a fila. O
        processamento pode levar alguns minutos.
      </p>
      {status && (
        <p className="muted fila-vazio-arq">
          Planilha: <span className="mono">{status.planilha_padrao}</span>
        </p>
      )}
      <AvisoIA ia={status?.ia} />
      {loteId ? (
        <ProgressoLote
          key={loteId}
          id={loteId}
          aoTerminar={aoTerminar}
          aoFechar={aoFechar}
        />
      ) : (
        <button
          type="button"
          className="btn"
          onClick={disparar}
          disabled={enviando}
        >
          {enviando ? "Enviando…" : "Processar planilha do kit"}
        </button>
      )}
      {erro && (
        <p className="fila-erro-inline" role="alert">
          {erro}
        </p>
      )}
    </section>
  );
}

function Reprocessar({
  loteId,
  aoCriar,
  aoTerminar,
  aoFechar,
  aoErro,
}: PropsLote) {
  const [confirmando, setConfirmando] = useState(false);
  const { disparar, enviando, erro } = useDisparoLote((id) => {
    setConfirmando(false);
    aoCriar(id);
  }, aoErro);
  if (loteId) {
    if (confirmando) setConfirmando(false);
    return (
      <div className="fila-reproc">
        <ProgressoLote
          key={loteId}
          id={loteId}
          aoTerminar={aoTerminar}
          aoFechar={aoFechar}
        />
      </div>
    );
  }
  return (
    <div className="fila-reproc">
      {confirmando ? (
        // biome-ignore lint/a11y/useSemanticElements: trocar por fieldset/section alteraria DOM e estilo; o role já expõe o grupo
        <div
          className="fila-confirma"
          role="group"
          aria-label="Confirmar reprocessamento"
        >
          <span>
            Reprocessar a planilha do kit? Cria um novo lote no histórico sem
            apagar os anteriores.
          </span>
          <div>
            <button
              type="button"
              className="btn sm"
              onClick={disparar}
              disabled={enviando}
            >
              {enviando ? "Enviando…" : "Reprocessar"}
            </button>
            <button
              type="button"
              className="btn sm ghost"
              onClick={() => setConfirmando(false)}
            >
              Cancelar
            </button>
          </div>
        </div>
      ) : (
        <button
          type="button"
          className="btn ghost"
          onClick={() => setConfirmando(true)}
        >
          <Ico nome="refresh" />
          Reprocessar planilha
        </button>
      )}
      {erro && (
        <p className="fila-erro-inline" role="alert">
          {erro}
        </p>
      )}
    </div>
  );
}

function FilaComDados({ fila }: { fila: TFila }) {
  const [params, setParams] = useSearchParams();
  const [busca, setBusca] = useState("");
  const filtro = (
    FILTROS.some((f) => f.id === params.get("filtro"))
      ? params.get("filtro")
      : "todas"
  ) as Filtro;
  const { resumo, lojas } = fila;

  const contagem = useMemo(() => {
    const c = {} as Record<Filtro, number>;
    for (const f of FILTROS)
      c[f.id] = lojas.filter((l) => passaFiltro(l, f.id)).length;
    return c;
  }, [lojas]);
  const visiveis = useMemo(
    () => lojas.filter((l) => passaFiltro(l, filtro) && passaBusca(l, busca)),
    [lojas, filtro, busca],
  );

  const selId = params.get("loja");
  const selecionada =
    visiveis.find((l) => l.id === selId) ?? visiveis[0] ?? null;

  function mudar(chave: string, valor: string | null) {
    setParams(
      (p) => {
        const n = new URLSearchParams(p);
        if (valor == null) n.delete(chave);
        else n.set(chave, valor);
        return n;
      },
      { replace: true },
    );
  }

  const linhas = useRef(new Map<string, HTMLTableRowElement>());
  function teclado(e: KeyboardEvent<HTMLTableRowElement>, i: number) {
    let alvo: Loja | undefined;
    if (e.key === "ArrowDown") alvo = visiveis[i + 1];
    else if (e.key === "ArrowUp") alvo = visiveis[i - 1];
    else if (e.key === "Home") alvo = visiveis[0];
    else if (e.key === "End") alvo = visiveis[visiveis.length - 1];
    else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      mudar("loja", visiveis[i].id);
      return;
    }
    if (!alvo) return;
    e.preventDefault();
    mudar("loja", alvo.id);
    linhas.current.get(alvo.id)?.focus();
  }

  return (
    <div className="queue-grid">
      <section className="card queue-card" aria-labelledby="fila-leads-titulo">
        <div className="queue-top">
          <div className="queue-heading">
            <h2 id="fila-leads-titulo">Leads da fila</h2>
            <span className="muted num queue-total" role="status">
              {visiveis.length} de {resumo.total} leads
            </span>
          </div>
          <div className="queue-tools">
            <label className="search-field">
              <Ico nome="search" />
              <span className="sr-only">Buscar por domínio, URL ou id</span>
              <input
                type="search"
                placeholder="Buscar domínio, URL ou id"
                value={busca}
                onChange={(e) => setBusca(e.target.value)}
              />
            </label>
            <a
              className="btn ghost"
              href={api.urlExportarCsv({
                filtro,
                q: busca,
                loteId: resumo.lote?.lote_id ?? undefined,
              })}
              download
            >
              <Ico nome="download" />
              Baixar CSV
            </a>
            <a className="btn ghost mobile-jump" href={`#${ID_PAINEL}`}>
              Ver selecionado
            </a>
          </div>
          <p className="muted fila-nota">
            O CSV da fila não leva contato. Para isso,{" "}
            <Link to="/listas">exporte uma lista</Link>.
          </p>
          {/* biome-ignore lint/a11y/useSemanticElements: trocar por fieldset/section alteraria DOM e estilo; o role já expõe o grupo */}
          <div className="filters" role="group" aria-label="Filtrar por status">
            {FILTROS.filter(
              (f) =>
                f.id === "todas" ||
                f.id === "com_alerta" ||
                contagem[f.id] > 0 ||
                f.id === filtro,
            ).map((f) => (
              <button
                key={f.id}
                type="button"
                className="pill"
                aria-pressed={filtro === f.id}
                onClick={() => mudar("filtro", f.id === "todas" ? null : f.id)}
              >
                {f.texto} <span className="num">{contagem[f.id]}</span>
              </button>
            ))}
          </div>
        </div>

        {visiveis.length === 0 ? (
          <div className="no-results">
            <h3>Nenhum lead encontrado</h3>
            <p className="muted">
              Nenhum lead com esse filtro{busca ? ` e a busca “${busca}”` : ""}.
              Tente outra busca ou outro status.
            </p>
          </div>
        ) : (
          <table
            className="queue-table"
            aria-label="Leads da fila"
            aria-describedby="fila-legenda"
          >
            <thead>
              <tr>
                <th scope="col" className="col-posicao">
                  #
                </th>
                <th scope="col" className="col-lead">
                  Lead
                </th>
                <th scope="col" className="col-status">
                  Status
                </th>
                <th scope="col" className="col-dimensoes">
                  <span title="Comercial, Customer Success, Suporte e Risco">
                    Dimensões
                  </span>
                </th>
                <th scope="col" className="col-potencial">
                  Potencial
                </th>
                <th scope="col" className="col-segmento">
                  Segmento / Porte
                </th>
                <th scope="col" className="col-alertas">
                  Alertas
                </th>
              </tr>
            </thead>
            <tbody>
              {visiveis.map((l, i) => {
                const sel = selecionada?.id === l.id;
                const g = gravidadeMax(l.alertas);
                const perfil =
                  l.segmento ??
                  (l.tipo_negocio ? ROTULO_TIPO_NEGOCIO[l.tipo_negocio] : null);
                const subperfil = [
                  l.porte
                    ? ROTULO_PORTE[l.porte]
                    : perfil
                      ? "porte pendente"
                      : null,
                  l.segmento && l.tipo_negocio
                    ? ROTULO_TIPO_NEGOCIO[l.tipo_negocio]
                    : null,
                ]
                  .filter(Boolean)
                  .join(" · ");
                return (
                  <tr
                    key={l.id}
                    ref={(el) => {
                      if (el) linhas.current.set(l.id, el);
                      else linhas.current.delete(l.id);
                    }}
                    className={sel ? "selected" : ""}
                    tabIndex={sel || (!selecionada && i === 0) ? 0 : -1}
                    aria-selected={sel}
                    onClick={() => mudar("loja", l.id)}
                    onKeyDown={(e) => teclado(e, i)}
                  >
                    <td className="num muted">
                      <span className="mobile-label">Posição</span>
                      {l.posicao ?? "—"}
                    </td>
                    <td className="c-lead">
                      <b>{l.dominio || l.url_bruta}</b>
                      <span className="row-sub mono" title={l.url_bruta}>
                        id {l.id} · {l.url_bruta}
                      </span>
                    </td>
                    <td>
                      <StatusTag status={l.status} />
                    </td>
                    <td>
                      <span className="mobile-label">Dimensões</span>
                      <Dims loja={l} />
                    </td>
                    <td className="num">
                      <span className="mobile-label">Potencial</span>
                      {l.potencial != null ? (
                        l.potencial
                      ) : (
                        <span className="pend">pendente</span>
                      )}
                    </td>
                    <td className="c-perfil">
                      {perfil ? (
                        <span title={l.segmento ?? undefined}>{perfil}</span>
                      ) : (
                        <span className="pend">pendente</span>
                      )}
                      {subperfil && (
                        <span className="row-sub">{subperfil}</span>
                      )}
                    </td>
                    <td className="num">
                      <span className="mobile-label">
                        {l.alertas.length === 1 ? "Alerta" : "Alertas"}
                      </span>
                      {g ? (
                        <span
                          className={`tag ${g === "bloqueio" ? "err" : g === "atencao" ? "warn" : "neutral"}`}
                          title={`${l.alertas.length} alerta(s)`}
                        >
                          {l.alertas.length}
                        </span>
                      ) : (
                        <span className="muted">0</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
        <div className="queue-foot" id="fila-legenda">
          <span>
            <i className="dim-chip est-liberada" aria-hidden="true">
              C
            </i>{" "}
            liberada
          </span>
          <span>
            <i className="dim-chip est-pendente" aria-hidden="true">
              C
            </i>{" "}
            pendente
          </span>
          <span>
            <i className="dim-chip est-nao_avaliada" aria-hidden="true">
              C
            </i>{" "}
            não avaliada
          </span>
          <span>C Comercial · CS Customer Success · S Suporte · R Risco</span>
          <span>
            <kbd>↑</kbd> <kbd>↓</kbd> para navegar
          </span>
        </div>
      </section>

      <Painel loja={selecionada} id={ID_PAINEL} />
    </div>
  );
}

const ID_PAINEL = "fila-lead-selecionado";

function Dims({ loja }: { loja: Loja }) {
  const desc = DIMENSOES.map(
    (d) =>
      `${ROTULO_DIMENSAO[d]}: ${ROTULO_ESTADO_DIM[loja.dimensoes[d].estado]}`,
  ).join("\n");
  return (
    // biome-ignore lint/a11y/useAriaPropsSupportedByRole: rótulo acessível existente, preservado sem mudar comportamento
    <span className="dims" title={desc} aria-label={desc.replace(/\n/g, "; ")}>
      {DIMENSOES.map((d) => (
        <i
          key={d}
          className={`dim-chip est-${loja.dimensoes[d].estado}`}
          aria-hidden="true"
        >
          {SIGLA_DIMENSAO[d]}
        </i>
      ))}
    </span>
  );
}
