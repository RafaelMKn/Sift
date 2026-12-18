import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, type LinhaFit, type Produto, ROTULO_TIPO_NEGOCIO } from "../api";
import { useCarregar } from "../hooks";
import { Legenda } from "./fit/Celula";
import {
  nomeLoja,
  PORTES,
  type PorteFiltro,
  pontuada,
  porteDe,
  ROTULO_PORTE_FILTRO,
} from "./fit/escala";
import { GestaoPortfolio } from "./fit/GestaoPortfolio";
import { Matriz } from "./fit/Matriz";
import { PainelCelula, type Selecao } from "./fit/Painel";
import { AvisoFitSemNotas } from "./fit/Portfolio";
import { LeadsPorProduto, ProdutosPorLead } from "./fit/Rankings";
import "./Fit.css";

const TIPOS = Object.entries(ROTULO_TIPO_NEGOCIO);

type Visao = "matriz" | "produto" | "lead" | "portfolio";
const VISOES: [Visao, string][] = [
  ["matriz", "Matriz"],
  ["produto", "Leads por produto"],
  ["lead", "Produtos por lead"],
  ["portfolio", "Portfólio"],
];

export default function Fit() {
  const [params, setParams] = useSearchParams();
  const [revisao, setRevisao] = useState(0);
  const visao =
    VISOES.find(([v]) => v === params.get("visao"))?.[0] ?? "matriz";

  function definir(mudancas: Record<string, string | null>) {
    setParams(
      (p) => {
        const n = new URLSearchParams(p);
        for (const [k, v] of Object.entries(mudancas)) {
          if (v) n.set(k, v);
          else n.delete(k);
        }
        return n;
      },
      { replace: true },
    );
  }

  return (
    <div className="page fit">
      <div className="page-head">
        <div>
          <h1>Fit com portfólio</h1>
          <p className="muted">
            Ofertas do portfólio por lead e leads por oferta. Cada nota aponta o
            sinal observado que a sustenta.
          </p>
        </div>
        {/* biome-ignore lint/a11y/useSemanticElements: trocar por fieldset/section alteraria DOM e estilo; o role já expõe o grupo */}
        <div className="fit-visoes" role="group" aria-label="Visão">
          {VISOES.map(([v, t]) => (
            <button
              key={v}
              type="button"
              aria-pressed={visao === v}
              className={visao === v ? "on" : ""}
              onClick={() => definir({ visao: v === "matriz" ? null : v })}
            >
              {t}
            </button>
          ))}
        </div>
      </div>
      {/* Após uma gravação, descarta o snapshot e recarrega ambos os endpoints, mesmo na aba Portfólio. */}
      <ResultadosFit
        key={revisao}
        visao={visao}
        params={params}
        definir={definir}
      />
      <div hidden={visao !== "portfolio"}>
        <GestaoPortfolio aoSalvar={() => setRevisao((r) => r + 1)} />
      </div>
    </div>
  );
}

function ResultadosFit({
  visao,
  params,
  definir,
}: {
  visao: Visao;
  params: URLSearchParams;
  definir: (mudancas: Record<string, string | null>) => void;
}) {
  const { dados, erro, carregando, recarregar } = useCarregar(api.fit);
  const { erro: erroProdutos, recarregar: recarregarProdutos } = useCarregar(
    api.produtos,
  );
  const [selecao, setSelecao] = useState<Selecao | null>(null);
  const porte = (
    PORTES.includes(params.get("porte") as PorteFiltro)
      ? params.get("porte")
      : ""
  ) as PorteFiltro | "";
  const segmentos = useMemo(
    () =>
      [
        ...new Set(
          (dados?.linhas ?? []).flatMap((l) =>
            l.segmento ? [l.segmento] : [],
          ),
        ),
      ].sort((a, b) => a.localeCompare(b, "pt-BR")),
    [dados],
  );
  const segmento = segmentos.find((s) => s === params.get("segmento")) ?? "";
  const tipo = TIPOS.find(([t]) => t === params.get("tipo"))?.[0] ?? "";
  const busca = params.get("q") ?? "";
  const linhas = useMemo(() => {
    const q = busca.trim().toLowerCase();
    return (dados?.linhas ?? []).filter(
      (l) =>
        (!segmento || l.segmento === segmento) &&
        (!porte || porteDe(l) === porte) &&
        (!tipo || l.tipo_negocio === tipo) &&
        (!q ||
          nomeLoja(l).toLowerCase().includes(q) ||
          l.url_bruta.toLowerCase().includes(q) ||
          l.id === q),
    );
  }, [dados, segmento, porte, tipo, busca]);

  if (visao === "portfolio") return null;
  if (carregando)
    return (
      <p className="muted" role="status">
        Carregando a matriz de fit…
      </p>
    );
  if (erro)
    return (
      <div className="fit-aviso err" role="alert">
        <h2>Não foi possível carregar o fit</h2>
        <p>{erro}</p>
        <button className="btn sm" type="button" onClick={recarregar}>
          Tentar de novo
        </button>
      </div>
    );
  if (!dados) return null;

  const avisoProdutos = erroProdutos && (
    <div className="fit-aviso err" role="alert">
      <p>Não foi possível atualizar a lista de produtos: {erroProdutos}</p>
      <button
        className="btn ghost sm"
        type="button"
        onClick={recarregarProdutos}
      >
        Tentar de novo
      </button>
    </div>
  );
  const avisoDesconhecidos = dados.produtos_desconhecidos.length > 0 && (
    <div className="fit-aviso" role="status">
      <p>
        Fits anteriores com ofertas fora do portfólio ativo:{" "}
        {dados.produtos_desconhecidos.join(", ")}.
      </p>
      <p className="muted">
        Essas notas não entram na matriz nem nos rankings. Uma nova análise usa
        o portfólio atual.
      </p>
    </div>
  );

  if (!dados.disponivel)
    return (
      <>
        {avisoProdutos}
        {avisoDesconhecidos}
        <AvisoFitSemNotas
          motivo={dados.produtos_desconhecidos.length ? null : dados.motivo}
          leads={dados.linhas.length}
          ofertas={dados.produtos.length}
          aoAbrirPortfolio={() => definir({ visao: "portfolio" })}
        />
      </>
    );

  const produtos = dados.produtos;
  const produtoSel: Produto =
    produtos.find((p) => p.nome === params.get("produto")) ?? produtos[0];
  const lojaSel: LinhaFit | undefined =
    linhas.find((l) => l.id === params.get("loja")) ?? linhas[0];
  const abrir = (linha: LinhaFit, produto: Produto) =>
    setSelecao({ linha, produto });

  const pares = linhas.length * produtos.length;
  const pontuados = linhas.reduce(
    (s, l) =>
      s + produtos.filter((p) => pontuada(l.celulas[p.nome] ?? null)).length,
    0,
  );
  const metricas: [string, string | number, string][] = [
    ["Leads", linhas.length, `de ${dados.linhas.length} no lote`],
    ["Ofertas ativas", produtos.length, "no portfólio"],
    ["Pares pontuados", pontuados, `de ${pares} pares lead × oferta`],
  ];

  return (
    <>
      {avisoProdutos}
      {avisoDesconhecidos}
      {/* biome-ignore lint/a11y/noInteractiveElementToNoninteractiveRole: role="group" em dl é contrato atual de acessibilidade, coberto por teste */}
      {/* biome-ignore lint/a11y/useSemanticElements: trocar por fieldset/section alteraria DOM e estilo; o role já expõe o grupo */}
      <dl className="fit-stats" role="group" aria-label="Indicadores do fit">
        {metricas.map(([rotulo, valor, nota]) => (
          <div key={rotulo} className="card fit-stat">
            <dt>{rotulo}</dt>
            <dd>
              <strong className="num">{valor}</strong>
              <small>{nota}</small>
            </dd>
          </div>
        ))}
      </dl>
      <div className="card fit-filtros">
        {visao === "produto" && (
          <label>
            Produto
            <select
              className="input"
              value={produtoSel.nome}
              onChange={(e) => definir({ produto: e.target.value })}
            >
              {produtos.map((p) => (
                <option key={p.nome} value={p.nome}>
                  {p.nome}
                </option>
              ))}
            </select>
          </label>
        )}
        {visao === "lead" && (
          <label>
            Lead
            <select
              className="input"
              value={lojaSel?.id ?? ""}
              onChange={(e) => definir({ loja: e.target.value })}
              disabled={!linhas.length}
            >
              {linhas.map((l) => (
                <option key={l.id} value={l.id}>
                  {nomeLoja(l)} · id {l.id}
                </option>
              ))}
            </select>
          </label>
        )}
        <label>
          Segmento
          <select
            className="input"
            value={segmento}
            onChange={(e) => definir({ segmento: e.target.value || null })}
          >
            <option value="">Todos</option>
            {segmentos.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </label>
        <label>
          Porte
          <select
            className="input"
            value={porte}
            onChange={(e) => definir({ porte: e.target.value || null })}
          >
            <option value="">Todos</option>
            {PORTES.map((p) => (
              <option key={p} value={p}>
                {ROTULO_PORTE_FILTRO[p]}
              </option>
            ))}
          </select>
        </label>
        <label>
          Tipo de negócio
          <select
            className="input"
            value={tipo}
            onChange={(e) => definir({ tipo: e.target.value || null })}
          >
            <option value="">Todos</option>
            {TIPOS.map(([t, rotulo]) => (
              <option key={t} value={t}>
                {rotulo}
              </option>
            ))}
          </select>
        </label>
        <label>
          Buscar lead
          <input
            className="input"
            type="search"
            placeholder="Domínio, URL ou id"
            value={busca}
            onChange={(e) => definir({ q: e.target.value || null })}
          />
        </label>
        <p className="fit-contagem muted num" aria-live="polite">
          {linhas.length} leads · {pontuados} de {pares} pares pontuados
        </p>
      </div>
      {visao === "matriz" && (
        <>
          <Legenda />
          <Matriz
            produtos={produtos}
            linhas={linhas}
            aoAbrir={abrir}
            aoVerProduto={(p) => definir({ visao: "produto", produto: p })}
            aoVerLoja={(id) => definir({ visao: "lead", loja: id })}
          />
          <p className="muted fit-rodape">
            Linhas na ordem da planilha. Clique numa célula para ver o sinal que
            fundamentou a nota, num produto para ordenar os leads, num lead para
            ordenar os produtos.
          </p>
        </>
      )}
      {visao === "produto" && (
        <LeadsPorProduto produto={produtoSel} linhas={linhas} aoAbrir={abrir} />
      )}
      {visao === "lead" &&
        (lojaSel ? (
          <ProdutosPorLead
            linha={lojaSel}
            produtos={produtos}
            aoAbrir={abrir}
          />
        ) : (
          <p className="fit-vazio muted">Nenhum lead com esses filtros.</p>
        ))}
      <PainelCelula selecao={selecao} aoFechar={() => setSelecao(null)} />
    </>
  );
}
