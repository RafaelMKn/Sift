import {
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
  useId,
  useRef,
  useState,
} from "react";
import { useNavigate } from "react-router-dom";

const ABAS = ["URL avulsa", "Planilha CSV"];

export function Entrada({ csv }: { csv: ReactNode }) {
  const id = useId();
  const [aba, setAba] = useState(0);
  const botoes = useRef<(HTMLButtonElement | null)[]>([]);
  const titulo = `${id}-titulo`;

  function navegar(e: KeyboardEvent<HTMLButtonElement>, atual: number) {
    const passo = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!passo) return;
    e.preventDefault();
    const proxima = (atual + passo + ABAS.length) % ABAS.length;
    setAba(proxima);
    botoes.current[proxima]?.focus();
  }

  return (
    <section className="card fila-entrada" aria-labelledby={titulo}>
      <h2 id={titulo}>Entrada</h2>
      <div className="fila-abas" role="tablist" aria-labelledby={titulo}>
        {ABAS.map((rotulo, i) => (
          <button
            key={rotulo}
            type="button"
            role="tab"
            id={`${id}-aba-${i}`}
            aria-controls={`${id}-painel-${i}`}
            aria-selected={aba === i}
            tabIndex={aba === i ? 0 : -1}
            ref={(el) => {
              botoes.current[i] = el;
            }}
            onClick={() => setAba(i)}
            onKeyDown={(e) => navegar(e, i)}
          >
            {rotulo}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        id={`${id}-painel-0`}
        aria-labelledby={`${id}-aba-0`}
        hidden={aba !== 0}
      >
        <FormularioUrl />
      </div>
      <div
        role="tabpanel"
        id={`${id}-painel-1`}
        aria-labelledby={`${id}-aba-1`}
        hidden={aba !== 1}
      >
        {csv}
      </div>
    </section>
  );
}

function FormularioUrl() {
  const id = useId();
  const navigate = useNavigate();
  const [url, setUrl] = useState("");
  const [erro, setErro] = useState(false);

  function enviar(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const aparada = url.trim();
    if (!aparada) {
      setErro(true);
      return;
    }
    void navigate(`/consulta?url=${encodeURIComponent(aparada)}`);
  }

  return (
    <form className="fila-url" onSubmit={enviar}>
      <label className="fila-csv-campo" htmlFor={id}>
        URL do lead
      </label>
      <div className="fila-url-controles">
        <input
          id={id}
          className="input"
          type="text"
          inputMode="url"
          value={url}
          aria-invalid={erro || undefined}
          aria-describedby={erro ? `${id}-erro` : undefined}
          onChange={(e) => {
            setUrl(e.currentTarget.value);
            setErro(false);
          }}
        />
        <button className="btn" type="submit">
          Gerar Raio-X
        </button>
      </div>
      {erro && (
        <p id={`${id}-erro`} className="fila-erro-inline" role="alert">
          Informe a URL do lead.
        </p>
      )}
    </form>
  );
}
