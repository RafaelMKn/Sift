import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { AvisoDeErro, BarraDeAtualizacao } from "../execucoes/Avisos";
import { useMonitor } from "../execucoes/contexto";
import { useCarregar } from "../hooks";
import { CriarDaProspeccao } from "../listas/CriarDaProspeccao";
import { useProspeccao } from "../prospeccao/contexto";
import { AcompanharInvestigacao } from "../prospeccao/investigacao/Acompanhar";
import { ConfirmarInvestigacao } from "../prospeccao/investigacao/Confirmar";
import {
  type BaseDaInvestigacao,
  type EmpresaEscolhida,
  lerBase,
} from "../prospeccao/investigacao/empresas";
import { ErroDaInvestigacao } from "../prospeccao/investigacao/erros";
import type { PropostaDeLimite } from "../prospeccao/investigacao/formulario";
import type {
  InvestigacaoListada,
  OrcamentoDaProspeccao,
  PedidoDeInicio,
} from "../prospeccao/investigacao/tipos";
import {
  type ListaDeInvestigacoes,
  type SituacaoLida,
  useInvestigacoes,
} from "../prospeccao/investigacao/useInvestigacoes";
import "./Execucoes.css";
import "./Prospectar.css";
import "./Investigacao.css";

/** O limite já existe para o servidor, ou para alguma empresa se as leituras se cruzaram. */
const temLimite = ({ orcamento, itens }: SituacaoLida) =>
  orcamento.confirmado !== null ||
  itens.some((i) => i.investigacao.orcamento !== null);

/** Falta confirmar: não há limite e alguma empresa está na fila. */
const precisaConfirmar = (lida: SituacaoLida) =>
  !temLimite(lida) && lida.itens.some((i) => i.estado === "na_fila");

/** As empresas que ainda esperam para começar; as que a lista não trouxe continuam. */
function porComecar(
  empresas: readonly EmpresaEscolhida[],
  itens: readonly InvestigacaoListada[],
): EmpresaEscolhida[] {
  const estados = new Map(
    itens.map((i) => [i.investigation_run_id, i.estado] as const),
  );
  return empresas.filter(({ investigation_run_id: run }) => {
    const estado = run === null ? undefined : estados.get(run);
    return estado === undefined || estado === "na_fila";
  });
}

type ResultadoDaConfirmacao = "nova" | "repetida" | "repetida_com_sites";

const AVISO_DA_CONFIRMACAO: Record<ResultadoDaConfirmacao, string> = {
  nova: "Limite confirmado. As empresas com site entram na fila.",
  repetida:
    "Este limite já estava confirmado. Nenhuma investigação nova foi criada.",
  repetida_com_sites:
    "Este limite já estava confirmado. Os sites novos foram salvos.",
};

/** O que dizer quando a confirmação fechou sem a resposta de um pedido daqui (L-110). */
function avisoDeFora(limite: boolean, tentou: boolean): string {
  const oQueMudou = limite
    ? "O limite desta prospecção já está confirmado"
    : "A situação das empresas mudou";
  return tentou
    ? `${oQueMudou}, e a confirmação foi fechada. Confira os números abaixo.`
    : `${oQueMudou}, e a confirmação foi fechada. Nada foi enviado desta tela.`;
}

/** O pedido trouxe o site de uma empresa que já saiu da fila. */
const jaComecou = (erro: unknown) =>
  erro instanceof ErroDaInvestigacao &&
  erro.codigo === "investigacao_ja_iniciada";

/** Confirmar ou acompanhar: a lista decide, e o pedido desta tela tem a última palavra. */
function useConfirmacao(
  id: string,
  { dados: lida, recarregar, recarregarTudo }: ListaDeInvestigacoes,
) {
  const { investigacao: fonte } = useProspeccao();
  const [confirmacao, setConfirmacao] = useState<ResultadoDaConfirmacao | null>(
    null,
  );
  const [enviando, setEnviando] = useState(false);
  const [abriu, setAbriu] = useState(false);
  const tentou = useRef(false);
  const aberta =
    confirmacao === null &&
    (enviando || (lida !== null && precisaConfirmar(lida)));
  useEffect(() => {
    if (aberta) setAbriu(true);
  }, [aberta]);

  let aviso: string | null = null;
  if (confirmacao !== null) aviso = AVISO_DA_CONFIRMACAO[confirmacao];
  else if (abriu && !aberta && lida !== null)
    aviso = avisoDeFora(temLimite(lida), tentou.current);

  return {
    aberta,
    aviso,
    async confirmar(pedido: PedidoDeInicio) {
      tentou.current = true;
      setEnviando(true);
      let reler = recarregar;
      try {
        const { criada, sites_gravados } = await fonte.iniciar(id, pedido);
        const repetida = sites_gravados ? "repetida_com_sites" : "repetida";
        setConfirmacao(criada ? "nova" : repetida);
      } catch (erro) {
        // A empresa pode estar numa página que a tela não leu; sem achá-la, a recusa se repete.
        if (jaComecou(erro)) reler = recarregarTudo;
        throw erro;
      } finally {
        setEnviando(false);
        reler();
      }
    },
  };
}

/** A sugestão do servidor, ou nada: sem ela não há número para a pessoa aprovar. */
const proporLimite = (
  { candidatos, sugestao, ia_com_limite }: OrcamentoDaProspeccao,
  escolhidas: number,
): PropostaDeLimite | null =>
  sugestao && { candidatos: candidatos || escolhidas, sugestao, ia_com_limite };

function Confirmacao({
  empresas,
  lida: { itens, orcamento },
  falhou,
  enviar,
  aoTentarDeNovo,
}: {
  empresas: readonly EmpresaEscolhida[];
  lida: SituacaoLida;
  falhou: boolean;
  enviar: (pedido: PedidoDeInicio) => Promise<void>;
  aoTentarDeNovo: () => void;
}) {
  // A última proposta mantém os campos montados. Só a leitura atual autoriza a revisão.
  const [ultima, guardar] = useState<PropostaDeLimite | null>(null);
  const atual = falhou ? null : proporLimite(orcamento, empresas.length);
  if (atual && atual.sugestao !== ultima?.sugestao) guardar(atual);
  const proposta = atual ?? ultima;
  return (
    <>
      {!falhou && !atual && (
        <AvisoDeErro
          titulo="Não foi possível carregar o limite sugerido."
          detalhe="O servidor não informou o limite, e sem ele não dá para confirmar."
          aoTentarDeNovo={aoTentarDeNovo}
        />
      )}
      {proposta && (
        <ConfirmarInvestigacao
          empresas={porComecar(empresas, itens)}
          proposta={proposta}
          atual={atual !== null}
          leituraAtiva={orcamento.leitura_ativa}
          enviar={enviar}
        />
      )}
    </>
  );
}

function Empresas({
  id,
  empresas,
}: {
  id: string;
  empresas: readonly EmpresaEscolhida[];
}) {
  const { investigacao: fonte } = useProspeccao();
  const { intervaloPadraoMs } = useMonitor();
  const [intervalo, setIntervalo] = useState(intervaloPadraoMs);
  const lista = useInvestigacoes(fonte, id, intervalo);
  const lida = lista.dados;
  const { aberta, aviso, confirmar } = useConfirmacao(id, lista);
  const mensagem = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (aviso) mensagem.current?.focus();
  }, [aviso]);

  return (
    <>
      {aviso && (
        <p ref={mensagem} tabIndex={-1} role="status" className="exec-aviso">
          {aviso}
        </p>
      )}
      {lista.erro && (
        <AvisoDeErro
          titulo={
            lida
              ? "Não foi possível atualizar a situação das empresas."
              : "Não foi possível carregar a situação das empresas."
          }
          detalhe={`${lista.erro}${lida ? " Mostrando a última situação carregada." : ""}`}
          aoTentarDeNovo={lista.recarregar}
        />
      )}
      {!lida && !lista.erro && (
        <p role="status" className="muted">
          Carregando a situação das empresas…
        </p>
      )}
      {lida && aberta && (
        <Confirmacao
          empresas={empresas}
          lida={lida}
          falhou={lista.erro !== null}
          enviar={confirmar}
          aoTentarDeNovo={lista.recarregar}
        />
      )}
      {lida && !aberta && (
        <>
          <BarraDeAtualizacao
            intervaloMs={intervalo}
            aoMudarIntervalo={setIntervalo}
            atualizadoEm={lista.atualizadoEm}
            aoAtualizar={lista.recarregar}
          />
          {lida.itens.length === 0 ? (
            <div className="empty-state">
              <h2>Nenhuma empresa na lista</h2>
              <p>
                O servidor ainda não mostrou as investigações desta prospecção.
                Atualize mais tarde.
              </p>
            </div>
          ) : (
            <AcompanharInvestigacao
              prospeccaoId={id}
              lista={lista}
              empresas={empresas}
              enviar={(pedido) => fonte.iniciar(id, pedido)}
            />
          )}
        </>
      )}
    </>
  );
}

function Corpo({ id, base }: { id: string; base: BaseDaInvestigacao }) {
  if (base.empresas.length > 0)
    return (
      <>
        <Empresas id={id} empresas={base.empresas} />
        <CriarDaProspeccao prospeccaoId={id} />
      </>
    );
  return (
    <div className="empty-state">
      <h2>Nenhuma empresa escolhida</h2>
      <p>Escolha as empresas da prospecção antes de começar a investigação.</p>
      <Link className="btn" to="/prospectar">
        Ir para Prospectar
      </Link>
    </div>
  );
}

function Tela({ id }: { id: string }) {
  const { fonte } = useProspeccao();
  const base = useCarregar(() => lerBase(fonte, id), [fonte, id]);
  const titulo = useRef<HTMLHeadingElement>(null);
  useEffect(() => titulo.current?.focus(), []);
  return (
    <div className="page prospectar execucoes investigacao">
      <header className="page-head">
        <div>
          <h1 ref={titulo} tabIndex={-1}>
            Investigação das empresas
          </h1>
          <p>
            Confira os sites e o limite de gasto para a busca do CNPJ de cada
            empresa.
          </p>
        </div>
      </header>
      {base.erro && (
        <AvisoDeErro
          titulo="Não foi possível carregar as empresas escolhidas."
          detalhe={base.erro}
          aoTentarDeNovo={base.recarregar}
        />
      )}
      {base.carregando && !base.dados && (
        <p role="status" className="muted">
          Carregando as empresas escolhidas…
        </p>
      )}
      {base.dados && <Corpo id={id} base={base.dados} />}
    </div>
  );
}

/**
 * Confirmar o limite e os sites e acompanhar cada empresa (#357).
 */
export default function Investigacao() {
  const { id = "" } = useParams();
  return <Tela key={id} id={id} />;
}
