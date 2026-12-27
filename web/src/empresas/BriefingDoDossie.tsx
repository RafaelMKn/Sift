import { type FormEvent, useState } from "react";
import {
  type Afirmacao,
  type Analise,
  type Dossie,
  editarBriefing,
  type Briefing as Versao,
} from "./dossie";
import { Evidencias } from "./Evidencias";
import { dia, TEXTO_BLOQUEADO } from "./rotulos";
import { rotuloDoCampo } from "./rotulosDoDossie";

/** O servidor já escreve "Hipótese: …"; a tela não depende disso para marcar. */
const comoHipotese = (texto: string) =>
  texto.startsWith("Hipótese:") ? texto : `Hipótese: ${texto}`;

function Conteudo({
  versao,
  afirmacoes,
}: {
  versao: Versao;
  afirmacoes: readonly Afirmacao[];
}) {
  return (
    <>
      {versao.fatos.length > 0 && (
        <ul className="emp-itens">
          {versao.fatos.map((f) => (
            <li key={f.claim_id} data-claim={f.claim_id}>
              <p className="emp-texto">
                {rotuloDoCampo(f.campo)}:{" "}
                {f.contato_bloqueado
                  ? TEXTO_BLOQUEADO
                  : (f.valor ?? "valor restrito")}
              </p>
              {f.contraindica && (
                <p className="muted">Contraindica a oferta.</p>
              )}
              {f.corrigido_depois && (
                <p className="muted">Corrigido depois desta versão.</p>
              )}
              <Evidencias
                de={`fato do briefing, ${rotuloDoCampo(f.campo)}, versão ${versao.versao}`}
                evidencias={
                  afirmacoes.find((a) => a.claim_id === f.claim_id)
                    ?.evidencias ?? []
                }
              />
            </li>
          ))}
        </ul>
      )}
      {versao.hipoteses.map((h) => (
        <p key={h} className="emp-texto" data-tipo="hipotese">
          {comoHipotese(h)}
        </p>
      ))}
      {versao.perguntas.map((p) => (
        <p key={p} className="emp-texto" data-tipo="pergunta">
          Pergunta: {p}
        </p>
      ))}
      {versao.edicoes.map((e) => (
        <div key={`${e.em}-${e.autor}`}>
          <p className="emp-texto">{e.texto}</p>
          <p className="emp-procedencia">
            Editado por {e.autor} em <time dateTime={e.em}>{dia(e.em)}</time> ·
            motivo: {e.motivo}
          </p>
        </div>
      ))}
    </>
  );
}

const VAZIO = { autor: "", motivo: "", texto: "" };
const CAMPOS = [
  ["autor", "Autor", 200],
  ["motivo", "Motivo", 1000],
] as const;

function Edicao({
  empresa,
  oportunidade,
  aoEditar,
}: {
  empresa: string;
  oportunidade: string;
  aoEditar: (novo: Dossie) => void;
}) {
  const [pedido, setPedido] = useState(VAZIO);
  const [enviando, setEnviando] = useState(false);
  const [aviso, setAviso] = useState<{ erro: boolean; texto: string } | null>(
    null,
  );

  async function enviar(evento: FormEvent) {
    evento.preventDefault();
    if (enviando) return;
    setEnviando(true);
    setAviso(null);
    try {
      aoEditar(await editarBriefing(empresa, oportunidade, pedido));
      setPedido(VAZIO);
      setAviso({ erro: false, texto: "Nova versão gravada." });
    } catch (e) {
      setAviso({ erro: true, texto: (e as Error).message });
    } finally {
      setEnviando(false);
    }
  }

  return (
    <form className="emp-edicao" onSubmit={enviar}>
      <h4>Editar o briefing</h4>
      {CAMPOS.map(([nome, rotulo, limite]) => (
        <label key={nome}>
          {rotulo}
          <input
            className="input"
            required
            maxLength={limite}
            value={pedido[nome]}
            onChange={(e) => setPedido({ ...pedido, [nome]: e.target.value })}
          />
        </label>
      ))}
      <label>
        Texto
        <textarea
          className="input"
          required
          rows={4}
          value={pedido.texto}
          onChange={(e) => setPedido({ ...pedido, texto: e.target.value })}
        />
      </label>
      <div className="emp-acoes">
        <button type="submit" className="btn" aria-disabled={enviando}>
          Gravar nova versão
        </button>
      </div>
      {aviso && <p role={aviso.erro ? "alert" : "status"}>{aviso.texto}</p>}
    </form>
  );
}

/** O briefing vigente, as versões anteriores e, quando liberada, a edição. */
export function Briefing({
  empresa,
  analises,
  afirmacoes,
  editavel,
  aoEditar,
}: {
  empresa: string;
  analises: readonly Analise[];
  afirmacoes: readonly Afirmacao[];
  editavel: boolean;
  aoEditar: (novo: Dossie) => void;
}) {
  const vigente = analises.at(-1);
  if (!vigente) return null;
  const anteriores = analises.slice(0, -1).reverse();
  return (
    <div className="emp-analise">
      <h4>Briefing · versão {vigente.briefing.versao}</h4>
      <Conteudo versao={vigente.briefing} afirmacoes={afirmacoes} />
      {anteriores.length > 0 && (
        <details>
          <summary>Análises anteriores ({anteriores.length})</summary>
          {anteriores.map((a) => (
            <div key={a.oportunidade_id} className="emp-analise">
              <h4>
                Análise de{" "}
                <time dateTime={a.criada_em}>{dia(a.criada_em)}</time> · versão{" "}
                {a.briefing.versao}
              </h4>
              <Conteudo versao={a.briefing} afirmacoes={afirmacoes} />
            </div>
          ))}
        </details>
      )}
      {editavel ? (
        <Edicao
          empresa={empresa}
          oportunidade={vigente.oportunidade_id}
          aoEditar={aoEditar}
        />
      ) : (
        <p className="muted">
          A edição está desligada: falta comprovar que o texto escrito pode ser
          apagado por completo.
        </p>
      )}
    </div>
  );
}
