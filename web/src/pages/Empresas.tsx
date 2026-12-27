import { type RefObject, useMemo } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { FormularioDeFiltros } from "../empresas/FormularioDeFiltros";
import { consultaDosFiltros } from "../empresas/fonte";
import { quantas } from "../empresas/rotulos";
import { TabelaDeEmpresas } from "../empresas/TabelaDeEmpresas";
import { type Filtros, SEM_FILTROS } from "../empresas/tipos";
import { useDevolverFoco } from "../empresas/useDevolverFoco";
import {
  type ErroDaLista,
  filtrosDaConsulta,
  type ListaDeEmpresas,
  type Pedido,
  useListaDeEmpresas,
} from "../empresas/useListaDeEmpresas";
import { SelecaoParaLista, useSelecao } from "../listas/SelecaoParaLista";
import "./Empresas.css";

type Alvo = RefObject<HTMLElement | null>;

function resumo(lista: ListaDeEmpresas | null, filtrada: boolean): string {
  if (!lista || lista.itens.length === 0) return "";
  const { itens, total, total_na_base: naBase } = lista;
  const quantasSao = filtrada
    ? `${quantas(total, "empresa", "empresas")} de ${naBase.toLocaleString("pt-BR")} com esses filtros.`
    : `${quantas(total, "empresa", "empresas")} na base.`;
  if (itens.length >= total) return quantasSao;
  return `${quantasSao} Mostrando ${itens.length.toLocaleString("pt-BR")}.`;
}

function Vazio({
  alvo,
  baseVazia,
  aoLimpar,
}: {
  alvo: Alvo;
  baseVazia: boolean;
  aoLimpar: () => void;
}) {
  return (
    <div className="empty-state">
      <h2 ref={alvo as RefObject<HTMLHeadingElement | null>} tabIndex={-1}>
        {baseVazia
          ? "Nenhuma empresa na base ainda"
          : "Nenhuma empresa com esses filtros"}
      </h2>
      {baseVazia ? (
        <>
          <p>
            As empresas aparecem aqui quando são gravadas no banco. Os leads já
            consultados continuam na Fila.
          </p>
          <Link className="btn ghost" to="/">
            Ver a Fila
          </Link>
        </>
      ) : (
        <>
          <p>Troque ou limpe os filtros para ver outras empresas.</p>
          <button type="button" className="btn ghost" onClick={aoLimpar}>
            Limpar filtros e ver todas
          </button>
        </>
      )}
    </div>
  );
}

/**
 * O texto é recriado a cada falha, para o leitor de tela anunciar cada uma; o botão
 * continua o mesmo entre tentativas, para o foco não sair dele. Um cursor que a base
 * não reconhece mais falharia sempre: a saída é recomeçar a lista.
 */
function AvisoDeErro({
  erro,
  alvo,
  aoPedir,
}: {
  erro: ErroDaLista;
  alvo: Alvo;
  aoPedir: (pedido: Pedido) => void;
}) {
  const recomecar = erro.codigo === "cursor_invalido";
  return (
    <div className="card emp-erro" role="alert">
      <div key={erro.vez}>
        <strong>
          {erro.pedido === "mais"
            ? "Não foi possível carregar mais empresas."
            : "Não foi possível carregar as empresas."}
        </strong>
        <p>{erro.texto}</p>
      </div>
      <button
        type="button"
        className="btn ghost sm"
        ref={alvo as RefObject<HTMLButtonElement | null>}
        onClick={() => aoPedir(recomecar ? "inicio" : erro.pedido)}
      >
        {recomecar ? "Recomeçar a lista" : "Tentar de novo"}
      </button>
    </div>
  );
}

/** Depois da lista: mais uma página ou, se entrou empresa no meio, recomeçar. */
function FimDaLista({
  lista,
  pedindoMais,
  aoPedir,
}: {
  lista: ListaDeEmpresas;
  pedindoMais: boolean;
  aoPedir: (pedido: Pedido) => void;
}) {
  if (lista.proximo !== null)
    return (
      <button
        type="button"
        className="btn ghost"
        aria-disabled={pedindoMais}
        onClick={() => {
          if (!pedindoMais) aoPedir("mais");
        }}
      >
        {pedindoMais ? "Carregando…" : "Carregar mais"}
      </button>
    );
  if (lista.itens.length >= lista.total) return null;
  return (
    <>
      <p className="muted">
        A base mudou enquanto você carregava a lista: recomece para ver todas.
      </p>
      <button
        type="button"
        className="btn ghost"
        onClick={() => aoPedir("inicio")}
      >
        Recomeçar a lista
      </button>
    </>
  );
}

function Carregando() {
  return (
    <div className="card emp-carregando" role="status">
      <span className="emp-barra" />
      <span className="emp-barra curta" />
      <p className="muted">Carregando empresas…</p>
    </div>
  );
}

export default function Empresas() {
  const [endereco, setEndereco] = useSearchParams();
  // Só os filtros, em ordem fixa: outro parâmetro no endereço não refaz a leitura.
  const chave = consultaDosFiltros(filtrosDaConsulta(endereco)).toString();
  const aplicados = useMemo(() => filtrosDaConsulta(chave), [chave]);
  const { lista, opcoes, erro, pedindo, buscar } = useListaDeEmpresas(chave);
  const { alvo, marcar } = useDevolverFoco(pedindo !== null);
  const selecao = useSelecao(chave);

  function pedir(pedido: Pedido) {
    marcar();
    void buscar(pedido);
  }

  function filtrar(filtros: Filtros) {
    const nova = consultaDosFiltros(filtros);
    // Os mesmos filtros de novo são um pedido para reler, não outra página no histórico.
    if (nova.toString() === chave) void buscar("inicio");
    else setEndereco(nova);
  }

  return (
    <div className="page empresas">
      <header className="page-head">
        <div>
          <h1>Empresas</h1>
          <p>
            O que está gravado sobre cada empresa, com a fonte e a data de cada
            valor.
          </p>
        </div>
        <button
          type="button"
          className="btn ghost"
          aria-pressed={selecao.ativa}
          onClick={selecao.ligar}
        >
          Selecionar para uma lista
        </button>
      </header>
      <FormularioDeFiltros
        aplicados={aplicados}
        opcoes={opcoes}
        aoFiltrar={filtrar}
      />
      <p className="emp-resumo" aria-live="polite">
        {resumo(lista, chave !== "")}
      </p>
      {pedindo === "inicio" && <Carregando />}
      {lista && lista.itens.length === 0 && (
        <Vazio
          alvo={alvo}
          baseVazia={lista.total_na_base === 0}
          aoLimpar={() => {
            marcar();
            filtrar(SEM_FILTROS);
          }}
        />
      )}
      {lista && lista.itens.length > 0 && (
        <>
          {selecao.ativa && <SelecaoParaLista selecao={selecao} />}
          <TabelaDeEmpresas
            empresas={lista.itens}
            filtros={chave}
            primeiraNova={lista.primeiraNova}
            alvo={alvo}
            selecao={selecao.ativa ? selecao : undefined}
          />
          <div className="emp-acoes">
            <FimDaLista
              lista={lista}
              pedindoMais={pedindo === "mais"}
              aoPedir={pedir}
            />
          </div>
        </>
      )}
      {erro && <AvisoDeErro erro={erro} alvo={alvo} aoPedir={pedir} />}
    </div>
  );
}
