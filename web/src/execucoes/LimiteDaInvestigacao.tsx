import type { Dimensao, UsoDaDimensao, UsoDoOrcamento } from "./investigacao";
import { dados } from "./investigacaoFrases";

const NOMES: Record<Dimensao, string> = {
  acoes: "Ações",
  bytes: "Dados",
  tokens: "Tokens de IA",
};
const ORDEM: readonly Dimensao[] = ["acoes", "bytes", "tokens"];

const inteiro = (n: number) => n.toLocaleString("pt-BR");
const NAO_INFORMADO = "Não informado";

/** A quantidade na unidade da dimensão; o que a resposta não trouxe não vira zero. */
function quantidade(dimensao: Dimensao, valor: number | null): string {
  if (valor === null) return NAO_INFORMADO.toLowerCase();
  return dimensao === "bytes" ? dados(valor) : inteiro(valor);
}

function Barra({ nome, uso }: { nome: string; uso: UsoDaDimensao }) {
  if (uso.limite === null || uso.gasto === null || uso.limite === 0)
    return null;
  return (
    <progress
      className="exec-progresso"
      aria-label={`${nome}: gasto do limite`}
      max={uso.limite}
      value={Math.min(uso.gasto, uso.limite)}
    />
  );
}

function Uso({
  dimensao,
  uso,
  destaEmpresa,
}: {
  dimensao: Dimensao;
  uso: UsoDaDimensao;
  destaEmpresa: boolean;
}) {
  const nome = NOMES[dimensao];
  const texto = (valor: number | null) => quantidade(dimensao, valor);
  const vazio = uso.limite === null && uso.gasto === null;
  return (
    <div className="iv-dimensao">
      <dt>{nome}</dt>
      <dd>
        {vazio ? (
          <strong>{NAO_INFORMADO}</strong>
        ) : (
          <>
            <strong>
              Gasto: {texto(uso.gasto)} de {texto(uso.limite)}
            </strong>
            <Barra nome={nome} uso={uso} />
            <span className="muted">
              Em uso agora: {texto(uso.reservado)}. Restante:{" "}
              {texto(uso.restante)}.
            </span>
            {destaEmpresa && (
              <span>Gasto com esta empresa: {texto(uso.gasto_desta)}.</span>
            )}
          </>
        )}
      </dd>
    </div>
  );
}

/**
 * O gasto e o limite de cada dimensão. O limite é um só para todas as empresas da prospecção;
 * o tempo não é cobrado e aparece sempre como não medido.
 */
export function LimiteDaInvestigacao({
  orcamento,
  destaEmpresa = false,
}: {
  /** Nulo antes da confirmação, ou quando a resposta não o traz. */
  orcamento: UsoDoOrcamento | null;
  destaEmpresa?: boolean;
}) {
  return (
    <section className="card exec-bloco" aria-labelledby="iv-limite">
      <h2 id="iv-limite">Limite e gasto</h2>
      <p className="muted">
        O limite vale para todas as empresas desta prospecção, juntas.
      </p>
      {orcamento === null ? (
        <p>O limite ainda não foi informado.</p>
      ) : (
        <>
          {orcamento.fechado && (
            <p className="pq-aviso">
              O limite desta prospecção foi encerrado: nenhum site novo será
              lido. Para continuar, duplique a prospecção.
            </p>
          )}
          <dl className="iv-dimensoes">
            {ORDEM.map((d) => (
              <Uso
                key={d}
                dimensao={d}
                uso={orcamento[d]}
                destaEmpresa={destaEmpresa}
              />
            ))}
            <div className="iv-dimensao">
              <dt>Tempo</dt>
              <dd>
                <strong>Não medido</strong>
              </dd>
            </div>
          </dl>
        </>
      )}
    </section>
  );
}
