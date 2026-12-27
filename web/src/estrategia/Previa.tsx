// O que o rascunho mudaria, calculado pelo servidor sem gravar. A tela só separa e mostra (issue 440).
import { useEffect, useState } from "react";
import {
  type Previa as Dados,
  lerPrevia,
  type PosicaoNaPrevia,
  type TipoDaPrevia,
} from "./fonte";

interface Props {
  tipo: TipoDaPrevia;
  versao: number;
  /** A versão em uso que a confirmação mostra: prévia de outra não vale. */
  ativa: number | null;
}

const ESTADOS: Record<string, string> = {
  actionable: "acionável",
  pending: "pendente",
  ineligible: "não passa",
  blocked: "bloqueado",
  stale: "desatualizado",
};
const estado = (codigo: string) => ESTADOS[codigo] ?? codigo;

const par = (p: { alvo_id: string; oferta_id: string }) =>
  `Empresa ${p.alvo_id}, oferta ${p.oferta_id}`;

const lugar = (posicao: number | null, nota: string | null) =>
  posicao === null
    ? "sem posição"
    : `${posicao}º (nota ${(nota ?? "").replace(".", ",")})`;

function Lista({ nome, itens }: { nome: string; itens: [string, string][] }) {
  return (
    <>
      <h4>
        {nome}: <span className="num">{itens.length}</span>
      </h4>
      {itens.length > 0 && (
        // biome-ignore lint/a11y/noNoninteractiveTabindex: lista rolável pelo teclado
        <ul className="est-previa-lista" aria-label={nome} tabIndex={0}>
          {itens.map(([chave, texto]) => (
            <li key={chave}>{texto}</li>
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

function Posicoes({ dados }: { dados: Dados }) {
  const de = (situacao: string) =>
    dados.rankings
      .filter((r) => r.situacao === situacao)
      .map((r) => r.oferta_id)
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
                `${p.alvo_tipo}-${p.alvo_id}-${p.oferta_id}`,
                `${par(p)}: de ${lugar(p.posicao_atual, p.nota_atual)} para ${lugar(p.posicao_nova, p.nota_nova)}`,
              ])}
          />
        </>
      )}
    </>
  );
}

export function Previa({ tipo, versao, ativa }: Props) {
  const [dados, setDados] = useState<Dados | null>(null);
  const [erro, setErro] = useState("");

  useEffect(() => {
    let vale = true;
    lerPrevia(tipo, versao).then(
      (lida) => vale && setDados(lida),
      (e: Error) => vale && setErro(e.message),
    );
    return () => {
      vale = false;
    };
  }, [tipo, versao]);

  const velha =
    dados !== null &&
    (dados.versao !== versao || dados.versoes[tipo] !== ativa);

  return (
    <div className="est-previa" aria-live="polite" aria-busy={!dados && !erro}>
      {erro ? (
        <p className="est-erro">Não foi possível calcular a prévia. {erro}</p>
      ) : !dados ? (
        <p className="muted">Calculando a prévia…</p>
      ) : velha ? (
        <p className="est-erro">
          O que está em uso mudou. Cancele e recarregue a página para ver a
          prévia certa.
        </p>
      ) : tipo === "pesos" ? (
        <Posicoes dados={dados} />
      ) : (
        <Estados dados={dados} />
      )}
    </div>
  );
}
