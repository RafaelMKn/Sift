// Quantas vendas ganhas e perdidas atendem a cada critério, para a oferta escolhida.
import { Falhou } from "./Avisos";
import { CriterioEmPalavras } from "./CriterioEmPalavras";
import { contar, nomeDaOferta, numero } from "./frases";
import type { Contagem, CriterioContado, Proposta } from "./historico";

function Linha({ nome, contagem }: { nome: string; contagem: Contagem }) {
  return (
    <tr>
      <th scope="row">{nome}</th>
      <td className="num">{numero(contagem.presentes)}</td>
      <td className="num">{numero(contagem.ausentes)}</td>
      <td className="num">{numero(contagem.sem_dado)}</td>
    </tr>
  );
}

function Tabela({ contagens }: { contagens: CriterioContado[] }) {
  return (
    <table className="est-tabela est-por-criterio">
      <caption className="sr-only">Vendas por critério</caption>
      <thead>
        <tr>
          <th scope="col">Resultado</th>
          <th scope="col">Atende</th>
          <th scope="col">Não atende</th>
          <th scope="col">Sem dado</th>
        </tr>
      </thead>
      {contagens.map((c) => (
        <tbody key={c.criterio}>
          <tr>
            <th colSpan={4} scope="rowgroup">
              <CriterioEmPalavras criterio={c.criterio} />{" "}
              {c.aviso && <span className="tag warn">insuficiente</span>}
            </th>
          </tr>
          <Linha nome="Ganhos" contagem={c.ganhos} />
          <Linha nome="Perdidos" contagem={c.perdidos} />
        </tbody>
      ))}
    </table>
  );
}

function Corpo({ dados, minimo }: { dados: Proposta; minimo: number }) {
  return (
    <>
      <p>
        {contar(dados.ganhos, "ganho", "ganhos")} e{" "}
        {contar(dados.perdidos, "perdido", "perdidos")}.
      </p>
      {dados.aviso && (
        <p>
          <span className="tag warn">amostra insuficiente</span> Há poucas
          vendas para tirar conclusões. O mínimo é {numero(minimo)}.
        </p>
      )}
      {dados.contagens.length === 0 ? (
        <p>Não há critérios para contar nas empresas deste histórico.</p>
      ) : (
        <Tabela contagens={dados.contagens} />
      )}
      {dados.candidatos_omitidos > 0 && (
        <p className="muted">
          Mais{" "}
          {contar(
            dados.candidatos_omitidos,
            "critério possível ficou",
            "critérios possíveis ficaram",
          )}{" "}
          de fora.
        </p>
      )}
    </>
  );
}

interface Props {
  oferta: string | null;
  /** `null` enquanto a leitura não chega. */
  dados: Proposta | null;
  erro: string | null;
  tentar: () => void;
  minimo: number;
}

export function Contagens({ oferta, dados, erro, tentar, minimo }: Props) {
  return (
    <section className="card est-bloco" aria-labelledby="est-contagens">
      <h2 id="est-contagens">Contagens</h2>
      <p className="muted">
        Quantas vendas ganhas e perdidas atendem a cada critério. Oferta:{" "}
        {nomeDaOferta(oferta)}.
      </p>
      {erro && <Falhou erro={erro} tentar={tentar} />}
      {!dados && !erro && <p role="status">Contando…</p>}
      {dados && <Corpo dados={dados} minimo={minimo} />}
    </section>
  );
}
