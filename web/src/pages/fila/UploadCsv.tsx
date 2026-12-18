import { useId, useRef, useState } from "react";
import { api, ErroPlanilhaCsv, type PreviaLote } from "../../api";

interface Props {
  loteEmAndamento: boolean;
  aoCriar: (id: string) => void;
  aoErro: () => void;
}

export function UploadCsv({ loteEmAndamento, aoCriar, aoErro }: Props) {
  const idArquivo = useId();
  const input = useRef<HTMLInputElement>(null);
  const pedidoPrevia = useRef(0);
  const [arquivo, setArquivo] = useState<File | null>(null);
  const [previa, setPrevia] = useState<PreviaLote | null>(null);
  const [colunas, setColunas] = useState<string[]>([]);
  const [colunaUrl, setColunaUrl] = useState("");
  const [carregando, setCarregando] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<Error | null>(null);

  async function carregarPrevia(arquivo: File, coluna?: string) {
    const pedido = ++pedidoPrevia.current;
    setPrevia(null);
    setColunaUrl(coluna ?? "");
    setErro(null);
    setCarregando(true);
    try {
      const dados = await api.previaLote(arquivo, coluna);
      if (pedido !== pedidoPrevia.current) return;
      setPrevia(dados);
      setColunas(dados.colunas);
      setColunaUrl(dados.coluna_url);
    } catch (e) {
      if (pedido !== pedidoPrevia.current) return;
      if (e instanceof ErroPlanilhaCsv) setColunas(e.colunas);
      setErro(
        e instanceof Error ? e : new Error("Não foi possível ler o CSV."),
      );
    } finally {
      if (pedido === pedidoPrevia.current) setCarregando(false);
    }
  }

  function escolherArquivo(novo: File | null) {
    setArquivo(novo);
    setColunas([]);
    if (novo) {
      void carregarPrevia(novo);
    } else {
      ++pedidoPrevia.current;
      setPrevia(null);
      setColunaUrl("");
      setErro(null);
      setCarregando(false);
    }
  }

  async function processar() {
    if (!arquivo || !previa || enviando || loteEmAndamento) return;
    setEnviando(true);
    setErro(null);
    try {
      const tarefa = await api.enviarLote(arquivo, colunaUrl);
      escolherArquivo(null);
      if (input.current) input.current.value = "";
      aoCriar(tarefa.id);
    } catch (e) {
      setErro(
        e instanceof Error ? e : new Error("Não foi possível iniciar o lote."),
      );
      aoErro();
    } finally {
      setEnviando(false);
    }
  }

  const opcoes = [...new Set(colunas)].filter((c) => c.trim());
  return (
    <section
      className="card fila-lotes-card"
      aria-labelledby="fila-upload-titulo"
    >
      <h2 id="fila-upload-titulo">Enviar CSV</h2>
      <div className="fila-csv-seletor">
        <input
          ref={input}
          id={idArquivo}
          className="sr-only"
          type="file"
          accept=".csv,text/csv"
          disabled={enviando}
          onChange={(e) => escolherArquivo(e.currentTarget.files?.[0] ?? null)}
        />
        <label className="btn ghost" htmlFor={idArquivo}>
          Escolher arquivo
        </label>
        <span className="muted" aria-live="polite">
          {arquivo?.name ?? "Nenhum arquivo escolhido"}
        </span>
      </div>
      {carregando && (
        <p className="muted" role="status">
          Carregando a prévia…
        </p>
      )}
      {erro && (
        <div className="fila-erro-inline" role="alert">
          <p>{erro.message}</p>
          {erro instanceof ErroPlanilhaCsv && erro.erros.length > 0 && (
            <ul className="fila-csv-erros">
              {erro.erros.map(({ linha, erro }, i) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: lista sem identificador estável, substituída por inteiro e sem reordenação
                <li key={i}>
                  Linha {linha}: {erro}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {arquivo && opcoes.length > 0 && (
        <label className="fila-csv-campo">
          <span>Coluna de URL</span>
          <select
            className="input"
            value={colunaUrl}
            disabled={carregando || enviando}
            onChange={(e) =>
              void carregarPrevia(arquivo, e.currentTarget.value)
            }
          >
            <option value="" disabled>
              Escolha a coluna de URL
            </option>
            {opcoes.map((coluna) => (
              <option key={coluna} value={coluna}>
                {coluna}
              </option>
            ))}
          </select>
        </label>
      )}
      {previa && <TabelaPrevia previa={previa} />}
      {loteEmAndamento && (
        <p className="muted" role="status">
          Já existe um lote em andamento.
        </p>
      )}
      {arquivo && (
        <div>
          <button
            type="button"
            className="btn sm"
            onClick={processar}
            disabled={!previa || enviando || loteEmAndamento}
          >
            {enviando ? "Enviando…" : "Processar"}
          </button>
        </div>
      )}
    </section>
  );
}

function TabelaPrevia({ previa }: { previa: PreviaLote }) {
  const colunaId = previa.colunas.find(
    (c) =>
      c.trim().toLowerCase().normalize("NFKD").replace(/\p{M}/gu, "") === "id",
  );
  let idGerado = 0;
  return (
    <>
      <p className="muted">
        {previa.total_urls} URLs · {previa.ignoradas} linhas ignoradas ·
        Codificação: {previa.encoding}
        {" · Delimitador: "}
        <code>{previa.delimitador}</code>
      </p>
      {previa.ids_gerados && (
        <p className="fila-aviso fila-csv-aviso" role="note">
          IDs gerados automaticamente para as linhas com URL.
        </p>
      )}
      <table className="fila-csv-previa">
        <caption className="sr-only">Prévia do CSV (até 5 linhas)</caption>
        <thead>
          <tr>
            <th scope="col">ID</th>
            <th scope="col">URL</th>
          </tr>
        </thead>
        <tbody>
          {previa.previa.slice(0, 5).map((linha, i) => {
            const url = linha[previa.coluna_url]?.trim();
            const id = previa.ids_gerados
              ? url
                ? String(++idGerado)
                : ""
              : colunaId && linha[colunaId];
            return (
              // biome-ignore lint/suspicious/noArrayIndexKey: lista sem identificador estável, substituída por inteiro e sem reordenação
              <tr key={i}>
                <td className="mono">{id || "—"}</td>
                <td>{url || "—"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </>
  );
}
