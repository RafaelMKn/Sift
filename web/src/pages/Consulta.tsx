import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, type Loja, type Tarefa } from "../api";
import { useCarregar, useTarefa } from "../hooks";
import { duracao, hora, urlCurta } from "./loja/formato";
import { RaioX } from "./loja/RaioX";
import "./Consulta.css";

const ETAPAS = [
  {
    titulo: "Guardrails de URL",
    detalhe:
      "G1 a G6: tipo de entrada, esquema, host, reputação, limpeza e duplicata. URL suspeita é barrada antes de qualquer acesso.",
  },
  {
    titulo: "Coleta das páginas",
    detalhe:
      "Um navegador real abre o site do lead e guarda o conteúdo como evidência. Costuma levar de 10 a 60 s.",
  },
  {
    titulo: "Verificação de evidência",
    detalhe:
      "Cada afirmação é conferida contra um trecho literal das páginas lidas do site.",
  },
  {
    titulo: "Liberação por dimensão",
    detalhe:
      "Comercial, Customer Success, Suporte e Risco só são liberados com evidência.",
  },
];

type EstadoEtapa = "feito" | "atual" | "espera" | "pulada" | "erro";
const ROTULO_ETAPA: Record<EstadoEtapa, string> = {
  feito: "Concluída",
  atual: "Em andamento",
  espera: "Aguardando",
  pulada: "Pulada",
  erro: "Falhou",
};

function indiceEtapa(etapa: string): number {
  if (etapa.startsWith("Guardrails")) return 0;
  if (etapa.startsWith("Coletando")) return 1;
  if (etapa.startsWith("Verificando")) return 2;
  if (etapa.startsWith("Conclu")) return 4;
  return -1;
}

const ESTADO_TAREFA: Record<
  Tarefa["estado"],
  { texto: string; classe: string }
> = {
  na_fila: { texto: "Na fila", classe: "neutral" },
  rodando: { texto: "Rodando", classe: "info" },
  concluida: { texto: "Concluída", classe: "ok" },
  falhou: { texto: "Falhou", classe: "err" },
};

/** Traduz o erro técnico da tarefa para uma frase que o avaliador entende. */
function erroClaro(erro: string): string {
  if (/timeout|timed out/i.test(erro))
    return "O site demorou demais para responder e a coleta foi interrompida.";
  if (/crawl4ai|playwright|browser|chromium/i.test(erro))
    return "O navegador de coleta não conseguiu abrir as páginas do site no servidor.";
  if (/dns|name.?resolution|getaddrinfo|ERR_NAME/i.test(erro))
    return "O endereço não existe ou o domínio não responde (falha de DNS).";
  if (/ssl|certificate|tls/i.test(erro))
    return "O certificado de segurança do site é inválido, então as páginas não foram lidas.";
  if (/connection|refused|reset|unreachable/i.test(erro))
    return "Não foi possível conectar ao site.";
  return "O pipeline parou com um erro inesperado antes de gerar o Raio-X.";
}

function segundos(
  t: Tarefa | null,
  inicio: number | null,
  agora: number,
): number | null {
  if (t?.terminada_em && t.criada_em)
    return (Date.parse(t.terminada_em) - Date.parse(t.criada_em)) / 1000;
  return inicio != null ? (agora - inicio) / 1000 : null;
}

export default function Consulta() {
  const [params] = useSearchParams();
  const url = params.get("url")?.trim() || null;
  const historico = useCarregar(api.tarefas);
  const { dados: status } = useCarregar(api.status);

  return (
    <div className="page consulta">
      <nav className="cq-crumb" aria-label="Localização">
        <Link to="/">Sift</Link>
        <span className="cq-crumb-sep" aria-hidden="true">
          ›
        </span>
        <span aria-current="page">Consulta por URL</span>
      </nav>
      <header className="page-head">
        <h1 className="page-title">Consulta por URL</h1>
      </header>
      {status?.ia.configurado === false && (
        <div className="cq-aviso" role="note">
          <b>Verificação de evidência indisponível.</b>{" "}
          {status.ia.motivo_indisponivel} A coleta e os guardrails continuam,
          mas o Raio-X fica como “Aguardando verificação”.{" "}
          <Link to="/config">Configurar provedor</Link>
        </div>
      )}
      {url ? (
        <Acompanhamento
          key={url}
          url={url}
          iaIndisponivel={status?.ia.configurado === false}
          recarregarHistorico={historico.recarregar}
        />
      ) : (
        <section className="empty-state" aria-labelledby="cq-vazio-t">
          <h2 id="cq-vazio-t">Nenhuma consulta em andamento</h2>
          <p>
            Informe uma URL na Entrada para acompanhar a análise e ver o Raio-X
            aqui.
          </p>
          <Link className="btn" to="/">
            Ir para a Entrada
          </Link>
        </section>
      )}
      <HistoricoConsultas dados={historico.dados} erro={historico.erro} />
    </div>
  );
}

function Acompanhamento({
  url,
  iaIndisponivel,
  recarregarHistorico,
}: {
  url: string;
  iaIndisponivel: boolean;
  recarregarHistorico: () => void;
}) {
  const [tarefaId, setTarefaId] = useState<string | null>(null);
  const [erroEnvio, setErroEnvio] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [inicio, setInicio] = useState<number | null>(null);
  const [agora, setAgora] = useState(Date.now());
  const [loja, setLoja] = useState<Loja | null>(null);
  const [erroLoja, setErroLoja] = useState<string | null>(null);
  const maiorEtapa = useRef(-1);
  const disparado = useRef(false);
  const tarefa = useTarefa(tarefaId, recarregarHistorico);
  const tarefaAtual = tarefa && tarefa.id === tarefaId ? tarefa : null;
  const rodando =
    enviando ||
    (!!tarefaId &&
      (!tarefaAtual ||
        tarefaAtual.estado === "na_fila" ||
        tarefaAtual.estado === "rodando"));

  if (tarefaAtual)
    maiorEtapa.current = Math.max(
      maiorEtapa.current,
      indiceEtapa(tarefaAtual.etapa),
    );

  async function gerar() {
    setEnviando(true);
    setErroEnvio(null);
    setLoja(null);
    setErroLoja(null);
    setTarefaId(null);
    maiorEtapa.current = -1;
    setInicio(Date.now());
    setAgora(Date.now());
    try {
      const t = await api.consultar(url);
      setTarefaId(t.id);
      recarregarHistorico();
    } catch (e) {
      setErroEnvio((e as Error).message);
    } finally {
      setEnviando(false);
    }
  }

  // Uma submissão automática por montagem da URL, inclusive no StrictMode.
  // biome-ignore lint/correctness/useExhaustiveDependencies: executa uma vez por montagem; incluir a função repetiria a submissão
  useEffect(() => {
    if (disparado.current) return;
    disparado.current = true;
    void gerar();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Relógio enquanto a tarefa roda.
  useEffect(() => {
    if (!rodando) return;
    const t = setInterval(() => setAgora(Date.now()), 1000);
    return () => clearInterval(t);
  }, [rodando]);

  // Tarefa concluída: carrega o raio-x gravado.
  const resultadoId =
    tarefaAtual?.estado === "concluida"
      ? (tarefaAtual.resultado_id ?? null)
      : null;
  useEffect(() => {
    if (!resultadoId) return;
    let vivo = true;
    api
      .loja(resultadoId)
      .then((l) => {
        if (vivo) setLoja(l);
      })
      .catch((e: Error) => {
        if (vivo) setErroLoja(e.message);
      });
    return () => {
      vivo = false;
    };
  }, [resultadoId]);

  const decorrido = segundos(tarefaAtual, inicio, agora);

  function estadoEtapa(i: number): EstadoEtapa {
    const t = tarefaAtual;
    if (!t || t.estado === "na_fila") return "espera";
    if (t.estado === "falhou") {
      const onde = Math.max(maiorEtapa.current, 0);
      return i < onde ? "feito" : i === onde ? "erro" : "espera";
    }
    if (t.estado === "concluida") {
      if (!loja) return i === 3 ? "atual" : "feito";
      const barrada =
        loja.decisao_guardrail === "BLOQUEADA" ||
        loja.decisao_guardrail === "REVISAR";
      const semPagina =
        barrada || loja.status === "falhou" || loja.status === "duplicada";
      if (i === 0) return barrada ? "erro" : "feito";
      if (i === 1)
        return barrada || loja.status === "duplicada"
          ? "pulada"
          : semPagina
            ? "erro"
            : "feito";
      return semPagina || loja.status === "aguardando_verificacao"
        ? "pulada"
        : "feito";
    }
    const atual = indiceEtapa(t.etapa);
    if (atual < 0) return "espera";
    return i < atual ? "feito" : i === atual ? "atual" : "espera";
  }

  function notaEtapa(i: number, e: EstadoEtapa): string | null {
    if (e === "atual" && i === 1) {
      if (decorrido != null && decorrido > 60)
        return "Está levando mais que o normal. Quando a página interna falha, a coleta tenta de novo pela raiz do domínio.";
      return tarefaAtual?.etapa ?? null;
    }
    if (e === "erro" && loja?.motivo_status) return loja.motivo_status;
    if (i === 2 && e === "pulada" && loja?.status === "aguardando_verificacao")
      return loja.motivo_status;
    if (i === 2 && iaIndisponivel && e === "espera")
      return "O provedor de IA está indisponível. O Raio-X fica aguardando verificação.";
    return null;
  }

  const falhou = tarefaAtual?.estado === "falhou";
  const mostrarProgresso = !erroEnvio;

  return (
    <>
      {erroEnvio && (
        <div className="empty-state cq-falha" role="alert">
          <h2>A consulta não começou</h2>
          <p>
            {/fetch|network/i.test(erroEnvio)
              ? "O servidor do Sift não respondeu. Confira se ele está rodando."
              : erroEnvio}
          </p>
          <button type="button" className="btn" onClick={gerar}>
            Tentar de novo
          </button>
        </div>
      )}

      {mostrarProgresso && (
        <section className="card cq-prog" aria-live="polite">
          <div className="cq-prog-head">
            <div className="cq-prog-url">
              <h2 className="mono">{urlCurta(url)}</h2>
              <span className="muted">
                {tarefaAtual?.estado === "na_fila"
                  ? "Na fila: aguardando outra coleta terminar (uma por vez)."
                  : rodando
                    ? "Gerando o Raio-X…"
                    : falhou
                      ? "A consulta parou antes de terminar."
                      : loja
                        ? "Raio-X gerado."
                        : "Carregando o resultado…"}
              </span>
            </div>
            {decorrido != null && (
              // biome-ignore lint/a11y/useAriaPropsSupportedByRole: rótulo acessível existente, preservado sem mudar comportamento
              <span className="cq-tempo num" aria-label="Tempo decorrido">
                {duracao(decorrido)}
              </span>
            )}
          </div>

          <ol className="cq-etapas">
            {ETAPAS.map((et, i) => {
              const e = estadoEtapa(i);
              const nota = notaEtapa(i, e);
              return (
                <li
                  key={et.titulo}
                  className={e}
                  aria-current={e === "atual" ? "step" : undefined}
                >
                  <span className="cq-marca" aria-hidden="true">
                    {e === "feito" ? "✓" : e === "erro" ? "!" : i + 1}
                  </span>
                  <div>
                    <div className="cq-et-top">
                      <b>{et.titulo}</b>
                      <span className="cq-et-estado">{ROTULO_ETAPA[e]}</span>
                    </div>
                    <p>{et.detalhe}</p>
                    {nota && <p className="cq-et-nota">{nota}</p>}
                  </div>
                </li>
              );
            })}
          </ol>

          {falhou && tarefaAtual && (
            <div className="empty-state cq-falha" role="alert">
              <h3>{erroClaro(tarefaAtual.erro || "")}</h3>
              {tarefaAtual.erro && <p className="mono">{tarefaAtual.erro}</p>}
              <button type="button" className="btn" onClick={gerar}>
                Tentar de novo
              </button>
            </div>
          )}
          {erroLoja && (
            <div className="empty-state cq-falha" role="alert">
              <h3>A consulta terminou, mas o Raio-X não pôde ser lido.</h3>
              <p className="mono">{erroLoja}</p>
            </div>
          )}
          {loja && (
            <div className="cq-pronto">
              <span>
                Resultado gravado como <span className="mono">{loja.id}</span>
              </span>
              <Link to={`/lojas/${encodeURIComponent(loja.id)}`}>
                Abrir em página própria
              </Link>
            </div>
          )}
        </section>
      )}

      {loja && <RaioX loja={loja} />}
    </>
  );
}

function HistoricoConsultas({
  dados,
  erro,
}: {
  dados: Tarefa[] | null;
  erro: string | null;
}) {
  const consultas = (dados ?? []).filter((t) => t.tipo === "consulta");
  return (
    <section className="card cq-hist" aria-labelledby="cq-hist-t">
      <div className="cq-hist-head">
        <h2 id="cq-hist-t">Consultas desta sessão</h2>
        <span className="muted">
          Somem quando o servidor reinicia; os resultados continuam gravados.
        </span>
      </div>
      {erro ? (
        <div className="empty-state cq-hist-estado">
          <p>Não foi possível carregar o histórico: {erro}</p>
        </div>
      ) : dados === null ? (
        <div className="empty-state cq-hist-estado" aria-busy="true">
          <p>Carregando consultas…</p>
        </div>
      ) : consultas.length === 0 ? (
        <div className="empty-state cq-hist-estado">
          <p>Nenhuma consulta feita ainda.</p>
        </div>
      ) : (
        <ul>
          {consultas.map((t) => {
            const e = ESTADO_TAREFA[t.estado];
            return (
              <li key={t.id}>
                <div className="cq-hist-url">
                  <b className="mono">{t.url ? urlCurta(t.url) : t.id}</b>
                  <span className="muted">
                    {hora(t.criada_em)}
                    {t.estado === "falhou" && t.erro
                      ? ` · ${erroClaro(t.erro)}`
                      : ""}
                  </span>
                </div>
                <span className={`tag ${e.classe}`}>{e.texto}</span>
                {t.resultado_id ? (
                  <Link
                    className="btn ghost sm"
                    to={`/lojas/${encodeURIComponent(t.resultado_id)}`}
                  >
                    Abrir Raio-X
                  </Link>
                ) : (
                  <span className="cq-hist-vazio" />
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
