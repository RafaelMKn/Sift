// O que o rascunho mudaria, calculado pelo servidor sem gravar. A tela só separa e mostra (issue 440).
import {
  type ReactNode,
  type RefObject,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import { nomeEmTexto } from "../listas/NomeDoAlvo";
import type { EmpresaDoLead, TipoDeAlvo } from "../listas/tipos";
import {
  type Previa as Dados,
  lerEstrategia,
  lerPrevia,
  type PosicaoNaPrevia,
  type TipoDaPrevia,
} from "./fonte";

/** Aviso, na própria tela, de que uma versão em uso acabou de ser trocada. */
export const VERSAO_ATIVADA = "sift:versao-ativada";

const TIPOS: TipoDaPrevia[] = ["politica", "icp", "pesos"];

/**
 * A prévia vale enquanto as três versões em uso forem as de quando foi gerada.
 * Confere ao voltar para a janela, ao ativar algo na tela e antes de confirmar.
 */
export function usePrevia(
  tipo: TipoDaPrevia,
  versao: number,
  /** A versão em uso que a confirmação mostra: prévia de outra não vale. */
  ativa: number | null,
) {
  const [dados, setDados] = useState<Dados | null>(null);
  const [erro, setErro] = useState("");
  const [mudou, setMudou] = useState(false);
  const [rodada, setRodada] = useState(0);
  const gerada = useRef<Dados | null>(null);

  // biome-ignore lint/correctness/useExhaustiveDependencies: `rodada` pede a prévia de novo
  useEffect(() => {
    let vale = true;
    gerada.current = null;
    setDados(null);
    setErro("");
    setMudou(false);
    lerPrevia(tipo, versao).then(
      (lida) => {
        if (!vale) return;
        gerada.current = lida;
        setDados(lida);
      },
      (e: Error) => vale && setErro(e.message),
    );
    return () => {
      vale = false;
    };
  }, [tipo, versao, rodada]);

  const velha =
    dados !== null &&
    (mudou || dados.versao !== versao || dados.versoes[tipo] !== ativa);

  const conferir = useCallback(async () => {
    const antes = gerada.current;
    if (!antes) return true;
    const agora = await lerEstrategia();
    const igual = TIPOS.every(
      (t) => (agora[t].ativa?.versao ?? null) === antes.versoes[t],
    );
    if (!igual && gerada.current === antes) setMudou(true);
    return igual;
  }, []);

  useEffect(() => {
    // Sem resposta aqui, a conferência de antes de confirmar ainda vale.
    const olhar = () => void conferir().catch(() => {});
    window.addEventListener("focus", olhar);
    window.addEventListener(VERSAO_ATIVADA, olhar);
    return () => {
      window.removeEventListener("focus", olhar);
      window.removeEventListener(VERSAO_ATIVADA, olhar);
    };
  }, [conferir]);

  return {
    tipo,
    dados,
    erro,
    velha,
    conferir,
    /** O servidor recusou: a prévia já não vale. */
    vencer: () => setMudou(true),
    gerar: () => setRodada((n) => n + 1),
  };
}

const ESTADOS: Record<string, string> = {
  actionable: "acionável",
  pending: "pendente",
  ineligible: "não passa",
  blocked: "bloqueado",
  stale: "desatualizado",
};
const estado = (codigo: string) => ESTADOS[codigo] ?? codigo;

const par = (p: PosicaoNaPrevia | Dados["estados"][number]) => {
  const empresa = p.nome_da_empresa
    ? ({ nome: { valor: p.nome_da_empresa } } as EmpresaDoLead)
    : null;
  const nome = nomeEmTexto(p.alvo_tipo as TipoDeAlvo, p.alvo_id, empresa);
  return `${nome}, oferta ${p.nome_da_oferta ?? p.oferta_id}`;
};

const lugar = (posicao: number | null, nota: string | null) =>
  posicao === null
    ? "sem posição"
    : `${posicao}º (nota ${(nota ?? "").replace(".", ",")})`;

/** Lista com o total no título, rolável quando é grande. */
export function Lista({
  nome,
  itens,
}: {
  nome: string;
  itens: [string, ReactNode][];
}) {
  return (
    <>
      <h4>
        {nome}: <span className="num">{itens.length}</span>
      </h4>
      {itens.length > 0 && (
        // biome-ignore lint/a11y/noNoninteractiveTabindex: lista rolável pelo teclado
        <ul className="est-previa-lista" aria-label={nome} tabIndex={0}>
          {itens.map(([chave, item]) => (
            <li key={chave}>{item}</li>
          ))}
        </ul>
      )}
    </>
  );
}

function Estados({ dados }: { dados: Dados }) {
  if (dados.total_de_pares === 0)
    return (
      <p>Não há o que comparar: nenhuma empresa foi qualificada até agora.</p>
    );
  const lista = (entram: boolean): [string, string][] =>
    dados.estados
      .filter(
        (p) =>
          (p.estado_atual === "actionable") !== entram &&
          (p.estado_novo === "actionable") === entram,
      )
      .map((p) => [
        `${p.alvo_tipo}-${p.alvo_id}-${p.oferta_id}`,
        `${par(p)}: de ${estado(p.estado_atual)} para ${estado(p.estado_novo)}`,
      ]);
  return (
    <>
      <p>
        Comparadas {dados.estados.length} de {dados.total_de_pares} combinações
        de empresa e oferta.
      </p>
      <Lista nome="Passam a ser acionáveis" itens={lista(true)} />
      <Lista nome="Deixam de ser acionáveis" itens={lista(false)} />
    </>
  );
}

const mudou = (p: PosicaoNaPrevia) =>
  p.posicao_atual !== p.posicao_nova || p.nota_atual !== p.nota_nova;

const chave = (p: PosicaoNaPrevia) =>
  `${p.alvo_tipo}-${p.alvo_id}-${p.oferta_id}`;
const marca = (p: PosicaoNaPrevia) => (p.bloqueado ? " · bloqueado" : "");

function Posicoes({ dados }: { dados: Dados }) {
  const de = (situacao: string) =>
    dados.rankings
      .filter((r) => r.situacao === situacao)
      .map((r) => r.nome_da_oferta ?? r.oferta_id)
      .join(", ");
  const antigos = de("desatualizado");
  const semAplicacao = de("pesos_sem_aplicacao");
  return (
    <>
      {antigos && (
        <p>
          A fila gravada está desatualizada na oferta {antigos}: ela é de
          versões anteriores e não entra na comparação.
        </p>
      )}
      {semAplicacao && (
        <p>
          Com esses pesos não dá para ordenar a oferta {semAplicacao}: o cliente
          ideal em uso não tem critérios opcionais.
        </p>
      )}
      {dados.total_de_pares === 0 ? (
        <p>Não há o que comparar: não há fila ordenada para estes pesos.</p>
      ) : (
        <>
          <p>
            Pesos não mudam quem é acionável, só a ordem e a nota. Comparadas{" "}
            {dados.posicoes.length} de {dados.total_de_pares} posições.
          </p>
          <Lista
            nome="Mudam de posição ou nota"
            itens={dados.posicoes
              .filter(mudou)
              .map((p) => [
                chave(p),
                `${par(p)}: de ${lugar(p.posicao_atual, p.nota_atual)} para ${lugar(p.posicao_nova, p.nota_nova)}${marca(p)}`,
              ])}
          />
          {dados.posicoes.some((p) => p.bloqueado && !mudou(p)) && (
            <Lista
              nome="Bloqueados sem mudar de lugar"
              itens={dados.posicoes
                .filter((p) => p.bloqueado && !mudou(p))
                .map((p) => [
                  chave(p),
                  `${par(p)}: ${lugar(p.posicao_nova, p.nota_nova)}${marca(p)}`,
                ])}
            />
          )}
        </>
      )}
    </>
  );
}

type Estado = ReturnType<typeof usePrevia>;

export function Previa({
  previa,
  botaoDeGerar,
  aoGerar,
}: {
  previa: Estado;
  botaoDeGerar: RefObject<HTMLButtonElement | null>;
  aoGerar: () => void;
}) {
  const { tipo, dados, erro, velha } = previa;
  return (
    <div className="est-previa" aria-live="polite" aria-busy={!dados && !erro}>
      {erro ? (
        <p className="est-erro">Não foi possível calcular a prévia. {erro}</p>
      ) : !dados ? (
        <p className="muted">Calculando a prévia…</p>
      ) : velha ? (
        <>
          <p className="est-erro">
            O que está em uso mudou. Gere a prévia de novo antes de confirmar.
          </p>
          <button
            ref={botaoDeGerar}
            className="btn ghost"
            type="button"
            onClick={aoGerar}
          >
            Gerar a prévia de novo
          </button>
        </>
      ) : tipo === "pesos" ? (
        <Posicoes dados={dados} />
      ) : (
        <Estados dados={dados} />
      )}
    </div>
  );
}
