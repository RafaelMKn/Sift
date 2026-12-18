import { type FormEvent, useState } from "react";
import {
  type AtualizacaoConfigIA,
  api,
  type ConfigIA as DadosConfigIA,
  ErroApi,
  EVENTO_CONFIG_IA_ATUALIZADA,
  type ProvedorIA,
} from "../api";
import { useCarregar } from "../hooks";
import "./ConfigIA.css";

const PROVEDORES: ProvedorIA[] = [
  "anthropic",
  "openai",
  "openrouter",
  "claude_cli",
];
const ETAPAS = [
  { id: "verificacao", rotulo: "Modelo de verificação" },
  { id: "analise", rotulo: "Modelo de análise" },
] as const;
type Modelos = NonNullable<AtualizacaoConfigIA["modelos"]>;

export default function ConfigIA() {
  const { dados, erro, recarregar } = useCarregar(api.configIa);

  return (
    <div className="page config-ia">
      <div className="page-head">
        <div>
          <h1 className="page-title">Provedor de IA</h1>
          <p className="muted">
            Escolha o provedor e os modelos usados na verificação de evidência e
            na análise.
          </p>
        </div>
      </div>
      {erro ? (
        <div className="config-ia-aviso err" role="alert">
          <b>Não foi possível carregar a configuração de IA.</b>
          <p>{erro}</p>
          <button className="btn ghost sm" type="button" onClick={recarregar}>
            Tentar de novo
          </button>
        </div>
      ) : dados ? (
        <FormularioConfigIA inicial={dados} />
      ) : (
        <p className="tag" role="status">
          Carregando a configuração de IA…
        </p>
      )}
    </div>
  );
}

function FormularioConfigIA({ inicial }: { inicial: DadosConfigIA }) {
  const [config, setConfig] = useState(inicial);
  const [selecionado, setSelecionado] = useState(inicial.provedor_ativo);
  const [rascunhos, setRascunhos] = useState<Modelos>({});
  const [salvando, setSalvando] = useState(false);
  const [feedback, setFeedback] = useState<{
    tipo: "ok" | "err";
    texto: string;
  } | null>(null);
  const info = config.provedores[selecionado];
  const cliBloqueado = !config.cli_local_permitido;
  const selecaoBloqueada = selecionado === "claude_cli" && cliBloqueado;

  function editarModelos(mudancas: Modelos[ProvedorIA]) {
    setFeedback(null);
    setRascunhos((atuais) => ({
      ...atuais,
      [selecionado]: { ...atuais[selecionado], ...mudancas },
    }));
  }

  async function salvar(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (salvando || selecaoBloqueada) return;

    const modelos: Modelos = {};
    for (const provedor of PROVEDORES) {
      const original = config.provedores[provedor];
      for (const { id } of ETAPAS) {
        const valor = rascunhos[provedor]?.[id];
        if (valor !== undefined && valor !== original[`modelo_${id}`]) {
          modelos[provedor] ??= {};
          modelos[provedor][id] = valor;
        }
      }
    }

    setSalvando(true);
    setFeedback(null);
    try {
      const atualizada = await api.salvarConfigIa({
        provedor_ativo: selecionado,
        modelos,
      });
      setConfig(atualizada);
      setSelecionado(atualizada.provedor_ativo);
      setRascunhos({});
      setFeedback({ tipo: "ok", texto: "Configuração de IA salva." });
      window.dispatchEvent(new CustomEvent(EVENTO_CONFIG_IA_ATUALIZADA));
    } catch (e) {
      const mensagem = e instanceof Error ? e.message : "Tente novamente.";
      const detalhe = e instanceof ErroApi ? ` (HTTP ${e.status})` : "";
      setFeedback({
        tipo: "err",
        texto: `Não foi possível salvar a configuração${detalhe}. ${mensagem}`,
      });
    } finally {
      setSalvando(false);
    }
  }

  return (
    <form className="config-ia-form" onSubmit={salvar}>
      <fieldset
        className="config-ia-opcoes"
        disabled={salvando}
        aria-describedby="config-ia-chaves"
      >
        <legend id="config-ia-legenda">Escolha um provedor</legend>
        <p className="muted" id="config-ia-chaves">
          As chaves de API são lidas apenas do <code>.env</code> ou das
          variáveis de ambiente do servidor.
        </p>
        <div
          className="config-ia-grade"
          role="radiogroup"
          aria-labelledby="config-ia-legenda"
        >
          {PROVEDORES.map((provedor) => {
            const opcao = config.provedores[provedor];
            const id = `config-ia-${provedor}`;
            const bloqueado = provedor === "claude_cli" && cliBloqueado;
            const status = bloqueado
              ? "Bloqueado"
              : opcao.disponivel
                ? "Pronto"
                : "Indisponível";
            const tom = bloqueado ? "err" : opcao.disponivel ? "ok" : "warn";
            return (
              <label
                key={provedor}
                htmlFor={id}
                className="card config-ia-opcao"
              >
                <span className="config-ia-opcao-topo">
                  <input
                    id={id}
                    type="radio"
                    name="provedor_ativo"
                    value={provedor}
                    checked={selecionado === provedor}
                    aria-labelledby={`${id}-nome`}
                    aria-describedby={`${id}-estado ${id}-detalhe`}
                    onChange={() => {
                      setSelecionado(provedor);
                      setFeedback(null);
                    }}
                  />
                  <b id={`${id}-nome`}>{opcao.nome}</b>
                </span>
                <span id={`${id}-estado`} className="config-ia-badges">
                  <span className={`tag dot ${tom}`}>{status}</span>
                  {config.provedor_ativo === provedor && (
                    <span className="tag neutral">Ativo</span>
                  )}
                </span>
                <span id={`${id}-detalhe`} className="config-ia-detalhe muted">
                  {opcao.env_var ? (
                    <span>
                      <code>{opcao.env_var}</code> ·{" "}
                      {opcao.chave_configurada
                        ? "Configurada no ambiente"
                        : "Não configurada"}
                    </span>
                  ) : (
                    <span>
                      Binário <code>claude</code>{" "}
                      {config.cli_local_binario
                        ? "encontrado"
                        : "não encontrado"}
                    </span>
                  )}
                  {!opcao.disponivel && opcao.motivo_indisponivel && (
                    <span>{opcao.motivo_indisponivel}</span>
                  )}
                </span>
              </label>
            );
          })}
        </div>
      </fieldset>

      <section
        className="card config-ia-modelos"
        aria-labelledby="config-ia-modelos-titulo"
      >
        <div className="config-ia-modelos-topo">
          <h2 id="config-ia-modelos-titulo">Modelos · {info.nome}</h2>
          <button
            className="btn ghost sm"
            type="button"
            disabled={salvando}
            onClick={() =>
              editarModelos({
                verificacao: info.modelo_padrao,
                analise: info.modelo_padrao,
              })
            }
          >
            Restaurar padrão
          </button>
        </div>
        <div className="config-ia-grade">
          {ETAPAS.map(({ id, rotulo }) => (
            <div className="config-ia-campo" key={id}>
              <label htmlFor={`config-ia-modelo-${id}`}>{rotulo}</label>
              <input
                id={`config-ia-modelo-${id}`}
                className="input"
                type="text"
                autoComplete="off"
                spellCheck={false}
                value={rascunhos[selecionado]?.[id] ?? info[`modelo_${id}`]}
                onChange={(e) => editarModelos({ [id]: e.target.value })}
                required
                maxLength={120}
                disabled={salvando}
                aria-describedby="config-ia-modelo-dica"
              />
            </div>
          ))}
        </div>
        <p id="config-ia-modelo-dica" className="muted">
          Padrão deste provedor: <code>{info.modelo_padrao}</code>. Use nomes
          sem espaços.
        </p>
        {info.aviso_compliance && (
          <div className="config-ia-aviso warn" role="note">
            <b>Limites de uso do Claude CLI</b>
            <p>{info.aviso_compliance}</p>
          </div>
        )}
        {selecaoBloqueada && (
          <div
            className="config-ia-aviso err"
            id="config-ia-bloqueio"
            role="alert"
          >
            O Claude CLI está bloqueado. Para ativá-lo, o servidor precisa de{" "}
            <code>SIFT_ALLOW_LOCAL_CLI=1</code> e deve escutar apenas em
            loopback (<code>127.0.0.1</code>, <code>localhost</code> ou{" "}
            <code>::1</code>).
          </div>
        )}
      </section>

      <div className="config-ia-acoes">
        <button
          className="btn"
          type="submit"
          disabled={salvando || selecaoBloqueada}
          aria-describedby={selecaoBloqueada ? "config-ia-bloqueio" : undefined}
        >
          {salvando ? "Salvando…" : "Salvar configuração"}
        </button>
        {feedback?.tipo === "err" && (
          <p className="config-ia-aviso err" role="alert">
            {feedback.texto}
          </p>
        )}
        <div role="status" className="config-ia-retorno">
          {feedback?.tipo === "ok" && (
            <span className="tag dot ok">{feedback.texto}</span>
          )}
        </div>
      </div>
    </form>
  );
}
