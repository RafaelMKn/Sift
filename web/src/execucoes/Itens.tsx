import { useEffect, useId, useRef, useState } from "react";
import { AvisoDeErro } from "./Avisos";
import type { FonteDeExecucoes } from "./fonte";
import { chaveDeIdempotencia } from "./funil";
import { EstadoTag, instante, ROTULO_ITEM, situacaoDaLeitura } from "./rotulos";
import { ESTADOS_ITEM, type EstadoItem, type ItemDaExecucao } from "./tipos";
import { type ListaDeItens, type Releitura, useItens } from "./useItens";

const COLUNAS = [
  "Ação",
  "Recurso",
  "Escopo",
  "Estado",
  "Tentativas",
  "Criado",
  "Atualizado",
];

function Tabela({ itens }: { itens: readonly ItemDaExecucao[] }) {
  return (
    <table aria-label="Itens da execução">
      <thead>
        <tr>
          {COLUNAS.map((c) => (
            <th key={c} scope="col">
              {c}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {itens.map((i) => (
          <tr key={chaveDeIdempotencia(i)}>
            <td>{i.acao}</td>
            <td className="mono exec-recurso">{i.recurso}</td>
            <td className="mono">{i.escopo}</td>
            <td>
              <EstadoTag rotulo={ROTULO_ITEM[i.estado]} />
            </td>
            <td className="num">
              {i.tentativas} de {i.limite_tentativas}
            </td>
            <td>{instante(i.criado_em)}</td>
            <td>{instante(i.atualizado_em)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function resumoDaLista(lista: ListaDeItens, filtrada: boolean): string {
  const n = lista.itens.length;
  if (n === 0)
    return filtrada
      ? "Nenhum item neste estado."
      : "Nenhum item registrado até agora.";
  const quantos = `Mostrando ${n} ${n === 1 ? "item" : "itens"}.`;
  return lista.proximo === null ? quantos : `${quantos} Há mais para carregar.`;
}

export interface PropsDosItens {
  id: string;
  fonte: FonteDeExecucoes;
  intervaloMs: number;
  terminou: boolean;
  releitura: Releitura;
}

type LerItens = NonNullable<FonteDeExecucoes["itens"]>;

/** A lista de um filtro. Trocar o filtro a remonta: resposta do filtro anterior não chega aqui. */
function Lista({
  id,
  ler,
  estado,
  aoAnunciar,
  ...opcoes
}: Omit<PropsDosItens, "fonte"> & {
  ler: LerItens;
  estado: EstadoItem | undefined;
  aoAnunciar: (texto: string) => void;
}) {
  const recurso = useItens({
    ler: (depois) => ler(id, { estado, depois }),
    ...opcoes,
  });
  const { dados, carregandoMais, erroMais } = recurso;
  const lista = useRef<HTMLDivElement>(null);
  /** Quantas páginas a lista tinha quando se pediu mais; nulo sem pedido. */
  const pediuCom = useRef<number | null>(null);
  const situacao = situacaoDaLeitura(recurso, {
    carregando: "Carregando os itens…",
    pronto: dados ? resumoDaLista(dados, estado !== undefined) : "",
  });

  useEffect(() => aoAnunciar(situacao.texto), [aoAnunciar, situacao.texto]);

  // Na última página o botão some e o foco cairia no corpo da página.
  useEffect(() => {
    if (pediuCom.current === null || !dados) return;
    if (dados.paginas <= pediuCom.current) return;
    pediuCom.current = null;
    if (document.activeElement === document.body) lista.current?.focus();
  }, [dados]);

  return (
    <>
      {situacao.erro && (
        <AvisoDeErro
          titulo="Não foi possível carregar os itens."
          detalhe={`${situacao.erro}${dados ? " Mostrando a última lista carregada." : ""}`}
          aoTentarDeNovo={recurso.relerDoInicio}
        />
      )}
      {dados && dados.itens.length > 0 && (
        <div ref={lista} tabIndex={-1} className="exec-tabela">
          <Tabela itens={dados.itens} />
        </div>
      )}
      {dados && dados.paginas > 1 && (
        <p className="muted">
          Depois de “Carregar mais”, a lista não se atualiza sozinha: use
          “Atualizar agora” para voltar à primeira página.
        </p>
      )}
      {erroMais && (
        <p className="exec-aviso erro" role="alert">
          Não foi possível carregar mais itens. {erroMais}
        </p>
      )}
      {dados && dados.proximo !== null && (
        <button
          type="button"
          className="btn ghost sm exec-mais"
          aria-disabled={carregandoMais}
          aria-busy={carregandoMais}
          onClick={() => {
            pediuCom.current = dados.paginas;
            recurso.carregarMais();
          }}
        >
          {carregandoMais ? "Carregando…" : "Carregar mais"}
        </button>
      )}
    </>
  );
}

export function Itens({ fonte, ...props }: PropsDosItens) {
  const [estado, setEstado] = useState<EstadoItem>();
  const [situacao, setSituacao] = useState("");
  const filtro = useId();
  const { itens: ler } = fonte;
  return (
    <section
      className="card exec-bloco exec-largo"
      aria-labelledby="exec-itens"
    >
      <h2 id="exec-itens">Itens</h2>
      {!ler ? (
        <p className="muted">
          Ainda não disponível: a fonte não informa a lista de itens.
        </p>
      ) : (
        <>
          <div className="exec-filtro">
            <label htmlFor={filtro}>Estado do item</label>
            <select
              id={filtro}
              className="input"
              value={estado ?? ""}
              onChange={(e) =>
                setEstado(ESTADOS_ITEM.find((v) => v === e.target.value))
              }
            >
              <option value="">Todos</option>
              {ESTADOS_ITEM.map((v) => (
                <option key={v} value={v}>
                  {ROTULO_ITEM[v].texto}
                </option>
              ))}
            </select>
            <p className="muted" aria-live="polite">
              {situacao}
            </p>
          </div>
          <Lista
            key={estado ?? "todos"}
            {...props}
            ler={ler}
            estado={estado}
            aoAnunciar={setSituacao}
          />
        </>
      )}
    </section>
  );
}
