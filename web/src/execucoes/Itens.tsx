import {
  type MouseEvent,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
} from "react";
import { AvisoDeErro } from "./Avisos";
import type { ConsultaDeItens } from "./fonte";
import { EstadoTag, instante, ROTULO_ITEM } from "./rotulos";
import {
  ESTADOS_ITEM,
  type EstadoItem,
  type ItemListado,
  type PaginaDeItens,
} from "./tipos";
import { type ListaDeItens, useItens } from "./useItens";

/** O que a tela pode pedir de fora ("Atualizar agora"). */
export interface ControleDosItens {
  atualizar: () => void;
}

interface PropsDaLista {
  ler: (consulta: ConsultaDeItens) => Promise<PaginaDeItens>;
  intervaloMs: number;
  terminou: boolean;
  controle: React.RefObject<ControleDosItens | null>;
}

function Tabela({ itens }: { itens: readonly ItemListado[] }) {
  return (
    // A tabela rola na horizontal: o contêiner recebe foco para rolar pelo teclado.
    <section
      className="exec-tabela exec-tabela-itens"
      aria-label="Tabela de itens"
      // biome-ignore lint/a11y/noNoninteractiveTabindex: região rolável precisa de foco.
      tabIndex={0}
    >
      <table aria-labelledby="exec-itens">
        <thead>
          <tr>
            <th scope="col">Ação</th>
            <th scope="col">Estado</th>
            <th scope="col">Recurso</th>
            <th scope="col">Escopo</th>
            <th scope="col">Tentativas</th>
            <th scope="col">Criado</th>
            <th scope="col">Atualizado</th>
          </tr>
        </thead>
        <tbody>
          {itens.map((i) => (
            <tr key={JSON.stringify([i.acao, i.recurso, i.escopo])}>
              <th scope="row">{i.acao}</th>
              <td>
                <EstadoTag rotulo={ROTULO_ITEM[i.estado]} />
              </td>
              <td className="mono">{i.recurso}</td>
              <td className="mono">{i.escopo}</td>
              <td className="num">
                {i.tentativas} de {i.limite_tentativas}
              </td>
              <td>{instante(i.criado_em)}</td>
              <td>{instante(i.atualizado_em)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function resumo(lista: ListaDeItens | null, filtro: string): string {
  if (!lista) return "";
  const n = lista.itens.length;
  const quantos = n === 1 ? "1 item carregado" : `${n} itens carregados`;
  const onde = filtro ? ` no estado “${filtro}”` : "";
  const mais = lista.proximo === null ? "" : " Há mais itens.";
  return `${quantos}${onde}.${mais}`;
}

function Vazio({ filtro }: { filtro: string }) {
  return (
    <p className="muted">
      {filtro
        ? `Nenhum item no estado “${filtro}”.`
        : "Nenhum item registrado até agora."}
    </p>
  );
}

const TITULO_DO_ERRO = "Não foi possível carregar os itens.";

/**
 * Traz o aviso para a janela de quem ainda está nos botões; quem já rolou para
 * outro trecho não é puxado de volta. Roda uma vez por erro (nó novo).
 */
function trazerParaAJanela(texto: HTMLElement | null) {
  const aviso = texto?.parentElement;
  const botoes = aviso?.previousElementSibling?.getBoundingClientRect();
  if (botoes && botoes.top < window.innerHeight && botoes.bottom > 0)
    aviso?.scrollIntoView({ block: "nearest" });
}

/**
 * O erro do último pedido feito nos botões ("Carregar mais" ou "Atualizar
 * itens"), logo abaixo deles. O alerta continua o mesmo entre tentativas, para
 * o foco não sair de "Tentar de novo"; o texto é recriado a cada falha, para o
 * leitor de tela anunciar cada erro uma vez.
 */
function ErroJuntoDosBotoes({
  vez,
  detalhe,
  aoTentarDeNovo,
}: {
  vez: number;
  detalhe: string;
  aoTentarDeNovo: () => void;
}) {
  return (
    <div className="card exec-aviso erro" role="alert">
      <div key={vez} ref={trazerParaAJanela}>
        <strong>{TITULO_DO_ERRO}</strong>
        <p className="muted">{detalhe}</p>
      </div>
      <button type="button" className="btn ghost sm" onClick={aoTentarDeNovo}>
        Tentar de novo
      </button>
    </div>
  );
}

/** Uma instância por filtro: trocar o filtro descarta a lista e o que estava em voo. */
function ListaFiltrada({
  estado,
  ler,
  intervaloMs,
  terminou,
  controle,
}: PropsDaLista & { estado: EstadoItem | "" }) {
  const { lista, erro, pedindoMais, pedir } = useItens(
    (depois) => ler({ estado: estado || undefined, depois }),
    intervaloMs,
    terminou,
  );
  const filtro = estado ? ROTULO_ITEM[estado].texto : "";
  const raiz = useRef<HTMLDivElement>(null);
  const devolverFoco = useRef(false);
  const temMais = Boolean(lista) && lista?.proximo !== null;

  // "Atualizar agora" é uma releitura: não descarta páginas carregadas.
  useImperativeHandle(controle, () => ({
    atualizar: () => void pedir("reler"),
  }));

  // O botão que some (última página, erro resolvido) levaria o foco para o corpo.
  // Devolve uma vez por ação, sem rolar: a lista é maior que a janela.
  useEffect(() => {
    if (!devolverFoco.current || pedindoMais) return;
    if (document.activeElement !== document.body) return;
    devolverFoco.current = false;
    raiz.current?.focus({ preventScroll: true });
  });

  function acionar(pedido: "inicio" | "mais", e: MouseEvent) {
    // O segundo clique de um duplo clique é do mesmo gesto.
    if (e.detail > 1 || (pedido === "mais" && pedindoMais)) return;
    devolverFoco.current = true;
    void pedir(pedido);
  }

  const detalhe = `${erro?.texto}${lista ? " Mostrando os últimos itens carregados." : ""}`;
  // Releitura (a primeira, o polling, "Atualizar agora") avisa acima da tabela.
  const erroDoBotao = erro && erro.pedido !== "reler" ? erro : null;

  function tentarDeNovo() {
    if (!erro) return;
    devolverFoco.current = true;
    void pedir(erro.pedido);
  }

  return (
    <div ref={raiz} tabIndex={-1} className="exec-lista-itens">
      {erro && !erroDoBotao && (
        <AvisoDeErro
          titulo={TITULO_DO_ERRO}
          detalhe={detalhe}
          aoTentarDeNovo={tentarDeNovo}
        />
      )}
      {!lista && !erro && (
        <p role="status" className="muted">
          Carregando os itens…
        </p>
      )}
      {lista && lista.itens.length === 0 && <Vazio filtro={filtro} />}
      {lista && lista.itens.length > 0 && <Tabela itens={lista.itens} />}
      <p className="muted" aria-live="polite">
        {resumo(lista, filtro)}
      </p>
      {lista && lista.paginas > 1 && (
        <p className="muted">
          Com mais de uma página carregada, a lista não se atualiza sozinha.
        </p>
      )}
      <div className="exec-acoes-itens">
        {temMais && (
          <button
            type="button"
            className="btn ghost sm"
            aria-disabled={pedindoMais}
            onClick={(e) => acionar("mais", e)}
          >
            {pedindoMais ? "Carregando…" : "Carregar mais"}
          </button>
        )}
        {lista && (
          <button
            type="button"
            className="btn ghost sm"
            onClick={(e) => acionar("inicio", e)}
          >
            Atualizar itens
          </button>
        )}
      </div>
      {erroDoBotao && (
        <ErroJuntoDosBotoes
          vez={erroDoBotao.vez}
          detalhe={detalhe}
          aoTentarDeNovo={tentarDeNovo}
        />
      )}
    </div>
  );
}

/** Os itens da execução, paginados e filtrados por estado. */
export function Itens({
  ler,
  ...resto
}: Omit<PropsDaLista, "ler"> & { ler: PropsDaLista["ler"] | null }) {
  const [estado, setEstado] = useState<EstadoItem | "">("");
  return (
    <section
      className="card exec-bloco exec-largo"
      aria-labelledby="exec-itens"
    >
      <h2 id="exec-itens">Itens</h2>
      {ler ? (
        <>
          <label className="exec-filtro">
            Filtrar por estado
            <select
              className="input"
              value={estado}
              onChange={(e) => setEstado(e.target.value as EstadoItem | "")}
            >
              <option value="">Todos</option>
              {ESTADOS_ITEM.map((e) => (
                <option key={e} value={e}>
                  {ROTULO_ITEM[e].texto}
                </option>
              ))}
            </select>
          </label>
          <ListaFiltrada key={estado} estado={estado} ler={ler} {...resto} />
        </>
      ) : (
        <p className="muted">
          Ainda não disponível: a fonte não informa itens.
        </p>
      )}
    </section>
  );
}
