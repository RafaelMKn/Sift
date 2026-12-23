import { useCallback, useEffect, useRef, useState } from "react";
import {
  type CodigoDoErro,
  type ErroDeEmpresas,
  listarEmpresas,
} from "./fonte";
import {
  type Filtros,
  NOMES_DOS_FILTROS,
  type OpcoesDeFiltro,
  type PaginaDeEmpresas,
} from "./tipos";

/** "inicio" recomeça da primeira página; "mais" continua do cursor. */
export type Pedido = "inicio" | "mais";

export interface ListaDeEmpresas extends PaginaDeEmpresas {
  /** A primeira empresa que a última página trouxe; é para onde o foco vai. */
  primeiraNova: string | null;
}

export interface ErroDaLista {
  texto: string;
  codigo: CodigoDoErro;
  pedido: Pedido;
  /** Qual falha é esta: duas falhas iguais seguidas são dois avisos. */
  vez: number;
}

/** Os filtros escritos no endereço da tela; o que não é filtro é ignorado. */
export function filtrosDaConsulta(consulta: URLSearchParams | string): Filtros {
  const lida = new URLSearchParams(consulta);
  return Object.fromEntries(
    NOMES_DOS_FILTROS.map((nome) => [nome, (lida.get(nome) ?? "").trim()]),
  ) as Filtros;
}

/** Junta a página nova; a mesma empresa não entra duas vezes. */
function juntar(
  lista: ListaDeEmpresas | null,
  pagina: PaginaDeEmpresas,
): ListaDeEmpresas {
  const antes = lista?.itens ?? [];
  const vistas = new Set(antes.map((e) => e.company_id));
  const novas = pagina.itens.filter((e) => !vistas.has(e.company_id));
  return {
    ...pagina,
    itens: [...antes, ...novas],
    primeiraNova: novas[0]?.company_id ?? null,
  };
}

/**
 * A lista de um conjunto de filtros (`chave`, a consulta do endereço). Vale só a
 * resposta do último pedido: a atrasada de outro filtro é descartada. A falha de
 * "Carregar mais" mantém o que já estava na tela.
 */
export function useListaDeEmpresas(chave: string) {
  const [lista, setLista] = useState<ListaDeEmpresas | null>(null);
  const [opcoes, setOpcoes] = useState<OpcoesDeFiltro | null>(null);
  const [erro, setErro] = useState<ErroDaLista | null>(null);
  const [pedindo, setPedindo] = useState<Pedido | null>("inicio");
  const versao = useRef(0);
  const atual = useRef<ListaDeEmpresas | null>(null);

  const buscar = useCallback(
    async (pedido: Pedido) => {
      const minha = ++versao.current;
      const vale = () => minha === versao.current;
      if (pedido === "inicio") {
        atual.current = null;
        setLista(null);
        setErro(null);
      }
      setPedindo(pedido);
      try {
        const apos = atual.current?.proximo ?? null;
        const pagina = await listarEmpresas(filtrosDaConsulta(chave), apos);
        if (!vale()) return;
        atual.current = juntar(atual.current, pagina);
        setLista(atual.current);
        setOpcoes(pagina.opcoes);
        setErro(null);
      } catch (e) {
        if (!vale()) return;
        const { message, codigo } = e as ErroDeEmpresas;
        setErro({ texto: message, codigo, pedido, vez: minha });
      }
      setPedindo(null);
    },
    [chave],
  );

  useEffect(() => {
    void buscar("inicio");
    return () => {
      versao.current += 1;
    };
  }, [buscar]);

  return { lista, opcoes, erro, pedindo, buscar };
}
