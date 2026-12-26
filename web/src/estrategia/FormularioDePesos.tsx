import { useState } from "react";
import { conferirPesos, type Pesos } from "./fonte";
import { useEnvio } from "./useEnvio";

const COMPONENTES: [keyof Pesos, string, string][] = [
  ["fit", "Fit", "Quanto a oferta combina com a empresa."],
  [
    "icp_opcional",
    "Critérios opcionais do cliente ideal",
    "Quanto a empresa atende ao que é desejável, mas não obrigatório.",
  ],
  [
    "forca_da_oportunidade",
    "Força da oportunidade",
    "Quão forte é o sinal de que há o que oferecer agora.",
  ],
  [
    "cobertura",
    "Cobertura",
    "Quanto das informações da empresa foi encontrado.",
  ],
];

/** Vazio, negativo ou quebrado não é peso. */
function lerPesos(textos: Record<keyof Pesos, string>): Pesos | null {
  const pesos = {} as Pesos;
  for (const [nome] of COMPONENTES) {
    if (!/^\d{1,3}$/.test(textos[nome].trim())) return null;
    pesos[nome] = Number(textos[nome]);
  }
  return pesos;
}

export function FormularioDePesos({ iniciais }: { iniciais: Pesos }) {
  const [textos, setTextos] = useState(
    () =>
      Object.fromEntries(
        COMPONENTES.map(([nome]) => [nome, String(iniciais[nome])]),
      ) as Record<keyof Pesos, string>,
  );
  const [conferido, setConferido] = useState(false);
  const { enviar, enviando, erro, setErro } = useEnvio();
  const pesos = lerPesos(textos);
  const soma = pesos
    ? Object.values(pesos).reduce((total, n) => total + n, 0)
    : null;

  function conferir() {
    setConferido(false);
    if (!pesos || soma !== 100) {
      setErro("Os pesos precisam ser números inteiros e somar 100.");
      return;
    }
    enviar(async () => {
      await conferirPesos(pesos);
      setConferido(true);
    });
  }

  return (
    <section className="card est-bloco" aria-labelledby="est-pesos">
      <h2 id="est-pesos">Pesos da ordem da fila</h2>
      <p className="muted">
        Entre as empresas que passaram, a nota só decide a ordem. Ela não é
        chance de compra. Os valores iniciais são uma hipótese ainda não medida.
      </p>
      <form
        className="est-pesos"
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          conferir();
        }}
      >
        {COMPONENTES.map(([nome, rotulo, explicacao]) => (
          <div key={nome} className="est-peso">
            <label htmlFor={`peso-${nome}`}>{rotulo}</label>
            <input
              id={`peso-${nome}`}
              className="input num"
              type="number"
              inputMode="numeric"
              min={0}
              max={100}
              step={1}
              aria-describedby={`peso-${nome}-explicacao`}
              value={textos[nome]}
              onChange={(e) => {
                setTextos({ ...textos, [nome]: e.target.value });
                setConferido(false);
                setErro(null);
              }}
            />
            <p id={`peso-${nome}-explicacao`} className="muted">
              {explicacao}
            </p>
          </div>
        ))}
        <p className="est-soma num">Soma: {soma ?? "incompleta"} de 100</p>
        <button className="btn" type="submit" aria-disabled={enviando}>
          Conferir pesos
        </button>
      </form>
      <p role="status">
        {conferido &&
          "Os pesos somam 100. Ainda não é possível salvar nem ativar pesos."}
      </p>
      {erro && (
        <p role="alert" className="est-erro">
          {erro}
        </p>
      )}
    </section>
  );
}
