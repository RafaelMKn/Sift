// O que uma versão do cliente ideal faria com as vendas do histórico (issue 333).
import { type ReactNode, useState } from "react";
import { comAsPalavras, contar, motivoSemPosicao, numero } from "./frases";
import {
  type RegrasNoHistorico,
  type TesteNoHistorico,
  testarVersao,
} from "./historico";
import { useEnvio } from "./useEnvio";

type Linha = [nome: string, ganhos: number | null, perdidos: number | null];

const linhasDosGrupos = ({
  ganhos: g,
  perdidos: p,
}: RegrasNoHistorico): Linha[] => [
  ["Total", g.total, p.total],
  ["Passam", g.passam, p.passam],
  ["Barrados", g.barrados, p.barrados],
  ["Sem dado", g.sem_dado, p.sem_dado],
];

function linhasDaFila(t: TesteNoHistorico): Linha[] {
  if (!t.ranking) return [];
  const topo = `No topo (${numero(t.topo)} primeiros)`;
  return [
    ["Com posição na fila", t.ganhos.com_posicao, t.perdidos.com_posicao],
    [topo, t.ganhos.no_topo, t.perdidos.no_topo],
  ];
}

const celula = (n: number | null) => (n === null ? "não calculado" : numero(n));

/** Quantos ganhos e perdidos passam pelas regras juntas, e o que a comparação não permite dizer. */
export function Comparacao({
  legenda,
  teste,
  fila = [],
  children,
}: {
  legenda: string;
  teste: RegrasNoHistorico;
  /** Linhas da posição na fila, depois das dos grupos. */
  fila?: Linha[];
  /** Vem entre a tabela e a amostra. */
  children?: ReactNode;
}) {
  const { aviso, ganhos, perdidos } = teste;
  const vazio = ganhos.total ? "perdido" : "ganho";
  return (
    <>
      <table className="est-tabela">
        <caption className="sr-only">{legenda}</caption>
        <thead>
          <tr>
            <th scope="col">
              <span className="sr-only">Situação</span>
            </th>
            <th scope="col">Ganhos</th>
            <th scope="col">Perdidos</th>
          </tr>
        </thead>
        <tbody>
          {[...linhasDosGrupos(teste), ...fila].map(([nome, g, p]) => (
            <tr key={nome}>
              <th scope="row">{nome}</th>
              <td className="num">{celula(g)}</td>
              <td className="num">{celula(p)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {children}
      <p>
        Amostra: {contar(ganhos.total + perdidos.total, "venda", "vendas")} (
        {contar(ganhos.total, "ganho", "ganhos")} e{" "}
        {contar(perdidos.total, "perdido", "perdidos")}).{" "}
        {aviso && <span className="tag warn">amostra insuficiente</span>}
      </p>
      {!(ganhos.total && perdidos.total) && (
        <p>
          {ganhos.total || perdidos.total
            ? `Falta o outro grupo para comparar: não há nenhum ${vazio}.`
            : "Não há ganhos nem perdidos para comparar."}
        </p>
      )}
      {ganhos.total > 0 && ganhos.passam === 0 && (
        <p>
          <strong>Nenhum ganho passa com estas regras juntas.</strong>
        </p>
      )}
    </>
  );
}

/** As versões que entraram na conta, para o resultado poder ser refeito. */
function origem(t: TesteNoHistorico) {
  const cadastro =
    t.versao_catalogo === null
      ? "sem o cadastro público"
      : `o cadastro público ${t.versao_catalogo}`;
  const fila = t.ranking
    ? `a fila de ${new Date(t.ranking.criado_em).toLocaleString("pt-BR")} (pesos versão ${t.ranking.pesos_versao})`
    : "sem fila";
  return `Calculado com a versão ${t.icp_versao} do cliente ideal, as regras ${t.parametros_versao}, ${cadastro} e ${fila}.`;
}

function Resultado({ teste: t }: { teste: TesteNoHistorico }) {
  return (
    <>
      <Comparacao
        legenda={`Teste da versão ${t.icp_versao} no histórico`}
        teste={t}
        fila={linhasDaFila(t)}
      >
        {!t.ranking && <p>{motivoSemPosicao(t.motivo_sem_ranking)}</p>}
      </Comparacao>
      <p className="muted">{origem(t)}</p>
    </>
  );
}

export function TesteDaVersao({
  versao,
  oferta,
}: {
  versao: number;
  oferta: string | null;
}) {
  const { enviar, enviando, erro } = useEnvio();
  const [teste, setTeste] = useState<TesteNoHistorico | null>(null);
  const testar = () =>
    enviar(async () => {
      setTeste(null);
      setTeste(await comAsPalavras(testarVersao(versao, oferta)));
    });
  return (
    <div className="est-teste est-grupo">
      <div className="est-acoes">
        <button
          className="btn ghost sm"
          type="button"
          aria-label={`Testar no histórico a versão ${versao}`}
          aria-disabled={enviando}
          onClick={testar}
        >
          Testar no histórico
        </button>
      </div>
      <div aria-live="polite" className="est-grupo">
        {enviando && <p className="muted">Testando…</p>}
        {erro && <p className="est-erro">{erro}</p>}
        {teste && <Resultado teste={teste} />}
      </div>
    </div>
  );
}
