// A proposta de cliente ideal feita pela IA: pedir com confirmação, ler e levar ao formulário.
import { type ReactNode, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { AlertaComFoco } from "./Avisos";
import { Confirmacao } from "./Confirmacao";
import { CriterioEmPalavras } from "./CriterioEmPalavras";
import { fraseDoCriterio } from "./criterios";
import type { Criterios, ErroDaEstrategia } from "./fonte";
import { comAsPalavras, contar, motivoSemProposta, numero } from "./frases";
import {
  type Contagem,
  type CriterioProposto,
  type Proposta as Dados,
  type EmpresaDaAmostra,
  type Papel,
  type PropostaFeita,
  type PropostaPedida,
  pedirProposta,
} from "./historico";
import { Lista } from "./Previa";
import { Comparacao } from "./TesteNoHistorico";
import { useEnvio } from "./useEnvio";
import type { Vendas } from "./useHistorico";

/** Recusas que dizem que a tela ficou velha: o histórico é lido de novo. */
const TELA_VELHA = new Set([
  "historico_mudou",
  "historico_inexistente",
  "oferta_inexistente",
]);

const PAPEIS: [Papel | null, string][] = [
  ["obrigatorio", "Obrigatórios"],
  ["impeditivo", "Impeditivos"],
  ["opcional", "Opcionais"],
  [null, "Sem apoio suficiente"],
];

export type UsarNoFormulario = (
  criterios: Criterios,
  origem: HTMLButtonElement,
) => void;

type PorLinha = Map<number, EmpresaDaAmostra>;

const quantos = ({ presentes, ausentes, sem_dado }: Contagem) =>
  `${contar(presentes, "atende", "atendem")}, ${contar(ausentes, "não atende", "não atendem")}, ${numero(sem_dado)} sem dado`;

function empresaDaLinha(linha: number, empresa?: EmpresaDaAmostra): ReactNode {
  if (!empresa) return `Linha ${linha}`;
  const texto = `Linha ${linha}: ${empresa.referencia}`;
  // Só a empresa que está na base tem página.
  return empresa.company_id ? (
    <Link to={`/empresas/${encodeURIComponent(empresa.company_id)}`}>
      {texto}
    </Link>
  ) : (
    texto
  );
}

function Criterio({
  criterio: c,
  porLinha,
}: {
  criterio: CriterioProposto;
  porLinha: PorLinha;
}) {
  const [aberto, setAberto] = useState(false);
  const empresas = (nome: string, linhas: number[]) => (
    <Lista
      nome={nome}
      itens={linhas.map((l) => [String(l), empresaDaLinha(l, porLinha.get(l))])}
    />
  );
  return (
    <li>
      <p>
        <CriterioEmPalavras criterio={c.criterio} />{" "}
        {c.aviso && <span className="tag warn">insuficiente</span>}
      </p>
      {c.justificativa && <p>{c.justificativa}</p>}
      <p className="muted">
        Ganhos: {quantos(c.ganhos)}. Perdidos: {quantos(c.perdidos)}.
      </p>
      <button
        className="btn ghost sm"
        type="button"
        aria-expanded={aberto}
        aria-label={`Empresas que atendem ao critério ${fraseDoCriterio(c.criterio) ?? c.criterio}`}
        onClick={() => setAberto(!aberto)}
      >
        Empresas que atendem
      </button>
      {aberto && (
        <>
          {empresas("Ganhos que atendem", c.ganhos.linhas)}
          {empresas("Perdidos que atendem", c.perdidos.linhas)}
        </>
      )}
    </li>
  );
}

function PropostaDaIa({
  proposta,
  empresas,
  aoUsar,
}: {
  proposta: PropostaFeita;
  empresas: EmpresaDaAmostra[];
  aoUsar: UsarNoFormulario;
}) {
  const porLinha: PorLinha = new Map(empresas.map((e) => [e.linha, e]));
  const doPapel = (papel: Papel | null) =>
    proposta.criterios.filter((c) => c.papel === papel);
  const nomes = (papel: Papel) => doPapel(papel).map((c) => c.criterio);
  const temPapel = proposta.criterios.some((c) => c.papel !== null);
  return (
    <>
      <p className="muted">
        Proposta de {new Date(proposta.criado_em).toLocaleString("pt-BR")},
        feita pela IA ({proposta.modelo}), com as regras{" "}
        {proposta.parametros_versao}.
      </p>
      {PAPEIS.map(([papel, titulo]) => {
        const criterios = doPapel(papel);
        return criterios.length === 0 ? null : (
          <div key={titulo} className="est-grupo">
            <h3>{titulo}</h3>
            <ul className="est-propostos">
              {criterios.map((c) => (
                <Criterio key={c.criterio} criterio={c} porLinha={porLinha} />
              ))}
            </ul>
          </div>
        );
      })}
      {temPapel && (
        <>
          <div className="est-grupo">
            <h3>Com as regras juntas</h3>
            <p className="muted">
              Quantos passam quando os obrigatórios e os impeditivos valem ao
              mesmo tempo.
            </p>
            <Comparacao
              legenda="Teste da proposta no histórico"
              teste={proposta.teste}
            />
          </div>
          <div className="est-acoes">
            <button
              className="btn"
              type="button"
              onClick={(e) =>
                aoUsar(
                  {
                    obrigatorios: nomes("obrigatorio"),
                    impeditivos: nomes("impeditivo"),
                    opcionais: nomes("opcional"),
                  },
                  e.currentTarget,
                )
              }
            >
              Usar no formulário
            </button>
          </div>
        </>
      )}
    </>
  );
}

interface Props {
  vendas: Vendas;
  dados: Dados;
  receber: (proposta: PropostaPedida) => void;
  /** Lê de novo o histórico e as contagens. */
  reler: () => void;
  aoUsar: UsarNoFormulario;
}

export function CartaoDaProposta(props: Props) {
  const { vendas, dados } = props;
  const { enviar, enviando, erro, setErro } = useEnvio();
  const [confirmando, setConfirmando] = useState(false);
  const [aviso, setAviso] = useState("");
  const botao = useRef<HTMLButtonElement>(null);
  const situacao = useRef<HTMLParagraphElement>(null);

  const pedir = () =>
    enviar(async () => {
      setAviso("Consultando a IA…");
      try {
        const resposta = await comAsPalavras(
          pedirProposta(vendas.oferta, dados.limite_de_tokens),
        );
        props.receber(resposta);
        const { codigo } = resposta.tentativa;
        setAviso(
          codigo === "proposta"
            ? "Proposta pronta. O cliente ideal não mudou: confira e use no formulário."
            : motivoSemProposta(codigo, resposta.ultima !== null),
        );
        situacao.current?.focus();
      } catch (e) {
        setAviso("");
        const { codigo, message } = e as ErroDaEstrategia;
        if (!TELA_VELHA.has(codigo)) throw e;
        vendas.anunciar(message);
        props.reler();
      } finally {
        setConfirmando(false);
      }
    });

  return (
    <section className="card est-bloco" aria-labelledby="est-proposta">
      <h2 id="est-proposta">Proposta</h2>
      {dados.ia_configurada ? (
        <>
          <p className="muted">
            A IA sugere critérios a partir das contagens; o cliente ideal só
            muda quando você salva e ativa. Limite de uso da IA por pedido:{" "}
            {numero(dados.limite_de_tokens)} tokens.
          </p>
          <div className="est-acoes">
            <button
              ref={botao}
              className="btn"
              type="button"
              aria-expanded={confirmando}
              aria-disabled={enviando}
              onClick={() => {
                if (enviando) return;
                setErro(null);
                setAviso("");
                setConfirmando(true);
              }}
            >
              Pedir proposta à IA
            </button>
          </div>
        </>
      ) : (
        <p>
          A IA não está configurada: as contagens continuam valendo.{" "}
          <Link to="/config">Configurar o provedor de IA</Link>
        </p>
      )}
      {confirmando && (
        <Confirmacao
          titulo="Pedir uma proposta à IA?"
          texto={`A IA recebe só o tamanho dos grupos, os critérios e as contagens, sem dados das empresas. Limite de uso da IA: ${numero(dados.limite_de_tokens)} tokens, somando as tentativas do pedido.`}
          confirmar="Pedir proposta"
          enviando={enviando}
          semNome
          aoConfirmar={pedir}
          aoCancelar={() => {
            setConfirmando(false);
            botao.current?.focus();
          }}
        />
      )}
      <p ref={situacao} tabIndex={-1} role="status">
        {aviso}
      </p>
      {erro && <AlertaComFoco texto={erro} />}
      {dados.ultima && (
        <PropostaDaIa
          proposta={dados.ultima}
          empresas={dados.empresas}
          aoUsar={props.aoUsar}
        />
      )}
    </section>
  );
}
