// O que uma versão do cliente ideal faria com as vendas do histórico (issue 333).
import { useState } from "react";
import { comAsPalavras, contar, motivoSemPosicao, numero } from "./frases";
import {
  type GrupoNoTeste,
  type TesteNoHistorico,
  testarVersao,
} from "./historico";
import { useEnvio } from "./useEnvio";

type Campo = keyof GrupoNoTeste;

function campos(t: TesteNoHistorico): [Campo, string][] {
  const todos: [Campo, string][] = [
    ["total", "Total"],
    ["passam", "Passam"],
    ["barrados", "Barrados"],
    ["sem_dado", "Sem dado"],
  ];
  if (!t.ranking) return todos;
  return [
    ...todos,
    ["com_posicao", "Com posição na fila"],
    ["no_topo", `No topo (${numero(t.topo)} primeiros)`],
  ];
}

const celula = (n: number | null) => (n === null ? "não calculado" : numero(n));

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
      <table className="est-tabela">
        <caption className="sr-only">
          Teste da versão {t.icp_versao} no histórico
        </caption>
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
          {campos(t).map(([campo, nome]) => (
            <tr key={campo}>
              <th scope="row">{nome}</th>
              <td className="num">{celula(t.ganhos[campo])}</td>
              <td className="num">{celula(t.perdidos[campo])}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {!t.ranking && <p>{motivoSemPosicao(t.motivo_sem_ranking)}</p>}
      <p>
        Amostra: {contar(t.ganhos.total + t.perdidos.total, "venda", "vendas")}.{" "}
        {t.aviso && <span className="tag warn">amostra insuficiente</span>}
      </p>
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
