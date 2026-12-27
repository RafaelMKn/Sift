/** O briefing de um Lead acionável, sem sair da lista. Só leitura (issue 330). */
import { useId } from "react";
import { Link } from "react-router-dom";
import { type Briefing, carregarDossie, type Dossie } from "../empresas/dossie";
import { dia, TEXTO_BLOQUEADO } from "../empresas/rotulos";
import { rotuloDoCampo } from "../empresas/rotulosDoDossie";
import { useCarregar } from "../hooks";
import type { Alvo } from "./tipos";
import { type Destino, useDialogoModal } from "./useDialogoModal";
import "./Listas.css";

/**
 * O par exato de oferta e unidade, sem cair em outra. A análise vigente é a
 * última na ordem do servidor, qualquer que seja a data.
 */
function vigente(dossie: Dossie, ofertaId: string, alvo: Alvo) {
  const unidade = alvo.alvo_tipo === "establishment" ? alvo.alvo_id : null;
  return dossie.ofertas
    .find((o) => o.oferta_id === ofertaId && o.establishment_id === unidade)
    ?.analises.at(-1)?.briefing;
}

/** O servidor já escreve "Hipótese: …"; a tela não depende disso para marcar. */
const comoHipotese = (texto: string) =>
  texto.startsWith("Hipótese:") ? texto : `Hipótese: ${texto}`;

/** Dois textos iguais são duas linhas: a ordem entra na chave. */
const comChave = <T,>(itens: T[]): [string, T][] =>
  itens.map((item, ordem) => [String(ordem), item]);

function Conteudo({ versao }: { versao: Briefing }) {
  return (
    <>
      <p className="muted">
        Versão {versao.versao} · {dia(versao.criado_em)}
      </p>
      {versao.fatos.length > 0 && (
        <ul>
          {versao.fatos.map((f) => (
            <li key={f.claim_id}>
              {rotuloDoCampo(f.campo)}:{" "}
              {f.contato_bloqueado
                ? TEXTO_BLOQUEADO
                : (f.valor ?? "informação restrita")}
              {f.contraindica && " (contraindica a oferta)"}
              {f.corrigido_depois && " (corrigido depois desta versão)"}
            </li>
          ))}
        </ul>
      )}
      {comChave(versao.hipoteses).map(([chave, h]) => (
        <p key={chave}>{comoHipotese(h)}</p>
      ))}
      {comChave(versao.perguntas).map(([chave, p]) => (
        <p key={chave}>Pergunta: {p}</p>
      ))}
      {comChave(versao.edicoes).map(([chave, e]) => (
        <div key={chave}>
          <p>{e.texto}</p>
          <p className="muted">
            Editado por {e.autor} em {dia(e.em)} · motivo: {e.motivo}
          </p>
        </div>
      ))}
    </>
  );
}

export function PainelDoBriefing({
  nome,
  empresaId,
  ofertaId,
  alvo,
  destino,
  aoFechar,
}: {
  nome: string;
  empresaId: string;
  ofertaId: string;
  alvo: Alvo;
  /** Recebe o foco se o botão que abriu sumiu numa releitura. */
  destino: Destino;
  aoFechar: () => void;
}) {
  const id = useId();
  const { dialogo, inicial: fechar } = useDialogoModal(destino);
  const { dados, erro, carregando, recarregar } = useCarregar(
    () => carregarDossie(empresaId),
    [empresaId],
  );
  const briefing = dados && vigente(dados, ofertaId, alvo);

  return (
    <dialog
      ref={dialogo}
      className="listas-dialogo listas-briefing"
      aria-labelledby={id}
      onCancel={(e) => {
        e.preventDefault();
        aoFechar();
      }}
      onKeyDown={(e) => {
        if (e.key !== "Escape") return;
        e.preventDefault();
        aoFechar();
      }}
    >
      <h2 id={id}>Briefing: {nome}</h2>
      {carregando && <p role="status">Carregando o briefing…</p>}
      {!carregando && erro && (
        <div className="listas-falha" role="alert">
          <p>Não foi possível carregar o briefing. {erro}</p>
          <button
            type="button"
            className="btn ghost sm"
            onClick={() => {
              // O botão some na releitura: o foco fica no painel.
              fechar.current?.focus();
              recarregar();
            }}
          >
            Tentar de novo
          </button>
        </div>
      )}
      {!carregando &&
        !erro &&
        dados &&
        (briefing ? (
          <Conteudo versao={briefing} />
        ) : (
          <p>Este Lead ainda não tem briefing para a oferta desta lista.</p>
        ))}
      <div className="listas-acoes">
        <Link
          className="btn ghost sm"
          to={`/empresas/${encodeURIComponent(empresaId)}`}
        >
          Ver evidências na empresa
        </Link>
        <button ref={fechar} type="button" className="btn" onClick={aoFechar}>
          Fechar
        </button>
      </div>
    </dialog>
  );
}
