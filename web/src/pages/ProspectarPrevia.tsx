import { useEffect, useState } from "react";
import { EstadoTag } from "../execucoes/rotulos";
import { useProspeccao } from "../prospeccao/contexto";
import { ErroFonte } from "../prospeccao/fonte";
import {
  ROTULO_SITUACAO,
  ROTULO_TIPO,
  textoDoAviso,
} from "../prospeccao/rotulos";
import {
  type QueryPlan,
  TIPOS_NEGOCIO,
  type TipoNegocio,
} from "../prospeccao/tipos";
import type { ItemDaPrevia, PaginaDaPrevia } from "../prospeccao/tiposApi";

/** Candidatos por página da prévia (o contrato aceita de 1 a 1.000). */
export const TAMANHO_DA_PAGINA = 5;

/** Um cursor por página visitada; o último é o da página que aparece. */
type Cursores = (string | null)[];
interface Pagina {
  cursores: Cursores;
  previa: PaginaDaPrevia;
}

const MOTIVO_DA_RECUSA: Record<string, string> = {
  cnpj_invalido: "CNPJ com dígitos verificadores inválidos",
  registro_nao_normalizado: "registro fora do formato",
};

export function AvisoDaPagina({
  titulo,
  detalhe,
  aoTentarDeNovo,
}: {
  titulo: string;
  detalhe: string;
  aoTentarDeNovo?: () => void;
}) {
  return (
    <div role="alert" className="pq-aviso erro">
      <div>
        <strong>{titulo}</strong>
        <p className="muted">{detalhe}</p>
      </div>
      {aoTentarDeNovo && (
        <button type="button" className="btn ghost sm" onClick={aoTentarDeNovo}>
          Tentar de novo
        </button>
      )}
    </div>
  );
}

const rotuloDoTipo = (tipo: string | null) =>
  tipo && (TIPOS_NEGOCIO as readonly string[]).includes(tipo)
    ? ROTULO_TIPO[tipo as TipoNegocio]
    : (tipo ?? "—");

function Celulas({ item }: { item: ItemDaPrevia }) {
  const { candidato, resolucao } = item;
  return (
    <>
      <th scope="row">
        {candidato.nome ?? "Sem nome"}
        <span className="mono pq-id">{item.identidade}</span>
      </th>
      <td>{candidato.fonte.toUpperCase()}</td>
      <td>{candidato.municipio_nome ?? "—"}</td>
      <td>{rotuloDoTipo(candidato.tipo_negocio)}</td>
      <td>
        <EstadoTag rotulo={ROTULO_SITUACAO[resolucao.situacao]} />
      </td>
    </>
  );
}

const CABECALHO = [
  "Candidato",
  "Fonte",
  "Município",
  "Tipo de negócio",
  "Situação",
];

function Tabela({
  legenda,
  itens,
  manual,
  selecionados,
  aoAlternar,
}: {
  legenda: string;
  itens: readonly ItemDaPrevia[];
  manual: boolean;
  selecionados?: ReadonlySet<string>;
  aoAlternar?: (identidade: string, marcado: boolean) => void;
}) {
  return (
    <div className="card pq-tabela">
      <table aria-label={legenda}>
        <thead>
          <tr>
            {manual && (
              <th scope="col">
                <span className="sr-only">Selecionar</span>
              </th>
            )}
            {CABECALHO.map((c) => (
              <th key={c} scope="col">
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {itens.map((item) => {
            const id = item.identidade;
            return (
              <tr key={id}>
                {manual && (
                  <td>
                    <input
                      type="checkbox"
                      aria-label={`Selecionar ${item.candidato.nome ?? id}`}
                      checked={selecionados?.has(id) ?? false}
                      onChange={(e) => aoAlternar?.(id, e.target.checked)}
                    />
                  </td>
                )}
                <Celulas item={item} />
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Resumo({
  previa,
  plano,
}: {
  previa: PaginaDaPrevia;
  plano: QueryPlan;
}) {
  const { contagens } = previa;
  const situacao =
    previa.total >= plano.meta
      ? "Meta atingida."
      : previa.orcamento_esgotado
        ? "Resultado parcial: o orçamento acabou antes da meta."
        : "Resultado parcial: as fontes acabaram antes da meta.";
  const porCodigo = new Map<string, number>();
  for (const r of previa.recusas)
    porCodigo.set(r.codigo, (porCodigo.get(r.codigo) ?? 0) + 1);
  const recusas = [...porCodigo].map(
    ([codigo, n]) => `${n} com ${MOTIVO_DA_RECUSA[codigo] ?? codigo}`,
  );
  return (
    <div className="pq-resumo">
      <p>
        <strong>
          {previa.total} de {plano.meta} candidatos
        </strong>{" "}
        (alvo). {situacao}
      </p>
      <p className="muted">
        {contagens.lidos} de até {plano.orcamento} registros lidos
        {contagens.excluidos > 0 && `; ${contagens.excluidos} excluídos`}
        {contagens.fora_do_escopo > 0 &&
          `; ${contagens.fora_do_escopo} fora do escopo`}
        {recusas.length > 0 && `; recusados: ${recusas.join(", ")}`}.
      </p>
    </div>
  );
}

function Ambiguos({
  itens,
  total,
}: {
  itens: readonly ItemDaPrevia[];
  total: number;
}) {
  return (
    <section aria-labelledby="pq-ambiguos" className="pq-ambiguos">
      <h3 id="pq-ambiguos">Ambíguos ({total})</h3>
      {total > itens.length && (
        <p className="muted">
          A prévia mostra os primeiros {itens.length} ambíguos.
        </p>
      )}
      <p className="muted">
        Mais de uma empresa do Workspace tem a mesma raiz de CNPJ. Esses
        candidatos não entram na prévia nem na seleção e esperam a revisão
        humana.
      </p>
      <Tabela legenda="Candidatos ambíguos" itens={itens} manual={false} />
    </section>
  );
}

function Paginacao({
  pagina,
  paginas,
  inicio,
  fim,
  total,
  carregando,
  temProxima,
  aoVoltar,
  aoAvancar,
}: {
  pagina: number;
  paginas: number;
  inicio: number;
  fim: number;
  total: number;
  carregando: boolean;
  temProxima: boolean;
  aoVoltar: () => void;
  aoAvancar: () => void;
}) {
  // aria-disabled, e não disabled: o botão apertado não perde o foco ao chegar na última página.
  return (
    <nav aria-label="Paginação da prévia" className="pq-paginacao">
      <button
        type="button"
        className="btn ghost sm"
        aria-disabled={pagina === 1 || carregando}
        onClick={aoVoltar}
      >
        Página anterior
      </button>
      <span role="status">
        Página {pagina} de {paginas} (candidatos {inicio}–{fim} de {total})
      </span>
      <button
        type="button"
        className="btn ghost sm"
        aria-disabled={!temProxima || carregando}
        onClick={aoAvancar}
      >
        Próxima página
      </button>
    </nav>
  );
}

export function ProspectarPrevia({
  id,
  plano,
  manual,
  selecionados,
  aoAlternar,
  aoEditar,
}: {
  id: string;
  plano: QueryPlan;
  manual: boolean;
  selecionados: ReadonlySet<string>;
  aoAlternar: (identidade: string, marcado: boolean) => void;
  aoEditar: () => void;
}) {
  const { fonte } = useProspeccao();
  // A página que a pessoa vê é a última que a fonte confirmou: ela guarda juntos o
  // caminho de cursores (um por página visitada), o número da página e os itens.
  // O `alvo` é a página pedida; só vira a confirmada quando a resposta chega, então
  // a falha numa página não deixa número e itens em páginas diferentes (L-081).
  const [confirmada, setConfirmada] = useState<Pagina | null>(null);
  const [alvo, setAlvo] = useState<{ cursores: Cursores }>({
    cursores: [null],
  });
  const [erro, setErro] = useState<ErroFonte | Error | null>(null);
  const [carregando, setCarregando] = useState(true);

  useEffect(() => {
    let ativo = true;
    setCarregando(true);
    fonte
      .lerPrevia(id, {
        tamanho: TAMANHO_DA_PAGINA,
        apos: alvo.cursores[alvo.cursores.length - 1],
      })
      .then((previa) => {
        if (!ativo) return;
        setConfirmada({ cursores: alvo.cursores, previa });
        setErro(null);
      })
      .catch((e: unknown) => {
        if (ativo)
          setErro(e instanceof Error ? e : new Error("Erro desconhecido."));
      })
      .finally(() => {
        if (ativo) setCarregando(false);
      });
    return () => {
      ativo = false;
    };
  }, [fonte, id, alvo]);

  const previa = confirmada?.previa ?? null;
  const pagina = confirmada?.cursores.length ?? 1;
  const tentarDeNovo = () => {
    // Cursor de outra versão da prévia não volta a valer: recomeça da primeira página.
    if (erro instanceof ErroFonte && erro.codigo === "cursor_invalido")
      setAlvo({ cursores: [null] });
    else setAlvo({ cursores: alvo.cursores });
  };
  // Voltar e avançar partem da página confirmada, não da pedida: sem resposta, não anda.
  const ir = (cursores: Cursores) => {
    if (!carregando) setAlvo({ cursores });
  };

  const inicio = (pagina - 1) * TAMANHO_DA_PAGINA + 1;
  return (
    <section
      aria-labelledby="pq-previa"
      className="pq-previa"
      aria-busy={carregando}
    >
      <h2 id="pq-previa">Prévia dos candidatos</h2>
      {carregando && !previa && (
        <p role="status" className="muted">
          Carregando a prévia…
        </p>
      )}
      {erro && (
        <AvisoDaPagina
          titulo={
            previa
              ? "Não foi possível carregar esta página da prévia."
              : "Não foi possível carregar a prévia."
          }
          detalhe={
            previa
              ? `${erro.message} Você continua na página ${pagina}.`
              : erro.message
          }
          aoTentarDeNovo={tentarDeNovo}
        />
      )}
      {previa && (
        <>
          <Resumo previa={previa} plano={plano} />
          {previa.avisos.length > 0 && (
            <section aria-label="Avisos da descoberta" className="pq-aviso">
              <div>
                <strong>Avisos da descoberta</strong>
                <ul>
                  {previa.avisos.map((a) => (
                    <li key={a}>{textoDoAviso(a)}</li>
                  ))}
                </ul>
              </div>
            </section>
          )}
          {previa.total === 0 ? (
            <div className="empty-state">
              <h3>Nenhum candidato encontrado</h3>
              <p>
                {previa.total_ambiguos > 0
                  ? "Nenhum candidato pode ser promovido; veja os ambíguos abaixo."
                  : "Amplie os filtros, mude o escopo ou aumente o orçamento."}
              </p>
              <button type="button" className="btn ghost sm" onClick={aoEditar}>
                Editar plano
              </button>
            </div>
          ) : (
            <>
              <Tabela
                legenda="Candidatos da prévia"
                itens={previa.itens}
                manual={manual}
                selecionados={selecionados}
                aoAlternar={aoAlternar}
              />
              <Paginacao
                pagina={pagina}
                paginas={Math.max(
                  1,
                  Math.ceil(previa.total / TAMANHO_DA_PAGINA),
                )}
                inicio={inicio}
                fim={inicio + previa.itens.length - 1}
                total={previa.total}
                carregando={carregando}
                temProxima={previa.proximo !== null}
                aoVoltar={() => {
                  if (confirmada && pagina > 1)
                    ir(confirmada.cursores.slice(0, -1));
                }}
                aoAvancar={() => {
                  if (confirmada && previa.proximo !== null)
                    ir([...confirmada.cursores, previa.proximo]);
                }}
              />
            </>
          )}
          {previa.total_ambiguos > 0 && (
            <Ambiguos itens={previa.ambiguos} total={previa.total_ambiguos} />
          )}
        </>
      )}
    </section>
  );
}
