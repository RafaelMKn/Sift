import { useCallback, useEffect, useRef, useState } from "react";
import { mensagemDoErro, type PaginaDeItens } from "./fonte";
import { useRecurso } from "./useRecurso";

export interface ListaDeItens extends PaginaDeItens {
  /** Quantas páginas a lista já juntou. */
  paginas: number;
}

/** Pedido de releitura vindo da tela; um objeto novo é um pedido novo. */
export interface Releitura {
  /** Verdadeiro em "Atualizar agora": volta à primeira página mesmo com outras carregadas. */
  doInicio: boolean;
}

export interface OpcoesDosItens {
  ler: (depois?: number) => Promise<PaginaDeItens>;
  intervaloMs: number;
  /** A execução terminou: os itens não mudam mais. */
  terminou: boolean;
  releitura: Releitura;
}

/**
 * Os itens de um filtro só (quem usa troca a `key` ao trocar o filtro). Reler a
 * primeira página e pedir a seguinte passam pela mesma fila do `useRecurso`, um
 * pedido por vez, então nunca se juntam páginas de leituras concorrentes. O
 * polling relê a lista enquanto ela tem uma página e para depois de "Carregar
 * mais", para não reler todas nem misturar páginas de momentos diferentes.
 */
export function useItens({
  ler,
  intervaloMs,
  terminou,
  releitura,
}: OpcoesDosItens) {
  const lista = useRef<ListaDeItens | null>(null);
  const pedido = useRef({ doInicio: false, mais: false });
  const emCurso = useRef(false);
  const [carregandoMais, setCarregandoMais] = useState(false);
  const [erroMais, setErroMais] = useState<string | null>(null);

  async function primeiraPagina(): Promise<ListaDeItens> {
    return { ...(await ler()), paginas: 1 };
  }

  async function ampliar(base: ListaDeItens): Promise<ListaDeItens> {
    if (base.proximo === null) return base;
    try {
      const pagina = await ler(base.proximo);
      return {
        itens: [...base.itens, ...pagina.itens],
        proximo: pagina.proximo,
        paginas: base.paginas + 1,
      };
    } catch (e) {
      setErroMais(mensagemDoErro(e));
      return base;
    }
  }

  async function buscar(): Promise<ListaDeItens> {
    const { doInicio, mais } = pedido.current;
    pedido.current = { doInicio: false, mais: false };
    const atual = lista.current;
    const manter = atual !== null && !doInicio && (mais || atual.paginas > 1);
    try {
      const base = manter ? atual : await primeiraPagina();
      lista.current = mais ? await ampliar(base) : base;
      return lista.current;
    } finally {
      if (mais) {
        emCurso.current = false;
        setCarregandoMais(false);
      }
    }
  }

  const recurso = useRecurso(buscar, {
    intervaloMs,
    parar: (l) => terminou || l.paginas > 1,
  });
  const { recarregar } = recurso;

  /** Volta à primeira página; a lista atual fica até a leitura dar certo. */
  const relerDoInicio = useCallback(() => {
    pedido.current.doInicio = true;
    setErroMais(null);
    recarregar();
  }, [recarregar]);

  /** Relê a única página. Com mais de uma, só um pedido do usuário mexe na lista. */
  const relerSeUmaPagina = useCallback(() => {
    if ((lista.current?.paginas ?? 1) === 1) recarregar();
  }, [recarregar]);

  // Um pedido novo da tela relê; o que já existia ao montar, não.
  const atendida = useRef(releitura);
  useEffect(() => {
    if (atendida.current === releitura) return;
    atendida.current = releitura;
    if (releitura.doInicio) relerDoInicio();
    else relerSeUmaPagina();
  }, [releitura, relerDoInicio, relerSeUmaPagina]);

  // A última leitura do polling pode ter saído antes do fim da execução.
  const terminada = useRef(terminou);
  useEffect(() => {
    if (terminou && !terminada.current) relerSeUmaPagina();
    terminada.current = terminou;
  }, [terminou, relerSeUmaPagina]);

  function carregarMais() {
    if (emCurso.current) return;
    emCurso.current = true;
    pedido.current.mais = true;
    setErroMais(null);
    setCarregandoMais(true);
    recarregar();
  }

  return { ...recurso, relerDoInicio, carregarMais, carregandoMais, erroMais };
}
