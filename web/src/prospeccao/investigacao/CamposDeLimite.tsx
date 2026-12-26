import {
  type CampoDeLimite,
  type LimitesDigitados,
  megas,
  type PropostaDeLimite,
} from "./formulario";

const inteiro = (n: number) => n.toLocaleString("pt-BR");

export const idDoLimite = (campo: CampoDeLimite) => `iv-limite-${campo}`;

const CAMPOS: readonly { campo: CampoDeLimite; rotulo: string }[] = [
  { campo: "acoes", rotulo: "Ações" },
  { campo: "dados", rotulo: "Dados, em MB" },
  { campo: "tokens", rotulo: "Tokens de IA" },
];

function dicaDosTokens({ sugestao, ia_com_limite }: PropostaDeLimite): string {
  if (sugestao.tokens > 0)
    return `Servem para o Sift sugerir oportunidades com IA. Com zero, ele não sugere. No máximo ${inteiro(sugestao.tokens)}.`;
  return ia_com_limite === false
    ? "A IA desta instalação não aceita limite de gasto. Por isso, esta prospecção não usa tokens."
    : "O servidor não sugeriu tokens para esta prospecção.";
}

const dica = (campo: CampoDeLimite, proposta: PropostaDeLimite): string =>
  ({
    acoes: `Cada site lido gasta uma ação. No máximo ${inteiro(proposta.sugestao.acoes)}.`,
    dados: `É o que o Sift baixa ao ler os sites. No máximo ${inteiro(megas(proposta.sugestao.bytes))}.`,
    tokens: dicaDosTokens(proposta),
  })[campo];

/** Os três limites, já com a sugestão. A pessoa confirma ou reduz; o erro fica junto do campo. */
export function CamposDeLimite({
  proposta,
  digitados,
  erros,
  aoMudar,
}: {
  proposta: PropostaDeLimite;
  digitados: LimitesDigitados;
  erros: Partial<Record<CampoDeLimite, string>>;
  aoMudar: (campo: CampoDeLimite, valor: string) => void;
}) {
  const { candidatos, sugestao } = proposta;
  return (
    <fieldset className="pq-grupo pq-filtros">
      <legend>Limite de gasto</legend>
      <p className="muted pq-dica">
        A sugestão é para{" "}
        {candidatos === 1 ? "1 empresa" : `${inteiro(candidatos)} empresas`},
        todas juntas. Você pode reduzir. Depois de confirmado, o limite não
        muda.
      </p>
      <div className="pq-duas">
        {CAMPOS.map(({ campo, rotulo }) => {
          const id = idDoLimite(campo);
          const erro = erros[campo];
          return (
            <div key={campo} className="pq-campo">
              <label htmlFor={id}>{rotulo}</label>
              <p id={`${id}-dica`} className="muted pq-dica">
                {dica(campo, proposta)}
              </p>
              <input
                id={id}
                className="input"
                type="text"
                inputMode="numeric"
                autoComplete="off"
                value={digitados[campo]}
                readOnly={
                  campo === "tokens" &&
                  sugestao.tokens === 0 &&
                  digitados.tokens === "0"
                }
                aria-invalid={Boolean(erro)}
                aria-describedby={`${id}-dica${erro ? ` ${id}-erro` : ""}`}
                onChange={(e) => aoMudar(campo, e.target.value)}
              />
              {erro && (
                <p id={`${id}-erro`} className="pq-erro">
                  {erro}
                </p>
              )}
            </div>
          );
        })}
      </div>
    </fieldset>
  );
}
