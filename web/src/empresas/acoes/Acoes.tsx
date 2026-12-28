// Atualizar e Reanalisar no dossiê: duas ações separadas, cada uma com a própria
// confirmação (issue 492).
import {
  type ReactNode,
  type RefObject,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { dados } from "../../execucoes/investigacaoFrases";
import { semRepeticao } from "../../execucoes/teclado";
import { plural } from "../../pages/ProspectarResumo";
import type { Dossie } from "../dossie";
import {
  alvosDaAtualizacao,
  alvosDaReanalise,
  limitesDeUma,
  motivoSemAcoes,
} from "./alvos";
import { type Acao, Confirmacao, LEITURA_DESLIGADA } from "./Confirmacao";
import { pedirAtualizacao, pedirReanalise } from "./fonte";

const tokensDeIa = (n: number) =>
  n === 0
    ? "Tokens de IA: nenhum"
    : `Tokens de IA: até ${n.toLocaleString("pt-BR")}`;

const atualizacao: Omit<Acao, "alvos"> = {
  titulo: "Atualizar uma investigação",
  pergunta: "Qual investigação?",
  confirmar: "Confirmar atualização",
  propor: (orcamento, alvo) => {
    const limites = limitesDeUma(orcamento);
    if (!limites) return null;
    return {
      numeros: limites,
      detalhes: (
        <>
          <p>Usa a rede: busca as fontes de novo. Limites desta atualização:</p>
          <ul>
            <li>{`Ações: até ${limites.acoes.toLocaleString("pt-BR")}`}</li>
            <li>{`Dados: até ${dados(limites.bytes)}`}</li>
            <li>{tokensDeIa(limites.tokens)}</li>
          </ul>
        </>
      ),
      enviar: () => pedirAtualizacao(alvo.prospeccao, alvo.chave, limites),
    };
  },
};

const reanalise: Omit<Acao, "alvos"> = {
  titulo: "Reanalisar uma prospecção",
  pergunta: "Qual prospecção?",
  confirmar: "Confirmar reanálise",
  propor: ({ sugestao, candidatos }, alvo) => {
    if (!sugestao || !candidatos) return null;
    const { tokens } = sugestao;
    const empresas = plural(candidatos, "empresa", "empresas");
    const alcance = candidatos === 1 ? empresas : `${empresas}, não só esta`;
    return {
      numeros: { tokens, candidatos },
      detalhes: (
        <>
          <p>{`Vale para a prospecção inteira: ${alcance}. Não usa a rede.`}</p>
          <ul>
            <li>{tokensDeIa(tokens)}</li>
          </ul>
        </>
      ),
      enviar: () => pedirReanalise(alvo.prospeccao, tokens),
    };
  },
};

/** A caixa da confirmação: se ela sair da tela com o foco dentro, ele volta ao botão. */
function Painel({
  botao,
  children,
}: {
  botao: RefObject<HTMLButtonElement | null>;
  children: ReactNode;
}) {
  const caixa = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const no = caixa.current;
    // A limpeza roda antes de o nó sair: quem já levou o foco para fora fica onde está.
    return () => {
      if (no?.contains(document.activeElement)) botao.current?.focus();
    };
  }, [botao]);
  return <div ref={caixa}>{children}</div>;
}

/** O botão da ação e, aberta, a confirmação dela logo abaixo. */
function Botao({
  nome,
  texto,
  impedimento,
  motivoComum,
  children,
}: {
  nome: string;
  texto: string;
  /** Só desta ação. */
  impedimento: string | null;
  /** O id do motivo que vale para as duas, quando há. */
  motivoComum: string | null;
  children: (fechar: () => void) => ReactNode;
}) {
  const [aberta, setAberta] = useState(false);
  const botao = useRef<HTMLButtonElement>(null);
  const id = useId();
  const parada = impedimento !== null || motivoComum !== null;
  const fechar = () => {
    botao.current?.focus();
    setAberta(false);
  };
  // Sem a ação, a confirmação fecha de vez: não reabre sozinha se ela voltar (issue 537).
  useEffect(() => {
    if (parada) setAberta(false);
  }, [parada]);
  return (
    <>
      <div className="emp-acoes">
        <button
          ref={botao}
          type="button"
          className="btn"
          aria-disabled={parada || undefined}
          aria-expanded={aberta && !parada}
          aria-describedby={motivoComum ? `${id} ${motivoComum}` : id}
          onKeyDown={semRepeticao}
          onClick={() => !parada && setAberta(true)}
        >
          {nome}
        </button>
        <span id={id}>{impedimento ? `${texto} ${impedimento}` : texto}</span>
      </div>
      {aberta && !parada && <Painel botao={botao}>{children(fechar)}</Painel>}
    </>
  );
}

export function Acoes({
  dossie,
  leitura,
  reler,
}: {
  dossie: Dossie;
  /** A leitura de sites da instalação; nulo quando não se sabe. */
  leitura: boolean | null;
  reler: () => void;
}) {
  const idDoMotivo = useId();
  const paraAtualizar = alvosDaAtualizacao(dossie.investigacoes);
  const paraReanalisar = alvosDaReanalise(dossie.investigacoes);
  if (paraReanalisar.length === 0)
    return <p className="muted">{motivoSemAcoes(dossie)}</p>;
  const motivoComum = leitura === false ? idDoMotivo : null;
  const painel =
    (acao: Acao) =>
    // A releitura do dossiê fecha a confirmação: o foco volta para o botão dela.
    (fechar: () => void) => (
      <Confirmacao
        acao={acao}
        aoFechar={fechar}
        aoRecarregar={() => {
          reler();
          fechar();
        }}
      />
    );
  return (
    <>
      <Botao
        nome="Atualizar"
        texto="Busca as fontes de novo: usa a rede."
        impedimento={
          paraAtualizar.length === 0
            ? "Nenhuma investigação desta empresa pode ser atualizada."
            : null
        }
        motivoComum={motivoComum}
      >
        {painel({ ...atualizacao, alvos: paraAtualizar })}
      </Botao>
      <Botao
        nome="Reanalisar"
        texto="Refaz a análise só com o que já está guardado: não usa a rede."
        impedimento={null}
        motivoComum={motivoComum}
      >
        {painel({ ...reanalise, alvos: paraReanalisar })}
      </Botao>
      {motivoComum && (
        <p id={idDoMotivo} className="muted">
          {LEITURA_DESLIGADA}
        </p>
      )}
    </>
  );
}
