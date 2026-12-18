import { type FormEvent, useRef, useState } from "react";
import {
  api,
  ErroImportacaoCsv,
  type NovaOferta,
  type Oferta,
} from "../../api";
import { useCarregar } from "../../hooks";
import "./GestaoPortfolio.css";

const CAMPOS = [
  {
    chave: "nome",
    rotulo: "Nome",
    limite: 120,
    obrigatorio: true,
    longo: false,
  },
  {
    chave: "categoria",
    rotulo: "Categoria (opcional)",
    limite: 2000,
    obrigatorio: false,
    longo: false,
  },
  {
    chave: "descricao",
    rotulo: "Descrição",
    limite: 2000,
    obrigatorio: true,
    longo: true,
  },
  {
    chave: "criterio_3",
    rotulo: "Critério 3",
    limite: 2000,
    obrigatorio: true,
    longo: true,
  },
  {
    chave: "criterio_7",
    rotulo: "Critério 7",
    limite: 2000,
    obrigatorio: true,
    longo: true,
  },
] as const;

const AVISO_VERSAO =
  "Ao mudar o nome ou um critério, os fits já calculados ficam na versão anterior até uma nova análise.";
const carregarPortfolio = () => api.listarPortfolio(true);

type Retorno = { sucesso: string } | { erro: Error };

function csvInvalido(erro: string) {
  return new ErroImportacaoCsv([{ linha: 1, erro }]);
}

function lerCsv(arquivo: File): Promise<string> {
  if (arquivo.size > 1_000_000)
    return Promise.reject(csvInvalido("O CSV deve ter no máximo 1 MB."));
  return new Promise((resolve, reject) => {
    const leitor = new FileReader();
    leitor.onerror = leitor.onabort = () =>
      reject(new Error("Não foi possível ler o arquivo CSV."));
    leitor.onload = () => {
      try {
        resolve(
          new TextDecoder("utf-8", { fatal: true }).decode(
            leitor.result as ArrayBuffer,
          ),
        );
      } catch {
        reject(csvInvalido("O CSV deve ser texto UTF-8 válido."));
      }
    };
    leitor.readAsArrayBuffer(arquivo);
  });
}

export function GestaoPortfolio({ aoSalvar }: { aoSalvar: () => void }) {
  const { dados, erro, carregando, recarregar } =
    useCarregar(carregarPortfolio);
  const [incluirArquivadas, setIncluirArquivadas] = useState(false);
  const [edicao, setEdicao] = useState<Oferta | "nova" | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [retorno, setRetorno] = useState<Retorno | null>(null);
  const [arquivo, setArquivo] = useState<File | null>(null);
  const inputCsv = useRef<HTMLInputElement>(null);

  const ofertas = (dados ?? []).filter((o) => incluirArquivadas || o.ativo);
  const indisponivel = ocupado || carregando || Boolean(erro);

  async function executar(operacao: () => Promise<string>) {
    if (indisponivel) return;
    setOcupado(true);
    setRetorno(null);
    try {
      const sucesso = await operacao();
      setRetorno({ sucesso });
      recarregar();
      aoSalvar();
    } catch (e) {
      setRetorno({
        erro: e instanceof Error ? e : new Error("Não foi possível salvar."),
      });
    } finally {
      setOcupado(false);
    }
  }

  function abrirEdicao(oferta: Oferta | "nova" | null) {
    setRetorno(null);
    setEdicao(oferta);
  }

  function salvarOferta(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!edicao) return;
    const dadosForm = new FormData(e.currentTarget);
    const texto = (campo: (typeof CAMPOS)[number]["chave"]) =>
      String(dadosForm.get(campo) ?? "").trim();
    const oferta: NovaOferta = {
      nome: texto("nome"),
      categoria: texto("categoria"),
      descricao: texto("descricao"),
      criterio_3: texto("criterio_3"),
      criterio_7: texto("criterio_7"),
    };
    void executar(async () => {
      if (edicao === "nova") await api.criarOferta(oferta);
      else await api.atualizarOferta(edicao.id, oferta);
      setEdicao(null);
      return edicao === "nova" ? "Oferta criada." : "Oferta atualizada.";
    });
  }

  function mudarAtivo(oferta: Oferta) {
    void executar(async () => {
      if (oferta.ativo) await api.arquivarOferta(oferta.id);
      else await api.atualizarOferta(oferta.id, { ativo: true });
      return oferta.ativo ? "Oferta arquivada." : "Oferta reativada.";
    });
  }

  function importar(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!arquivo) return;
    void executar(async () => {
      const { criadas, atualizadas, inalteradas } =
        await api.importarPortfolioCsv(await lerCsv(arquivo));
      setArquivo(null);
      if (inputCsv.current) inputCsv.current.value = "";
      return `CSV importado. Criadas: ${criadas} · Atualizadas: ${atualizadas} · Inalteradas: ${inalteradas}.`;
    });
  }

  const ofertaEditada = edicao === "nova" ? null : edicao;
  const errosCsv =
    retorno && "erro" in retorno && retorno.erro instanceof ErroImportacaoCsv
      ? retorno.erro.erros
      : [];

  return (
    <section className="gestao-portfolio" aria-labelledby="portfolio-titulo">
      <header className="portfolio-linha">
        <h2 id="portfolio-titulo">Portfólio</h2>
        <div className="portfolio-acoes">
          <label>
            <input
              type="checkbox"
              checked={incluirArquivadas}
              onChange={(e) => setIncluirArquivadas(e.target.checked)}
            />
            {" Incluir arquivadas"}
          </label>
          <button
            className="btn sm"
            type="button"
            disabled={indisponivel || edicao !== null}
            onClick={() => abrirEdicao("nova")}
          >
            Nova oferta
          </button>
        </div>
      </header>

      {retorno &&
        ("sucesso" in retorno ? (
          <p className="portfolio-retorno ok" role="status">
            {retorno.sucesso}
          </p>
        ) : (
          <div className="portfolio-retorno err" role="alert">
            <p>{retorno.erro.message}</p>
            {errosCsv.length > 0 && (
              <ul>
                {errosCsv.map(({ linha, erro }, i) => (
                  // biome-ignore lint/suspicious/noArrayIndexKey: lista sem identificador estável, substituída por inteiro e sem reordenação
                  <li key={`${linha}-${i}`}>
                    Linha {linha}: {erro}
                  </li>
                ))}
              </ul>
            )}
          </div>
        ))}
      {erro && (
        <div className="portfolio-retorno err" role="alert">
          <p>Não foi possível carregar o portfólio: {erro}</p>
          <button className="btn ghost sm" type="button" onClick={recarregar}>
            Tentar de novo
          </button>
        </div>
      )}
      {carregando && (
        <p role="status" className="muted">
          Carregando ofertas…
        </p>
      )}

      {edicao && (
        <form
          className="card portfolio-form"
          key={ofertaEditada?.id ?? "nova"}
          onSubmit={salvarOferta}
        >
          <h3>
            {ofertaEditada ? `Editar ${ofertaEditada.nome}` : "Nova oferta"}
          </h3>
          {ofertaEditada && <p className="muted">{AVISO_VERSAO}</p>}
          <fieldset disabled={indisponivel}>
            {CAMPOS.map(({ chave, rotulo, limite, obrigatorio, longo }) => {
              const props = {
                name: chave,
                className: "input",
                maxLength: limite,
                required: obrigatorio,
                defaultValue: ofertaEditada?.[chave] ?? "",
              };
              return (
                // biome-ignore lint/a11y/noLabelWithoutControl: o controle (input ou textarea) é renderizado dentro do label
                <label key={chave}>
                  {rotulo}
                  {longo ? (
                    <textarea {...props} rows={3} />
                  ) : (
                    // biome-ignore lint/a11y/noAutofocus: foco inicial intencional ao abrir o painel/formulário
                    <input {...props} autoFocus={chave === "nome"} />
                  )}
                </label>
              );
            })}
            <div className="portfolio-acoes">
              <button className="btn sm" type="submit">
                Salvar oferta
              </button>
              <button
                className="btn ghost sm"
                type="button"
                onClick={() => abrirEdicao(null)}
              >
                Cancelar
              </button>
            </div>
          </fieldset>
        </form>
      )}

      <form className="card portfolio-form" onSubmit={importar}>
        <h3>Importar CSV</h3>
        <p className="muted">
          Use UTF-8 (até 1 MB), com vírgula ou ponto e vírgula. Colunas:{" "}
          <code>nome</code> (ou <code>produto</code>), <code>descricao</code>,{" "}
          <code>criterio_3</code>, <code>criterio_7</code> e{" "}
          <code>categoria</code> (opcional).
        </p>
        <p className="muted">
          A importação mescla pelo nome e reativa ofertas arquivadas que constam
          no arquivo. {AVISO_VERSAO}
        </p>
        <fieldset disabled={indisponivel || edicao !== null}>
          <label>
            Arquivo CSV
            <input
              className="input"
              type="file"
              accept=".csv,text/csv"
              ref={inputCsv}
              onChange={(e) => setArquivo(e.target.files?.[0] ?? null)}
            />
          </label>
          <button className="btn sm" type="submit" disabled={!arquivo}>
            Importar CSV
          </button>
        </fieldset>
      </form>
      {ocupado && (
        <p className="muted" role="status">
          Salvando alterações no portfólio…
        </p>
      )}

      {!carregando &&
        !erro &&
        (ofertas.length ? (
          <ul className="fit-portfolio">
            {ofertas.map((oferta) => (
              <li key={oferta.id} className="card">
                <h3>{oferta.nome}</h3>
                {oferta.categoria && (
                  <p className="muted">{oferta.categoria}</p>
                )}
                <div className="portfolio-tags">
                  <span className={`tag ${oferta.ativo ? "ok" : "neutral"}`}>
                    {oferta.ativo ? "Ativa" : "Arquivada"}
                  </span>
                  <span className="tag p">Matriz {oferta.versao_matriz}</span>
                </div>
                <p>{oferta.descricao}</p>
                <dl className="fit-crit">
                  <dt>3</dt>
                  <dd>{oferta.criterio_3}</dd>
                  <dt>7</dt>
                  <dd>{oferta.criterio_7}</dd>
                </dl>
                <div className="portfolio-acoes portfolio-card-acoes">
                  <button
                    className="btn ghost sm"
                    type="button"
                    disabled={indisponivel || edicao !== null}
                    aria-label={`Editar ${oferta.nome}`}
                    onClick={() => abrirEdicao(oferta)}
                  >
                    Editar
                  </button>
                  <button
                    className="btn ghost sm"
                    type="button"
                    disabled={indisponivel || edicao !== null}
                    aria-label={`${oferta.ativo ? "Arquivar" : "Reativar"} ${oferta.nome}`}
                    onClick={() => mudarAtivo(oferta)}
                  >
                    {oferta.ativo ? "Arquivar" : "Reativar"}
                  </button>
                </div>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">
            {incluirArquivadas
              ? "Nenhuma oferta cadastrada."
              : "Nenhuma oferta ativa."}
          </p>
        ))}
    </section>
  );
}
