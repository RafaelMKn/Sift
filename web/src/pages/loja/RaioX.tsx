import {
  type ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  type Alerta,
  type AvaliacaoDimensao,
  api,
  type Contatos as ContatosLoja,
  type Dimensao,
  type FitProduto,
  type Loja,
  ROTULO_DIMENSAO,
  ROTULO_PORTE,
  ROTULO_TIPO_NEGOCIO,
} from "../../api";
import { StatusTag } from "../../components/StatusTag";
import { doRegistro, ResultadosDosCriterios } from "../fit/Criterios";
import {
  AVISO_DE_CRITERIOS_ANTIGOS,
  contaDoRegistro,
  deCriteriosAntigos,
  evidenciasAParte,
} from "../fit/conta";
import { dataHora, urlCurta } from "./formato";
import "./RaioX.css";

const DIMENSOES: Dimensao[] = ["comercial", "cs", "suporte", "risco"];

/** Ícones do desenho (traço 1.65, herdam a cor do texto). */
function Ico({ children }: { children: ReactNode }) {
  return (
    <svg
      className="ds-icon"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.65"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {children}
    </svg>
  );
}
const IcoExterno = () => (
  <Ico>
    <path d="M13 5h6v6m0-6-8 8m7 1v4a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h4" />
  </Ico>
);
const IcoArquivo = () => (
  <Ico>
    <path d="M7 3h7l4 4v14H6V3zM14 3v5h4M9 12h6m-6 4h6" />
  </Ico>
);
const IcoRelogio = () => (
  <Ico>
    <circle cx="12" cy="12" r="8.5" />
    <path d="M12 7v5l3 2" />
  </Ico>
);
const IcoFechar = () => (
  <Ico>
    <path d="m6 6 12 12M18 6 6 18" />
  </Ico>
);

/** Evidência numerada de forma contínua na página inteira (1, 2, 3…). */
interface Citacao {
  n: number;
  dimensao: Dimensao;
  trecho: string;
  tipo: "observado" | "estimado";
}

function numerar(loja: Loja): Citacao[] {
  const out: Citacao[] = [];
  for (const d of DIMENSOES) {
    const av = loja.dimensoes[d];
    if (av?.estado !== "liberada") continue;
    for (const e of av.evidencias)
      out.push({
        n: out.length + 1,
        dimensao: d,
        trecho: e.trecho,
        tipo: e.tipo,
      });
  }
  return out;
}

function resumo(loja: Loja): string {
  switch (loja.status) {
    case "liberada":
      return "As quatro dimensões foram liberadas. Cada uma cita o trecho da página que a sustenta.";
    case "parcial":
      return `${loja.dimensoes_liberadas} de 4 dimensões liberadas com evidência citada. As demais ficaram para revisão humana.`;
    case "aguardando_verificacao":
      return "A página foi coletada, mas a verificação de evidência ainda não rodou. Nenhuma dimensão é liberada sem ela.";
    case "revisao_humana":
      return "Nenhuma dimensão foi liberada automaticamente. Um analista precisa revisar antes de usar este Raio-X.";
    case "falhou":
      return "Não foi possível gerar o Raio-X deste lead. O motivo está registrado abaixo.";
    case "duplicada":
      return "Esta URL repete um lead que já está na planilha. O Raio-X vale para a entrada original.";
  }
}

export function RaioX({ loja }: { loja: Loja }) {
  const citacoes = useMemo(() => numerar(loja), [loja]);
  const [painel, setPainel] = useState<{
    aberto: boolean;
    foco: number | null;
  }>({ aberto: false, foco: null });
  const abrir = (foco: number | null = null) =>
    setPainel({ aberto: true, foco });
  const fecharPainel = useCallback(
    () => setPainel({ aberto: false, foco: null }),
    [],
  );

  return (
    <div className="rx">
      <Hero
        loja={loja}
        aoAbrirConteudo={loja.tem_markdown ? () => abrir() : undefined}
      />

      <div className="rx-grid">
        <section className="card rx-sec rx-dims" aria-labelledby="rx-dims-t">
          <div className="rx-sec-head">
            <h2 id="rx-dims-t">Evidências por dimensão</h2>
            <span className="muted rx-small num">
              {citacoes.length} {citacoes.length === 1 ? "trecho" : "trechos"}
            </span>
          </div>
          <p className="muted rx-intro">
            Cada evidência cita um trecho literal, com fonte e data de coleta.
          </p>
          {DIMENSOES.map((d) => (
            <DimensaoBloco
              key={d}
              dim={d}
              av={loja.dimensoes[d]}
              loja={loja}
              citacoes={citacoes.filter((c) => c.dimensao === d)}
              aoVer={loja.tem_markdown ? abrir : undefined}
            />
          ))}
        </section>

        <div className="rx-side">
          <Contatos contatos={loja.contatos} />
          <Alertas alertas={loja.alertas} />
          <Pendencias loja={loja} />
          <Fit fit={loja.fit} />
        </div>
      </div>

      <RodapeTecnico loja={loja} />

      {painel.aberto && (
        <ConteudoColetado
          loja={loja}
          citacoes={citacoes}
          foco={painel.foco}
          aoFechar={fecharPainel}
        />
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ hero */

function Hero({
  loja,
  aoAbrirConteudo,
}: {
  loja: Loja;
  aoAbrirConteudo?: () => void;
}) {
  const titulo = loja.dominio || urlCurta(loja.url_bruta);
  const falhou = loja.status === "falhou" || loja.status === "duplicada";
  return (
    <section className="card rx-hero">
      <div className="rx-hero-top">
        <h1 className="page-title">{titulo}</h1>
        <StatusTag status={loja.status} />
      </div>
      <p className="rx-url">
        <span className="tag mono rx-idp">id {loja.id}</span>
        <span className="mono" title="URL original da planilha">
          {loja.url_bruta}
        </span>
      </p>

      <p className="rx-veredito">{resumo(loja)}</p>
      {loja.motivo_status && loja.status !== "parcial" && (
        <p className={`rx-motivo ${falhou ? "err" : ""}`}>
          <b>Motivo:</b> {loja.motivo_status}
        </p>
      )}

      <dl className="rx-kpis">
        <div className="rx-kpi">
          <dt>Potencial comercial</dt>
          {loja.potencial != null ? (
            <dd className="num">
              {loja.potencial}
              <small> /100</small>
            </dd>
          ) : (
            <dd className="rx-pend">Pendente</dd>
          )}
          <p className="rx-kpi-nota">
            {loja.potencial != null
              ? loja.potencial_justificativa || "Sem justificativa registrada"
              : "O agente de análise ainda não gravou nota."}
          </p>
        </div>
        <div className="rx-kpi">
          <dt>Segmento e Porte</dt>
          {loja.porte ? (
            <dd>{ROTULO_PORTE[loja.porte]}</dd>
          ) : (
            <dd className="rx-pend">Pendente</dd>
          )}
          {loja.segmento && (
            <p className="rx-kpi-nota">
              <b>Segmento:</b> {loja.segmento}
            </p>
          )}
          {loja.tipo_negocio && (
            <p className="rx-kpi-nota">
              <b>Tipo de negócio:</b> {ROTULO_TIPO_NEGOCIO[loja.tipo_negocio]}
            </p>
          )}
          <p className="rx-kpi-nota">
            {loja.porte
              ? loja.segmento_porte_justificativa ||
                "Sem justificativa registrada"
              : "O agente de análise ainda não indicou segmento e porte."}
          </p>
          {loja.segmento_porte_trecho && (
            <p className="rx-kpi-nota">
              <b>Evidência:</b>{" "}
              <q className="mono">{loja.segmento_porte_trecho}</q>
            </p>
          )}
        </div>
        <div className="rx-kpi">
          <dt>Dimensões liberadas</dt>
          <dd className="num">
            {loja.dimensoes_liberadas}
            <small> de 4</small>
          </dd>
          <p className="rx-kpi-nota">Só libera com evidência verificada.</p>
        </div>
        <div className="rx-kpi">
          <dt>Posição na fila</dt>
          {loja.posicao != null ? (
            <dd className="num">{loja.posicao}º</dd>
          ) : (
            <dd className="rx-pend">Fora da fila</dd>
          )}
          <p className="rx-kpi-nota">
            {loja.posicao != null
              ? "Critério provisório da fila."
              : loja.id.startsWith("C")
                ? "Consulta avulsa, não entra na fila."
                : "Só leads liberados entram na fila."}
          </p>
        </div>
      </dl>

      <div className="rx-hero-acoes">
        {loja.fonte && (
          <a
            className="btn ghost"
            href={loja.fonte}
            target="_blank"
            rel="noreferrer"
          >
            <IcoExterno /> Abrir página coletada
          </a>
        )}
        {aoAbrirConteudo && (
          <button type="button" className="btn ghost" onClick={aoAbrirConteudo}>
            <IcoArquivo /> Ver conteúdo coletado
          </button>
        )}
        {loja.coletado_em && (
          <span className="muted rx-coletado">
            <IcoRelogio /> Coletado em {dataHora(loja.coletado_em)}
          </span>
        )}
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ contatos */

function Contatos({ contatos }: { contatos: ContatosLoja | null }) {
  const tels = contatos?.telefones ?? [];
  const emails = contatos?.emails ?? [];
  return (
    <section className="card rx-sec" aria-labelledby="rx-ct-t">
      <div className="rx-sec-head">
        <h2 id="rx-ct-t">Contatos</h2>
        <span className="muted rx-small num">
          {tels.length + emails.length}
        </span>
      </div>
      <p className="muted rx-intro">Extraídos da página coletada.</p>
      {tels.length + emails.length === 0 ? (
        <p className="muted">
          Nenhum telefone ou e-mail para mostrar. Contato bloqueado não aparece
          aqui.
        </p>
      ) : (
        <ul className="rx-contatos">
          {tels.map((t) => (
            <li key={t.e164}>
              <span className="rx-ct-tipo">
                {t.celular ? "Celular" : t.whatsapp ? "Telefone" : "Gratuito"}
              </span>
              <span className="rx-ct-valor num">{t.numero}</span>
              {t.whatsapp && (
                <a
                  className="btn ghost sm rx-ct-acao"
                  href={t.whatsapp}
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label={`Abrir conversa no WhatsApp com ${t.numero}`}
                >
                  WhatsApp
                </a>
              )}
            </li>
          ))}
          {emails.map((e) => (
            <li key={e.email}>
              <span className="rx-ct-tipo">E-mail</span>
              <a
                className="rx-ct-valor"
                href={e.mailto}
                aria-label={`Enviar e-mail para ${e.email}`}
              >
                {e.email}
              </a>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/* ------------------------------------------------------------------ dimensões */

const ESTADO_DIM: Record<
  AvaliacaoDimensao["estado"],
  { texto: string; classe: string }
> = {
  liberada: { texto: "Liberada", classe: "ok" },
  pendente: { texto: "Pendente", classe: "warn" },
  nao_avaliada: { texto: "Não avaliada", classe: "neutral" },
};

function DimensaoBloco({
  dim,
  av,
  loja,
  citacoes,
  aoVer,
}: {
  dim: Dimensao;
  av: AvaliacaoDimensao;
  loja: Loja;
  citacoes: Citacao[];
  aoVer?: (n: number) => void;
}) {
  const e = ESTADO_DIM[av?.estado ?? "nao_avaliada"];
  return (
    <article className={`rx-dim ${av?.estado ?? "nao_avaliada"}`}>
      <header className="rx-dim-head">
        <h3>{ROTULO_DIMENSAO[dim]}</h3>
        <span className={`tag ${e.classe}`}>{e.texto}</span>
      </header>
      {av?.estado === "liberada" ? (
        citacoes.length ? (
          <ol className="rx-cits">
            {citacoes.map((c) => (
              <li key={c.n}>
                {/* biome-ignore lint/a11y/useAriaPropsSupportedByRole: rótulo acessível existente, preservado sem mudar comportamento */}
                <span className="rx-n" aria-label={`Evidência ${c.n}`}>
                  {c.n}
                </span>
                <div>
                  <blockquote className="mono">“{c.trecho}”</blockquote>
                  <div className="rx-cit-meta">
                    <span
                      className={`tag ${c.tipo === "observado" ? "p" : "info"}`}
                    >
                      {c.tipo === "observado"
                        ? "Observado na página"
                        : "Estimado a partir da página"}
                    </span>
                    {loja.fonte ? (
                      <a href={loja.fonte} target="_blank" rel="noreferrer">
                        {urlCurta(loja.fonte)}
                      </a>
                    ) : (
                      <span>fonte não registrada</span>
                    )}
                    <span>coletado em {dataHora(loja.coletado_em)}</span>
                    {aoVer && (
                      <button
                        type="button"
                        className="rx-link"
                        onClick={() => aoVer(c.n)}
                      >
                        ver no conteúdo
                      </button>
                    )}
                  </div>
                </div>
              </li>
            ))}
          </ol>
        ) : (
          <p className="muted">Liberada sem trecho registrado.</p>
        )
      ) : av?.estado === "pendente" ? (
        <p className="rx-dim-motivo">
          {av.motivo || "A evidência não sustentou esta dimensão."}
        </p>
      ) : (
        <p className="rx-dim-motivo muted">
          {loja.status === "falhou" || loja.status === "duplicada"
            ? "Sem página coletada, não há o que avaliar."
            : "Ainda não passou pela verificação de evidência."}
        </p>
      )}
    </article>
  );
}

/* ------------------------------------------------------------------ alertas e pendências */

const GRAVIDADE: Record<
  Alerta["gravidade"],
  { texto: string; classe: string }
> = {
  info: { texto: "Info", classe: "info" },
  atencao: { texto: "Atenção", classe: "warn" },
  bloqueio: { texto: "Bloqueio", classe: "err" },
};
const ORDEM_GRAV = { bloqueio: 0, atencao: 1, info: 2 };

function Alertas({ alertas }: { alertas: Alerta[] }) {
  const lista = [...alertas].sort(
    (a, b) => ORDEM_GRAV[a.gravidade] - ORDEM_GRAV[b.gravidade],
  );
  return (
    <section className="card rx-sec" aria-labelledby="rx-al-t">
      <div className="rx-sec-head">
        <h2 id="rx-al-t">Alertas</h2>
        <span className="muted rx-small num">{alertas.length}</span>
      </div>
      {lista.length === 0 ? (
        <p className="muted">
          Nenhum alerta registrado na coleta ou na verificação.
        </p>
      ) : (
        <ul className="rx-alertas">
          {lista.map((a, i) => {
            const g = GRAVIDADE[a.gravidade];
            return (
              // biome-ignore lint/suspicious/noArrayIndexKey: lista sem identificador estável, substituída por inteiro e sem reordenação
              <li key={i} className={a.gravidade}>
                <div className="rx-al-top">
                  <span className={`tag ${g.classe}`}>{g.texto}</span>
                  <span className="rx-origem muted mono">{a.origem}</span>
                </div>
                <p>{a.texto}</p>
                {a.trecho && (
                  <blockquote className="mono">“{a.trecho}”</blockquote>
                )}
                {a.fonte && (
                  <a
                    className="rx-al-fonte"
                    href={a.fonte}
                    target="_blank"
                    rel="noreferrer"
                  >
                    {urlCurta(a.fonte)}
                  </a>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

function Pendencias({ loja }: { loja: Loja }) {
  if (!loja.pendencias.length) return null;
  return (
    <section className="card rx-sec" aria-labelledby="rx-pd-t">
      <div className="rx-sec-head">
        <h2 id="rx-pd-t">Para revisão humana</h2>
        <span className="muted rx-small num">{loja.pendencias.length}</span>
      </div>
      <ul className="rx-pends">
        {loja.pendencias.map((p, i) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: lista sem identificador estável, substituída por inteiro e sem reordenação
          <li key={i}>
            <div className="rx-al-top">
              <b>
                {p.dimensao === "linha"
                  ? "Lead inteiro"
                  : ROTULO_DIMENSAO[p.dimensao]}
              </b>
              <span className="tag warn">não foi possível validar</span>
            </div>
            <p>{p.motivo}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}

/* ------------------------------------------------------------------ fit */

const ESTADO_FIT: Record<
  FitProduto["estado"],
  { texto: string; classe: string }
> = {
  pontuado: { texto: "Pontuado", classe: "p" },
  proibido: { texto: "Não indicado", classe: "err" },
  revisao: { texto: "Revisão", classe: "warn" },
  sem_dados: { texto: "Sem dados", classe: "neutral" },
};

function Fit({ fit }: { fit: FitProduto[] | null }) {
  const lista = fit
    ? [...fit].sort((a, b) => (b.nota ?? -1) - (a.nota ?? -1))
    : null;
  return (
    <section className="card rx-sec" aria-labelledby="rx-fit-t">
      <div className="rx-sec-head">
        <h2 id="rx-fit-t">Fit por produto</h2>
        <span className="muted rx-small">nota de 0 a 10</span>
      </div>
      {!lista ? (
        <div className="rx-vazio">
          <b>Compatibilidade pendente</b>
          <p className="muted">
            O agente de compatibilidade ainda não gravou notas de fit para este
            lead.
          </p>
        </div>
      ) : (
        <ul className="rx-fit">
          {lista.map((f) => {
            const e = ESTADO_FIT[f.estado] ?? ESTADO_FIT.sem_dados;
            const criterios = f.criterios ?? [];
            const conta = contaDoRegistro(f);
            return (
              <li key={f.produto}>
                <span className="rx-n rx-nota">{f.nota ?? "–"}</span>
                <div>
                  <div className="rx-al-top">
                    <b>{f.produto}</b>
                    <span className={`tag ${e.classe}`}>{e.texto}</span>
                  </div>
                  {conta && <p>{conta}</p>}
                  {deCriteriosAntigos(f.estado, criterios.length) && (
                    <p className="muted">{AVISO_DE_CRITERIOS_ANTIGOS}</p>
                  )}
                  <ResultadosDosCriterios
                    rotulo={`Resultado por critério de ${f.produto}`}
                    resultados={doRegistro(criterios)}
                  />
                  {f.por_que && <p>{f.por_que}</p>}
                  {f.estado === "proibido" && f.por_que_nao && (
                    <p>{f.por_que_nao}</p>
                  )}
                  {f.o_que_falta && (
                    <p className="muted">
                      <b>O que falta:</b> {f.o_que_falta}
                    </p>
                  )}
                  {evidenciasAParte(f).map((ev, i) => (
                    // biome-ignore lint/suspicious/noArrayIndexKey: lista sem identificador estável, substituída por inteiro e sem reordenação
                    <blockquote key={i} className="mono">
                      “{ev.trecho}”{" "}
                      <a href={ev.fonte} target="_blank" rel="noreferrer">
                        fonte
                      </a>
                    </blockquote>
                  ))}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

/* ------------------------------------------------------------------ rodapé */

function RodapeTecnico({ loja }: { loja: Loja }) {
  const itens: [string, string | null | undefined][] = [
    ["Rodada", loja.rodada?.rodada_id],
    ["Versão do código", loja.rodada?.versao_codigo],
    ["Modelo de verificação", loja.rodada?.modelo_verificacao],
    ["Status da coleta", loja.status_coleta],
    ["Decisão de guardrail", loja.decisao_guardrail],
    ["URL final", loja.url_final],
  ];
  return (
    // biome-ignore lint/a11y/useAriaPropsSupportedByRole: rótulo acessível existente, preservado sem mudar comportamento
    <footer className="card rx-sec rx-tec" aria-labelledby="rx-tec-t">
      <div className="rx-sec-head">
        <h2 id="rx-tec-t">Dados técnicos</h2>
      </div>
      <dl>
        {itens.map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd className="mono">{v || "Não registrado"}</dd>
          </div>
        ))}
      </dl>
    </footer>
  );
}

/* ------------------------------------------------------------------ conteúdo coletado */

type Pedaco = { texto: string; n?: number };

/** Corta o texto nos trechos de evidência encontrados por busca literal, tolerando diferenças de espaço (primeira ocorrência de cada). */
function marcar(
  texto: string,
  citacoes: Citacao[],
): { pedacos: Pedaco[]; achadas: Set<number> } {
  const hits: { ini: number; fim: number; n: number }[] = [];
  for (const c of citacoes) {
    const t = c.trecho.trim();
    if (!t) continue;
    let ini = texto.indexOf(t);
    let fim = ini + t.length;
    if (ini < 0) {
      // mesmo trecho com espaços/quebras de linha diferentes (a verificação compara texto normalizado)
      const partes = t
        .split(/\s+/)
        .map((x) => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
      const m = new RegExp(partes.join("\\s+")).exec(texto);
      if (m) {
        ini = m.index;
        fim = m.index + m[0].length;
      }
    }
    if (ini >= 0) hits.push({ ini, fim, n: c.n });
  }
  hits.sort((a, b) => a.ini - b.ini);
  const pedacos: Pedaco[] = [];
  const achadas = new Set<number>();
  let pos = 0;
  for (const h of hits) {
    if (h.ini < pos) continue; // sobreposto a um trecho anterior
    if (h.ini > pos) pedacos.push({ texto: texto.slice(pos, h.ini) });
    pedacos.push({ texto: texto.slice(h.ini, h.fim), n: h.n });
    achadas.add(h.n);
    pos = h.fim;
  }
  pedacos.push({ texto: texto.slice(pos) });
  return { pedacos, achadas };
}

function ConteudoColetado({
  loja,
  citacoes,
  foco,
  aoFechar,
}: {
  loja: Loja;
  citacoes: Citacao[];
  foco: number | null;
  aoFechar: () => void;
}) {
  const [texto, setTexto] = useState<string | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [atual, setAtual] = useState<number | null>(foco);
  const corpo = useRef<HTMLDivElement>(null);
  const caixa = useRef<HTMLDivElement>(null);
  const fechar = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    let vivo = true;
    api
      .markdown(loja.id)
      .then((t) => {
        if (vivo) setTexto(t);
      })
      .catch((e: Error) => {
        if (vivo) setErro(e.message);
      });
    return () => {
      vivo = false;
    };
  }, [loja.id]);

  useEffect(() => {
    fechar.current?.focus();
    const tecla = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        aoFechar();
        return;
      }
      if (e.key !== "Tab" || !caixa.current) return;
      // mantém o foco dentro do modal
      const foc = caixa.current.querySelectorAll<HTMLElement>(
        'a[href], button:not([disabled]), [tabindex="0"]',
      );
      if (!foc.length) return;
      const primeiro = foc[0],
        ultimo = foc[foc.length - 1];
      if (e.shiftKey && document.activeElement === primeiro) {
        e.preventDefault();
        ultimo.focus();
      } else if (!e.shiftKey && document.activeElement === ultimo) {
        e.preventDefault();
        primeiro.focus();
      }
    };
    window.addEventListener("keydown", tecla);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", tecla);
      document.body.style.overflow = overflow;
    };
  }, [aoFechar]);

  const marcado = useMemo(
    () => (texto == null ? null : marcar(texto, citacoes)),
    [texto, citacoes],
  );

  useEffect(() => {
    if (!marcado || foco == null) return;
    corpo.current
      ?.querySelector(`[data-n="${foco}"]`)
      ?.scrollIntoView({ block: "center" });
  }, [marcado, foco]);

  const irPara = (n: number) => {
    setAtual(n);
    corpo.current
      ?.querySelector(`[data-n="${n}"]`)
      ?.scrollIntoView({ block: "center", behavior: "smooth" });
  };

  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: clique no fundo fecha o diálogo; o teclado fecha por Esc
    // biome-ignore lint/a11y/noStaticElementInteractions: clique no fundo fecha o modal; o teclado fecha por Esc
    <div className="rx-modal-fundo" onClick={aoFechar}>
      {/* biome-ignore lint/a11y/useKeyWithClickEvents: clique no fundo fecha o diálogo; o teclado fecha por Esc */}
      <div
        ref={caixa}
        className="rx-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="rx-dr-t"
        onClick={(e) => e.stopPropagation()}
      >
        <button
          type="button"
          ref={fechar}
          className="rx-modal-close"
          onClick={aoFechar}
          aria-label="Fechar conteúdo coletado"
        >
          <IcoFechar />
        </button>
        <h2 id="rx-dr-t">Conteúdo coletado</h2>
        <p className="rx-modal-meta muted">
          {loja.fonte ? (
            <a href={loja.fonte} target="_blank" rel="noreferrer">
              {urlCurta(loja.fonte)}
            </a>
          ) : (
            "Fonte não registrada"
          )}
          {" · "}
          {dataHora(loja.coletado_em)}
        </p>
        {marcado && citacoes.length > 0 && (
          <div className="rx-refs">
            <span className="muted">Trechos citados:</span>
            {citacoes.map((c) =>
              marcado.achadas.has(c.n) ? (
                <button
                  type="button"
                  key={c.n}
                  className="rx-n rx-ref"
                  aria-pressed={atual === c.n}
                  onClick={() => irPara(c.n)}
                  title={ROTULO_DIMENSAO[c.dimensao]}
                >
                  {c.n}
                </button>
              ) : (
                <span
                  key={c.n}
                  className="rx-n rx-ref off"
                  title="Trecho não localizado literalmente neste texto"
                >
                  {c.n}
                </span>
              ),
            )}
          </div>
        )}
        <div className="rx-modal-corpo" ref={corpo}>
          {erro ? (
            <p className="rx-motivo err">{erro}</p>
          ) : !marcado ? (
            <p className="muted">Carregando conteúdo…</p>
          ) : (
            <pre className="mono">
              {marcado.pedacos.map((p, i) =>
                p.n != null ? (
                  <mark
                    // biome-ignore lint/suspicious/noArrayIndexKey: lista sem identificador estável, substituída por inteiro e sem reordenação
                    key={i}
                    data-n={p.n}
                    className={atual === p.n ? "on" : ""}
                  >
                    <sup>{p.n}</sup>
                    {p.texto}
                  </mark>
                ) : (
                  // biome-ignore lint/suspicious/noArrayIndexKey: lista sem identificador estável, substituída por inteiro e sem reordenação
                  <span key={i}>{p.texto}</span>
                ),
              )}
            </pre>
          )}
        </div>
      </div>
    </div>
  );
}
