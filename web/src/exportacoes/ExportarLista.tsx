/** Da lista ao CSV: finalidade, prévia, confirmação e resultado (issue 332). */
import { useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useCarregar } from "../hooks";
import { Dialogo } from "../listas/Dialogo";
import { api as listas } from "../listas/fonte";
import type { Lista } from "../listas/tipos";
import { baixar } from "./baixar";
import { api } from "./fonte";
import { contagens } from "./Historico";
import { Grupos } from "./Leads";
import { ResultadoDaGeracao } from "./Resultado";
import {
  COLUNAS,
  FINALIDADES,
  type Finalidade,
  type Item,
  type Previa,
  type Resultado,
  rotulo,
} from "./tipos";
import "./Exportacoes.css";

interface Feito {
  resultado: Resultado;
  nomes: Item[];
  vez: number;
}

/** Cada abertura começa com a marcação de entrega desligada. */
function Confirmar({
  lista,
  previa,
  finalidade,
  destino,
  aoGerar,
  aoFechar,
}: {
  lista: Lista;
  previa: Previa;
  finalidade: Finalidade;
  destino: { current: HTMLElement | null };
  aoGerar: (resultado: Resultado) => void;
  aoFechar: () => void;
}) {
  const [marcar, setMarcar] = useState(false);
  const incluidos = previa.itens.filter((i) => i.incluido);
  return (
    <Dialogo
      titulo="Gerar o arquivo CSV"
      confirmar="Gerar e baixar"
      destino={destino}
      aoFechar={aoFechar}
      aoConfirmar={async () => {
        const resultado = await api
          .gerar({
            list_id: lista.list_id,
            finalidade,
            marcar_entregue: marcar,
            leads: incluidos.map((i) => ({
              alvo_tipo: i.alvo_tipo,
              alvo_id: i.alvo_id,
              oferta_id: lista.oferta_id,
              assinatura: i.assinatura as string,
            })),
          })
          .catch((e) => {
            if (e.codigo !== "falha") throw e;
            throw new Error(
              `${e.message} A exportação pode ter sido gravada: confira o histórico antes de gerar de novo.`,
            );
          });
        if (resultado.arquivo) baixar(resultado.arquivo);
        aoGerar(resultado);
      }}
    >
      <p>
        Gerar o CSV com {incluidos.length}{" "}
        {incluidos.length === 1 ? "Lead" : "Leads"}, para{" "}
        {FINALIDADES[finalidade].toLowerCase()}? Tudo é conferido de novo agora.
      </p>
      <p>O arquivo é baixado neste computador e não é enviado a ninguém.</p>
      <label className="exportar-opcao">
        <input
          type="checkbox"
          checked={marcar}
          onChange={(e) => setMarcar(e.target.checked)}
        />
        Marcar os Leads do arquivo como entregues
      </label>
    </Dialogo>
  );
}

function EscolhaDaFinalidade({
  valor,
  aoMudar,
}: {
  valor: Finalidade | null;
  aoMudar: (valor: Finalidade) => void;
}) {
  return (
    <fieldset className="card listas-secao exportar-finalidade">
      <legend>Finalidade do arquivo</legend>
      {(Object.entries(FINALIDADES) as [Finalidade, string][]).map(
        ([codigo, texto]) => (
          <label key={codigo} className="exportar-opcao">
            <input
              type="radio"
              name="finalidade"
              checked={valor === codigo}
              onChange={() => aoMudar(codigo)}
            />
            {texto}
          </label>
        ),
      )}
    </fieldset>
  );
}

function impedimento(finalidade: Finalidade | null, previa: Previa) {
  if (previa.itens.every((i) => !i.incluido))
    return "Nenhum Lead desta lista pode sair agora. Os motivos estão abaixo.";
  return finalidade === null ? "Escolha a finalidade para gerar." : null;
}

function Conteudo({ lista, previa }: { lista: Lista; previa: Previa }) {
  return (
    <>
      <h3>Colunas do arquivo</h3>
      <p className="muted">São fixas nesta versão.</p>
      <ul className="exportar-colunas">
        {previa.colunas.map((c) => (
          <li key={c} className="tag neutral">
            {rotulo(COLUNAS, c)}
          </li>
        ))}
      </ul>
      <p className="listas-total">
        {contagens(previa)} na lista {lista.nome}.
      </p>
      <Grupos itens={previa.itens} />
    </>
  );
}

function Exportar({ id }: { id: string }) {
  const { dados, erro, carregando, recarregar } = useCarregar(async () => {
    const [lista, previa] = await Promise.all([
      listas.lista(id),
      // Lista sem Lead não tem prévia: o servidor a recusa com `pedido_invalido`.
      api.previa(id).catch((e) => {
        if (e.codigo === "pedido_invalido") return null;
        throw e;
      }),
    ]);
    return { lista, previa };
  }, [id]);
  const [finalidade, setFinalidade] = useState<Finalidade | null>(null);
  const [confirmando, setConfirmando] = useState(false);
  const [feito, setFeito] = useState<Feito | null>(null);
  const titulo = useRef<HTMLHeadingElement>(null);
  const pronto = !carregando && !erro ? dados : null;
  const previa = pronto?.previa ?? null;
  const falta = previa && impedimento(finalidade, previa);

  return (
    <div className="page listas">
      <nav className="listas-voltar" aria-label="Localização">
        <Link to="/listas">Listas</Link>
        <span aria-hidden="true">›</span>
        <Link to={`/listas/${encodeURIComponent(id)}`}>
          {dados?.lista.nome ?? "Lista"}
        </Link>
        <span aria-hidden="true">›</span>
        <span aria-current="page">Exportar</span>
      </nav>
      <header className="page-head">
        <div>
          <h1 ref={titulo} tabIndex={-1}>
            Exportar lista
          </h1>
          <p>Confira o que sai antes de gerar o CSV.</p>
        </div>
        <Link className="btn ghost" to="/exportacoes">
          Histórico de exportações
        </Link>
      </header>
      {carregando && <p role="status">Conferindo os Leads…</p>}
      {!carregando && erro && (
        <div className="card listas-secao listas-falha" role="alert">
          <p>{erro}</p>
          <button
            type="button"
            className="btn ghost"
            onClick={() => {
              titulo.current?.focus();
              recarregar();
            }}
          >
            Tentar de novo
          </button>
        </div>
      )}
      {feito && (
        <ResultadoDaGeracao
          key={feito.vez}
          resultado={feito.resultado}
          nomes={feito.nomes}
        />
      )}
      {pronto && !previa && (
        <p className="card listas-secao" role="status">
          Esta lista não tem Leads para exportar.
        </p>
      )}
      {pronto && previa && (
        <>
          <EscolhaDaFinalidade valor={finalidade} aoMudar={setFinalidade} />
          <section
            className="card listas-secao"
            aria-labelledby="exportar-previa"
          >
            <h2 id="exportar-previa">Prévia</h2>
            <span className="listas-acoes">
              <button
                type="button"
                className="btn"
                aria-disabled={falta !== null}
                onClick={() => falta === null && setConfirmando(true)}
              >
                Gerar CSV
              </button>
              <button
                type="button"
                className="btn ghost"
                onClick={() => {
                  titulo.current?.focus();
                  setFeito(null);
                  recarregar();
                }}
              >
                Atualizar prévia
              </button>
            </span>
            {falta && <p role="status">{falta}</p>}
            <Conteudo lista={pronto.lista} previa={previa} />
          </section>
        </>
      )}
      {pronto && previa && confirmando && finalidade && (
        <Confirmar
          lista={pronto.lista}
          previa={previa}
          finalidade={finalidade}
          destino={titulo}
          aoFechar={() => setConfirmando(false)}
          aoGerar={(resultado) =>
            setFeito((antes) => ({
              resultado,
              nomes: previa.itens,
              vez: (antes?.vez ?? 0) + 1,
            }))
          }
        />
      )}
    </div>
  );
}

/** Uma instância por lista: a prévia nunca é a de outra. */
export default function ExportarLista() {
  const { id = "" } = useParams();
  return <Exportar key={id} id={id} />;
}
