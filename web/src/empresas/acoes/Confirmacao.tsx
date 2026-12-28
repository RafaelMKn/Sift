// A confirmação de Atualizar e de Reanalisar: lê o limite, mostra o que vai acontecer,
// confere de novo no clique e envia uma vez (issue 492).
import {
  type ReactNode,
  type RefObject,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";
import { Link } from "react-router-dom";
import { semRepeticao } from "../../execucoes/teclado";
import { useCarregar } from "../../hooks";
import { useEnvioUnico } from "../../pages/ProspectarEnvio";
import type { OrcamentoDaProspeccao } from "../../prospeccao/investigacao/tipos";
import type { Alvo } from "./alvos";
import { type Feito, lerLimite } from "./fonte";

export const LEITURA_DESLIGADA =
  "A leitura de sites está desligada nesta instalação: o pedido ficaria parado na fila.";

/** O que a pessoa confirma: o texto na tela e o pedido que sai dele. */
export interface Proposta {
  /** Os números do pedido: se mudarem, a tela mostra os novos antes de enviar. */
  numeros: object;
  detalhes: ReactNode;
  enviar: () => Promise<Feito>;
}

export interface Acao {
  titulo: string;
  pergunta: string;
  confirmar: string;
  alvos: readonly Alvo[];
  /** Nulo quando a resposta não traz os números para confirmar. */
  propor: (orcamento: OrcamentoDaProspeccao, alvo: Alvo) => Proposta | null;
}

const focar = (elemento: HTMLElement | null) => elemento?.focus();

/** A escolha e a leitura do limite da prospecção escolhida. */
function useEscolha(alvos: readonly Alvo[]) {
  const [chave, setChave] = useState<string | null>(null);
  const alvo = alvos.find((a) => a.chave === chave) ?? (alvos[0] as Alvo);
  const { prospeccao } = alvo;
  const lido = useCarregar(
    async () => ({ prospeccao, orcamento: await lerLimite(prospeccao) }),
    [prospeccao],
  );
  const [revisto, setRevisto] = useState<typeof lido.dados>(null);
  // Só vale a leitura da própria prospecção: a de outra, ainda na tela, não serve.
  const orcamento =
    [revisto, lido.dados].find((d) => d?.prospeccao === prospeccao)
      ?.orcamento ?? null;
  return {
    alvo,
    orcamento,
    lendo: lido.carregando,
    erro: lido.erro,
    reler: lido.recarregar,
    escolher: (nova: string) => {
      setChave(nova);
      setRevisto(null);
    },
    rever: (novo: OrcamentoDaProspeccao) =>
      setRevisto({ prospeccao, orcamento: novo }),
  };
}

type Escolhido = ReturnType<typeof useEscolha>;

/** Confere o limite no clique e envia uma vez só. */
function usePedido(
  escolha: Escolhido,
  propor: Acao["propor"],
  cabecalho: RefObject<HTMLHeadingElement | null>,
) {
  const [aviso, setAviso] = useState<string | null>(null);
  const [feito, setFeito] = useState<Feito | null>(null);
  const { ocupado, enviar, gesto } = useEnvioUnico();
  const confirmar = (vista: Proposta) =>
    enviar(
      async (concluir) => {
        setAviso(null);
        const { alvo } = escolha;
        const fresco = await lerLimite(alvo.prospeccao).catch((e: Error) => {
          throw new Error(
            `Não deu para conferir o limite, então nada foi pedido. ${e.message}`,
          );
        });
        const nova = fresco.leitura_ativa ? propor(fresco, alvo) : null;
        // Sem proposta, o botão sai da tela: o foco não pode se perder.
        if (!nova) cabecalho.current?.focus();
        escolha.rever(fresco);
        if (!nova) return;
        if (JSON.stringify(nova.numeros) !== JSON.stringify(vista.numeros)) {
          setAviso("O limite mudou. Confira e confirme de novo.");
          return;
        }
        setFeito(await nova.enviar());
        concluir();
      },
      (e) => setAviso((e as Error).message),
    );
  return {
    aviso,
    feito,
    ocupado,
    esquecerAviso: () => setAviso(null),
    aoConfirmar: (vista: Proposta) => gesto(() => confirmar(vista)),
  };
}

/** Mais de uma opção vira lista; uma só, texto. */
function Opcoes({
  alvos,
  alvo,
  pergunta,
  travada,
  aoEscolher,
}: {
  alvos: readonly Alvo[];
  alvo: Alvo;
  pergunta: string;
  travada: boolean;
  aoEscolher: (chave: string) => void;
}) {
  const nome = useId();
  if (alvos.length === 1) return <p>{alvo.rotulo}</p>;
  return (
    <fieldset className="emp-opcoes" disabled={travada}>
      <legend>{pergunta}</legend>
      {alvos.map((a) => (
        <label key={a.chave}>
          <input
            type="radio"
            name={nome}
            checked={a.chave === alvo.chave}
            onChange={() => aoEscolher(a.chave)}
          />
          {a.rotulo}
        </label>
      ))}
    </fieldset>
  );
}

/** O que a tela sabe do limite antes de enviar. */
function Limite({
  escolha: { orcamento, lendo, erro },
  proposta,
}: {
  escolha: Escolhido;
  proposta: Proposta | null;
}) {
  if (orcamento) {
    if (!orcamento.leitura_ativa) return <p>{LEITURA_DESLIGADA}</p>;
    if (proposta) return proposta.detalhes;
    return <p>Não deu para calcular o limite desta prospecção agora.</p>;
  }
  if (lendo)
    return (
      <p className="muted" role="status">
        Lendo o limite…
      </p>
    );
  return erro && <p role="alert">{erro}</p>;
}

/** Depois do pedido: o caminho para acompanhar, ou o botão que relê o dossiê. */
function Depois({
  acompanhar,
  aoRecarregar,
}: {
  acompanhar: string | null;
  aoRecarregar: () => void;
}) {
  if (acompanhar)
    return (
      <Link ref={focar} className="btn" to={acompanhar}>
        Acompanhar a atualização
      </Link>
    );
  return (
    <button ref={focar} type="button" className="btn" onClick={aoRecarregar}>
      Carregar o dossiê de novo
    </button>
  );
}

function Botoes({
  pedido: { feito, ocupado, aoConfirmar },
  proposta,
  confirmar,
  aoReler,
  aoFechar,
  aoRecarregar,
}: {
  pedido: ReturnType<typeof usePedido>;
  proposta: Proposta | null;
  confirmar: string;
  /** Nulo quando não há leitura para refazer. */
  aoReler: (() => void) | null;
  aoFechar: () => void;
  aoRecarregar: () => void;
}) {
  return (
    <div className="emp-acoes">
      {aoReler && (
        <button type="button" className="btn" onClick={aoReler}>
          Tentar de novo
        </button>
      )}
      {!feito && proposta && (
        <button
          type="button"
          className="btn"
          aria-disabled={ocupado || undefined}
          aria-busy={ocupado}
          onKeyDown={semRepeticao}
          onClick={aoConfirmar(proposta)}
        >
          {ocupado ? "Enviando…" : confirmar}
        </button>
      )}
      {feito && (
        <Depois acompanhar={feito.acompanhar} aoRecarregar={aoRecarregar} />
      )}
      <button
        type="button"
        className="btn ghost"
        aria-disabled={ocupado || undefined}
        onClick={() => !ocupado && aoFechar()}
      >
        {feito ? "Fechar" : "Cancelar"}
      </button>
    </div>
  );
}

export function Confirmacao({
  acao: { titulo, pergunta, confirmar, alvos, propor },
  aoFechar,
  aoRecarregar,
}: {
  acao: Acao;
  aoFechar: () => void;
  aoRecarregar: () => void;
}) {
  const id = useId();
  const cabecalho = useRef<HTMLHeadingElement>(null);
  const escolha = useEscolha(alvos);
  const { alvo, orcamento } = escolha;
  const pedido = usePedido(escolha, propor, cabecalho);
  const { aviso, feito } = pedido;
  const proposta = orcamento?.leitura_ativa ? propor(orcamento, alvo) : null;
  // Falhou a leitura, ou veio sem os números: dá para ler de novo.
  const semLimite = orcamento
    ? orcamento.leitura_ativa && !proposta
    : !escolha.lendo;
  const reler = () => {
    // O botão sai da tela assim que a leitura começa.
    cabecalho.current?.focus();
    pedido.esquecerAviso();
    escolha.escolher(alvo.chave);
    escolha.reler();
  };

  useEffect(() => cabecalho.current?.focus(), []);

  return (
    <section aria-labelledby={id} className="emp-confirmacao">
      <h3 id={id} ref={cabecalho} tabIndex={-1}>
        {titulo}
      </h3>
      <Opcoes
        alvos={alvos}
        alvo={alvo}
        pergunta={pergunta}
        travada={pedido.ocupado || feito !== null}
        aoEscolher={(chave) => {
          pedido.esquecerAviso();
          escolha.escolher(chave);
        }}
      />
      <p>
        <Link to={`/prospectar/${alvo.prospeccao}/investigacao`}>
          Abrir a prospecção
        </Link>
      </p>
      {!feito && <Limite escolha={escolha} proposta={proposta} />}
      {aviso && <p role="alert">{aviso}</p>}
      <div role="status">{feito && <p>{feito.mensagem}</p>}</div>
      <Botoes
        pedido={pedido}
        proposta={proposta}
        confirmar={confirmar}
        aoReler={semLimite ? reler : null}
        aoFechar={aoFechar}
        aoRecarregar={aoRecarregar}
      />
    </section>
  );
}
