import { useCallback, useEffect, useRef, useState } from "react";
import { mensagemDoErro } from "./fonte";
import type { ItemListado, PaginaDeItens } from "./tipos";

export interface ListaDeItens {
  itens: ItemListado[];
  /** Cursor da próxima página; nulo quando não há mais. */
  proximo: number | null;
  paginas: number;
}

/**
 * "inicio" é o pedido do botão; "reler" é a releitura que ninguém pediu à lista
 * (polling, "Atualizar agora", término) e que nunca descarta páginas carregadas.
 */
type Pedido = "inicio" | "reler" | "mais";

interface ErroDeLeitura {
  texto: string;
  pedido: Pedido;
  /** Qual falha é esta: duas falhas iguais seguidas são dois erros. */
  vez: number;
}

/** A falha de uma releitura não troca o aviso de um pedido feito pelo usuário. */
const avisoDoUsuarioFica = (erro: ErroDeLeitura | null, pedido: Pedido) =>
  erro !== null && erro.pedido !== "reler" && pedido === "reler";

/**
 * Depois de uma leitura certa, só o erro de "Carregar mais" sobrevive, e só a uma
 * releitura da primeira página: a página que falhou continua por pedir.
 */
const sobreviveAoSucesso = (erro: ErroDeLeitura | null, pedido: Pedido) =>
  erro?.pedido === "mais" && pedido === "reler";

const chave = (i: ItemListado) => JSON.stringify([i.acao, i.recurso, i.escopo]);

/** Junta a página nova ao que já existe; o mesmo item não entra duas vezes. */
function juntar(lista: ListaDeItens, pagina: PaginaDeItens): ListaDeItens {
  const porChave = new Map(lista.itens.map((i) => [chave(i), i]));
  for (const item of pagina.itens) porChave.set(chave(item), item);
  return {
    itens: [...porChave.values()],
    proximo: pagina.proximo,
    paginas: lista.paginas + 1,
  };
}

/**
 * O cursor do pedido, ou nulo quando não há o que pedir. É decidido na hora de
 * sair: quando a releitura entrou na fila, podia haver uma página só.
 */
function cursorDoPedido(
  pedido: Pedido,
  lista: ListaDeItens | null,
): number | null {
  if (pedido === "mais") return lista?.proximo ?? null;
  return pedido === "reler" && (lista?.paginas ?? 1) > 1 ? null : 0;
}

/**
 * O que fica para depois do pedido em voo. Com a primeira página em voo, outra
 * leitura dela não soma; "mais" não se perde, e o botão vence a releitura.
 */
function proximoDaFila(
  emVoo: Pedido,
  fila: Pedido | null,
  pedido: Pedido,
): Pedido | null {
  if (pedido === "mais") return emVoo === "mais" ? fila : "mais";
  if (emVoo !== "mais") return fila;
  return fila === "inicio" ? fila : pedido;
}

/** A primeira página já vem vindo: clicado o botão, a leitura passa a ser dele. */
const donoDaLeitura = (emVoo: Pedido, pedido: Pedido): Pedido =>
  emVoo === "reler" && pedido === "inicio" ? pedido : emVoo;

/**
 * A lista paginada de um filtro. Um pedido por vez, e itens, página e cursor
 * mudam juntos, só depois da resposta (falha mantém o que havia). O polling
 * relê a primeira página enquanto ela é a única; depois de "Carregar mais" a
 * lista só muda a pedido, para nunca reler todas as páginas. Quem troca de
 * filtro monta outra instância (`key`), e a resposta atrasada da antiga some.
 */
export function useItens(
  ler: (depois: number) => Promise<PaginaDeItens>,
  intervaloMs: number,
  terminou: boolean,
) {
  const [lista, setLista] = useState<ListaDeItens | null>(null);
  const [erro, setErro] = useState<ErroDeLeitura | null>(null);
  const [pedindoMais, setPedindoMais] = useState(false);
  const [rodada, setRodada] = useState(0);
  const atual = useRef<ListaDeItens | null>(null);
  const vivo = useRef(true);
  const falhas = useRef(0);
  const emVoo = useRef<Pedido | null>(null);
  const fila = useRef<Pedido | null>(null);
  const lerRef = useRef(ler);
  lerRef.current = ler;

  const buscar = useCallback(async (pedido: Pedido) => {
    const depois = cursorDoPedido(pedido, atual.current);
    if (depois === null) return;
    // "Atualizar itens" pode adotar a releitura em voo: vale quem pede no fim.
    const feito = () => emVoo.current ?? pedido;
    try {
      const pagina = await lerRef.current(depois);
      if (!vivo.current) return;
      atual.current =
        pedido === "mais" && atual.current
          ? juntar(atual.current, pagina)
          : { ...pagina, paginas: 1 };
      setLista(atual.current);
      // Sem próxima página a lista está completa: não há o que tentar de novo.
      const temMais = atual.current.proximo !== null;
      const final = feito();
      setErro((e) => (temMais && sobreviveAoSucesso(e, final) ? e : null));
    } catch (e) {
      const vez = ++falhas.current;
      const final = feito();
      const novo = { texto: mensagemDoErro(e), pedido: final, vez };
      if (vivo.current)
        setErro((antigo) =>
          avisoDoUsuarioFica(antigo, final) ? antigo : novo,
        );
    }
  }, []);

  const pedir = useCallback(
    async (pedido: Pedido) => {
      if (pedido === "mais") setPedindoMais(true);
      if (emVoo.current) {
        emVoo.current = donoDaLeitura(emVoo.current, pedido);
        fila.current = proximoDaFila(emVoo.current, fila.current, pedido);
        return;
      }
      let proximo: Pedido | null = pedido;
      while (proximo && vivo.current) {
        emVoo.current = proximo;
        await buscar(proximo);
        if (proximo === "mais" && vivo.current) setPedindoMais(false);
        proximo = fila.current;
        fila.current = null;
      }
      emVoo.current = null;
      if (vivo.current) setRodada((n) => n + 1);
    },
    [buscar],
  );

  useEffect(() => {
    vivo.current = true;
    void pedir("reler");
    return () => {
      vivo.current = false;
    };
  }, [pedir]);

  const releSozinha = (lista?.paginas ?? 1) <= 1;

  // `rodada` reagenda o ciclo depois de cada leitura, com ou sem erro.
  useEffect(() => {
    if (!rodada || !intervaloMs || !releSozinha || terminou) return;
    const timer = setTimeout(() => void pedir("reler"), intervaloMs);
    return () => clearTimeout(timer);
  }, [rodada, intervaloMs, releSozinha, terminou, pedir]);

  // Ao terminar, uma leitura final: o polling para logo em seguida.
  const jaTerminou = useRef(terminou);
  useEffect(() => {
    if (terminou && !jaTerminou.current && releSozinha) void pedir("reler");
    jaTerminou.current = terminou;
  }, [terminou, releSozinha, pedir]);

  return { lista, erro, pedindoMais, pedir };
}
