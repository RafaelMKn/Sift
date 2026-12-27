import type { ReactNode } from "react";
import { useDevolverFoco } from "../empresas/useDevolverFoco";
import type { Destino } from "./Dialogo";
import type { Paginado } from "./usePaginado";
import "./Listas.css";

/**
 * Uma seção lida por páginas: carregando, erro, vazio e "Carregar mais". Página
 * vazia com `proxima` não é lista vazia. O título recebe o foco quando o botão
 * usado some.
 */
export function Secao<P extends { proxima: string | null }>({
  id,
  titulo,
  explicacao,
  leitura,
  titular,
  quantos,
  vazio,
  substituto,
  topo,
  children,
}: {
  id: string;
  titulo: string;
  explicacao?: string;
  leitura: Paginado<P>;
  titular: Destino;
  quantos: (dados: P) => number;
  vazio: string;
  /** Ocupa o lugar do erro quando ele é um estado esperado da seção. */
  substituto?: ReactNode;
  /** Fica entre o título e os itens, mesmo sem nenhum. */
  topo?: ReactNode;
  children: (dados: P) => ReactNode;
}) {
  const { dados, erro, pedindo } = leitura;
  const { alvo, marcar } = useDevolverFoco(pedindo !== null);
  const temMais = dados !== null && dados.proxima !== null;
  const nada = dados !== null && quantos(dados) === 0;
  return (
    <section className="card listas-secao" aria-labelledby={id}>
      <h2
        id={id}
        tabIndex={-1}
        ref={(no) => {
          alvo.current = no;
          titular.current = no;
        }}
      >
        {titulo}
      </h2>
      {explicacao && <p className="muted">{explicacao}</p>}
      {topo}
      {pedindo === "inicio" && (
        <p className="muted" role="status">
          Carregando…
        </p>
      )}
      {nada && (
        <p className="listas-vazio">
          {temMais ? "Nenhum item nesta página. Há mais para carregar." : vazio}
        </p>
      )}
      {dados !== null && !nada && children(dados)}
      {substituto ??
        (erro && (
          <div className="listas-falha" role="alert">
            <p>{erro.message}</p>
            <button
              type="button"
              className="btn ghost sm"
              onClick={() => {
                marcar();
                // Cursor vencido (a lista mudou) só se resolve do começo.
                if (dados === null || erro.codigo === "cursor_desatualizado")
                  leitura.recarregar();
                else leitura.carregarMais();
              }}
            >
              Tentar de novo
            </button>
          </div>
        ))}
      {temMais && !erro && (
        <button
          type="button"
          className="btn ghost"
          aria-disabled={pedindo !== null}
          onClick={() => {
            marcar();
            leitura.carregarMais();
          }}
        >
          {pedindo === "mais" ? "Carregando…" : "Carregar mais"}
        </button>
      )}
    </section>
  );
}
