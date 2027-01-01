import type { ReactNode } from "react";
import type { FitProduto, LinhaFit, Produto } from "../../api";
import { EstadoTag, Nota } from "./Celula";
import { CriteriosDaOferta } from "./Criterios";
import { contaDoRegistro } from "./conta";
import {
  criteriosDaOferta,
  descreverCelula,
  leadsDoProduto,
  nomeLoja,
  produtosDoLead,
  resumoPerfil,
} from "./escala";

type Abrir = (linha: LinhaFit, produto: Produto) => void;

/** Resumo do sinal que fundamentou a nota: critério alcançado ou primeira evidência. */
function sinal(c: FitProduto | null): string | null {
  if (!c) return null;
  // Com resultado por critério, a conta já resume os critérios.
  const alcancado = c.criterios?.length ? null : c.criterio_alcancado;
  return alcancado || c.evidencias?.[0]?.trecho || c.o_que_falta || null;
}

function Item({
  nota,
  titulo,
  sub,
  celula,
  aoAbrir,
  rotulo,
}: {
  nota?: number;
  titulo: string;
  sub: string;
  celula: FitProduto | null;
  aoAbrir: () => void;
  rotulo: string;
}) {
  const s = sinal(celula);
  const conta = celula && contaDoRegistro(celula);
  return (
    <li>
      <button
        type="button"
        className="fit-item"
        onClick={aoAbrir}
        aria-label={`${rotulo}. Ver justificativa`}
      >
        {nota !== undefined && (
          <span className="fit-pos num muted" aria-hidden="true">
            {nota}
          </span>
        )}
        <Nota celula={celula} />
        <span className="fit-item-txt">
          <b>{titulo}</b>
          <small className="muted">{sub}</small>
          {conta && <small>{conta}</small>}
          {s && <span className="fit-sinal">{s}</span>}
        </span>
        <EstadoTag celula={celula} />
      </button>
    </li>
  );
}

export function LeadsPorProduto({
  produto,
  linhas,
  aoAbrir,
}: {
  produto: Produto;
  linhas: LinhaFit[];
  aoAbrir: Abrir;
}) {
  const { ranking, aParte } = leadsDoProduto(linhas, produto.nome);
  return (
    <div className="fit-rank">
      <section className="card fit-rank-col">
        <header>
          <h2>{produto.nome}</h2>
          <p className="muted">{produto.descricao}</p>
          <CriteriosDaOferta criterios={criteriosDaOferta(produto)} />
        </header>
        <h3>
          Ranking <span className="muted num">({ranking.length})</span>
        </h3>
        <p className="muted fit-regra">
          Nota decrescente; empate pelo id da planilha.
        </p>
        {ranking.length ? (
          <ol className="fit-lista">
            {ranking.map(({ linha, celula }, i) => (
              <Item
                key={linha.id}
                nota={i + 1}
                titulo={nomeLoja(linha)}
                celula={celula}
                sub={`id ${linha.id} · ${resumoPerfil(linha)}`}
                rotulo={`${i + 1}º ${nomeLoja(linha)}, ${descreverCelula(celula)}`}
                aoAbrir={() => aoAbrir(linha, produto)}
              />
            ))}
          </ol>
        ) : (
          <p className="fit-vazio muted">
            Nenhum lead pontuado para este produto com esses filtros.
          </p>
        )}
      </section>
      <BloqueiosPendencias quantos={aParte.length}>
        {aParte.map(({ linha, celula }) => (
          <Item
            key={linha.id}
            titulo={nomeLoja(linha)}
            celula={celula}
            sub={`id ${linha.id} · ${resumoPerfil(linha)}`}
            rotulo={`${nomeLoja(linha)}, ${descreverCelula(celula)}`}
            aoAbrir={() => aoAbrir(linha, produto)}
          />
        ))}
      </BloqueiosPendencias>
    </div>
  );
}

export function ProdutosPorLead({
  linha,
  produtos,
  aoAbrir,
}: {
  linha: LinhaFit;
  produtos: Produto[];
  aoAbrir: Abrir;
}) {
  const porNome = new Map(produtos.map((p) => [p.nome, p]));
  const { ranking, aParte } = produtosDoLead(
    linha,
    produtos.map((p) => p.nome),
  );
  return (
    <div className="fit-rank">
      <section className="card fit-rank-col">
        <header>
          <h2>{nomeLoja(linha)}</h2>
          <p className="muted">
            id {linha.id} · {resumoPerfil(linha)} ·{" "}
            <span className="mono">{linha.url_bruta}</span>
          </p>
        </header>
        <h3>
          Produtos recomendados{" "}
          <span className="muted num">({ranking.length})</span>
        </h3>
        <p className="muted fit-regra">
          Nota decrescente; empate pelo nome do produto.
        </p>
        {ranking.length ? (
          <ol className="fit-lista">
            {ranking.map(({ produto, celula }, i) => (
              <Item
                key={produto}
                nota={i + 1}
                titulo={produto}
                celula={celula}
                // biome-ignore lint/style/noNonNullAssertion: produto vem das mesmas linhas usadas para montar porNome
                sub={porNome.get(produto)!.categoria}
                rotulo={`${i + 1}º ${produto}, ${descreverCelula(celula)}`}
                // biome-ignore lint/style/noNonNullAssertion: produto vem das mesmas linhas usadas para montar porNome
                aoAbrir={() => aoAbrir(linha, porNome.get(produto)!)}
              />
            ))}
          </ol>
        ) : (
          <p className="fit-vazio muted">
            Nenhum produto pontuado para este lead.
          </p>
        )}
      </section>
      <BloqueiosPendencias quantos={aParte.length}>
        {aParte.map(({ produto, celula }) => (
          <Item
            key={produto}
            titulo={produto}
            celula={celula}
            // biome-ignore lint/style/noNonNullAssertion: produto vem das mesmas linhas usadas para montar porNome
            sub={porNome.get(produto)!.categoria}
            rotulo={`${produto}, ${descreverCelula(celula)}`}
            // biome-ignore lint/style/noNonNullAssertion: produto vem das mesmas linhas usadas para montar porNome
            aoAbrir={() => aoAbrir(linha, porNome.get(produto)!)}
          />
        ))}
      </BloqueiosPendencias>
    </div>
  );
}

function BloqueiosPendencias({
  quantos,
  children,
}: {
  quantos: number;
  children: ReactNode;
}) {
  return (
    <aside
      className="card fit-rank-col fit-aparte"
      aria-labelledby="fit-pendencias-titulo"
    >
      <h3 id="fit-pendencias-titulo">
        Bloqueios e pendências <span className="muted num">({quantos})</span>
      </h3>
      <p className="muted fit-regra">
        Proibidos, em revisão humana ou sem dados. Ficam fora do ranking.
      </p>
      {quantos ? (
        <ul className="fit-lista">{children}</ul>
      ) : (
        <p className="fit-vazio muted">Nada à parte.</p>
      )}
    </aside>
  );
}
