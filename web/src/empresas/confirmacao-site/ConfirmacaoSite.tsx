import { type FormEvent, useEffect, useId, useRef, useState } from "react";
import { dia } from "../rotulos";
import { Campos, type Texto } from "./Campos";
import { Comparacao } from "./Comparacao";
import {
  confirmarSite,
  consultarSite,
  desfazerConfirmacao,
  ErroDeConfirmacao,
  type SituacaoDoSite,
  type TrechoDoSite,
} from "./fonte";
import {
  type Cadastro,
  impedimento,
  mesmaEscolha,
  permitido,
} from "./identidade";
import "./confirmacao.css";

export interface Props {
  /** A unidade (`establishment_id`). */
  alvoId: string;
  cadastro: Cadastro;
  /** Com mais de uma unidade na tela, qual é esta ("Unidade 2"). */
  unidade?: string;
  /** O que os outros gates ainda pedem, segundo a página. */
  pendencias?: readonly string[];
  /** O resultado gravado do gate de identidade desta unidade, por oferta. */
  identidadeNosGates?: readonly string[];
  /** Se a leitura de sites está ligada; nulo quando não se sabe. */
  leitura?: boolean | null;
  /** A situação da empresa mudou: a página deve reler a dela. */
  aoMudar: () => void;
}

const vazio = { nome: "", motivo: "" };

function Registro({
  dados,
}: {
  dados: NonNullable<SituacaoDoSite["confirmacao"]>;
}) {
  return (
    <div className="site-registro">
      <h4>
        Site confirmado por {dados.confirmado_por} em{" "}
        <time dateTime={dados.em}>{dia(dados.em)}</time>
      </h4>
      <strong>{dados.dominio}</strong>
      <p>{dados.motivo}</p>
      {dados.trecho && <blockquote>{dados.trecho}</blockquote>}
    </div>
  );
}

function avisoDaMudanca(
  antes: SituacaoDoSite,
  depois: SituacaoDoSite,
  escolha: TrechoDoSite | null,
) {
  const inicio = "Situação atualizada. ";
  if (depois.confirmacao && !antes.confirmacao)
    return `${inicio}O site já foi confirmado.`;
  if (antes.confirmacao && !depois.confirmacao)
    return `${inicio}A confirmação deixou de valer.`;
  if (antes.confirmacao?.id !== depois.confirmacao?.id)
    return `${inicio}Há outra confirmação em vigor.`;
  if (!depois.confirmacao && impedimento(depois)) return inicio.trimEnd();
  if (escolha && !mesmaEscolha(depois, escolha))
    return (
      inicio +
      "O trecho mudou ou deixou de estar disponível. Escolha novamente."
    );
  return `${inicio}Confira os dados antes de tentar novamente.`;
}

/** 404 e 409: o que a tela mostra já não é o que o servidor tem. */
function mudouNoServidor(erro: unknown) {
  return (
    erro instanceof ErroDeConfirmacao &&
    (erro.status === 404 || erro.status === 409)
  );
}

function mensagemDaFalha(erro: unknown) {
  return erro instanceof ErroDeConfirmacao
    ? erro.message
    : "Não foi possível verificar o resultado. Confira a conexão e tente novamente.";
}

function useSituacao({ alvoId, aoMudar }: Props) {
  const [atual, setAtual] = useState<SituacaoDoSite | null>(null);
  const [falha, falhar] = useState("");
  const [escolha, escolher] = useState<TrechoDoSite | null>(null);
  const [texto, editar] = useState<Texto>(vazio);
  const [anterior, guardar] = useState<Texto | null>(null);
  const [aviso, avisar] = useState("");
  const [ocupado, ocupar] = useState(false);
  const pedido = useRef(false);
  const vivo = useRef(false);
  const status = useRef<HTMLParagraphElement>(null);

  function receber(nova: SituacaoDoSite, gravou: boolean) {
    const outra = atual && atual.confirmacao?.id !== nova.confirmacao?.id;
    if (gravou) guardar(null);
    else if (outra) {
      if (texto.nome || texto.motivo) guardar(texto);
      editar(vazio);
    }
    escolher(
      gravou || atual?.dominio !== nova.dominio
        ? null
        : mesmaEscolha(nova, escolha),
    );
    setAtual(nova);
  }

  /** Falso quando a leitura falhou ou o bloco já saiu da tela. */
  async function ler(gravou = false) {
    try {
      const nova = await consultarSite(alvoId);
      if (!vivo.current) return null;
      falhar("");
      receber(nova, gravou);
      return nova;
    } catch (erro) {
      if (vivo.current) falhar(mensagemDaFalha(erro));
      return null;
    }
  }

  /** `recusa` é o motivo dado pelo servidor: a releitura nem sempre o explica. */
  async function atualizar(recusa = "") {
    const nova = await ler();
    const mudanca = nova && atual ? avisoDaMudanca(atual, nova, escolha) : "";
    const mensagem = [recusa, mudanca].filter(Boolean).join(" ");
    if (mensagem) avisar(mensagem);
  }

  const alvo = atual?.confirmacao?.id ?? escolha?.evidence_id;
  const disponivel = Boolean(atual?.confirmacao || atual?.pode_confirmar);
  const valido = disponivel && permitido(texto.nome, texto.motivo, alvo);

  function escrever() {
    const pessoa = {
      nome: texto.nome.trim(),
      motivo: texto.motivo.trim(),
    };
    return atual?.confirmacao
      ? desfazerConfirmacao(alvo ?? "", pessoa)
      : confirmarSite({
          alvo_id: alvoId,
          evidence_id: alvo ?? "",
          ...pessoa,
        });
  }

  async function gravar() {
    const resultado = atual?.confirmacao
      ? "Confirmação desfeita."
      : "Confirmação registrada.";
    avisar("Salvando…");
    try {
      await escrever();
    } catch (erro) {
      if (!vivo.current) return;
      const mensagem = mensagemDaFalha(erro);
      if (!mudouNoServidor(erro)) return avisar(mensagem);
      avisar("A situação mudou. Atualizando…");
      aoMudar();
      return atualizar(mensagem);
    }
    if (!vivo.current) return;
    // Gravado: o rascunho já cumpriu o papel e não pode ser reenviado.
    editar(vazio);
    guardar(null);
    avisar(`${resultado} Atualizando situação…`);
    aoMudar();
    const nova = await ler(true);
    avisar(
      nova ? resultado : `${resultado} Não foi possível atualizar a situação.`,
    );
  }

  /** Um pedido por vez. */
  async function executar(acao: () => Promise<unknown>) {
    if (pedido.current) return;
    pedido.current = true;
    ocupar(true);
    await acao();
    pedido.current = false;
    if (vivo.current) ocupar(false);
  }

  // biome-ignore lint/correctness/useExhaustiveDependencies: só na montagem; a troca de unidade remonta o bloco.
  useEffect(() => {
    vivo.current = true;
    void executar(() => ler());
    return () => {
      vivo.current = false;
    };
  }, []);

  useEffect(() => {
    if (aviso && !ocupado) status.current?.focus();
  }, [aviso, ocupado]);

  function enviar(e: FormEvent) {
    e.preventDefault();
    if (valido && !falha) void executar(gravar);
  }

  return {
    atual,
    falha,
    escolha,
    escolher,
    texto,
    editar,
    anterior,
    aviso,
    status,
    ocupado,
    disponivel,
    valido,
    enviar,
    tentar: () => executar(atualizar),
  };
}

type Estado = ReturnType<typeof useSituacao>;

function Rascunho({ texto }: { texto: Texto | null }) {
  if (!texto || !(texto.nome || texto.motivo)) return null;
  return (
    <details>
      <summary>Texto não enviado</summary>
      <input
        className="input"
        aria-label="Nome anterior"
        readOnly
        value={texto.nome}
      />
      <textarea
        className="input"
        aria-label="Motivo anterior"
        readOnly
        value={texto.motivo}
      />
    </details>
  );
}

function Formulario({
  s,
  atual,
  cadastro,
}: {
  s: Estado;
  atual: SituacaoDoSite;
  cadastro: Cadastro;
}) {
  const registro = atual.confirmacao;
  return (
    <form onSubmit={s.enviar} autoComplete="off">
      <fieldset disabled={s.ocupado || Boolean(s.falha)}>
        <legend>
          {registro
            ? "Desfazer a confirmação do site"
            : "O site não mostra o CNPJ. Este site é desta empresa?"}
        </legend>
        {registro ? (
          <p className="site-aviso">
            Ao desfazer, a empresa deixa de estar pronta se dependia desta
            confirmação.
          </p>
        ) : (
          <Comparacao
            cadastro={cadastro}
            situacao={atual}
            escolha={s.escolha}
            escolher={s.escolher}
          />
        )}
        <Campos texto={s.texto} editar={s.editar} />
        <button
          type="submit"
          onClick={(evento) => {
            // A resposta pode chegar antes do segundo clique do mesmo gesto.
            if (evento.detail > 1) evento.preventDefault();
          }}
          disabled={!s.valido}
          className={registro ? "btn danger" : "btn"}
        >
          {registro ? "Desfazer confirmação" : "Confirmar site"}
        </button>
      </fieldset>
    </form>
  );
}

function Pendencias({ itens }: { itens: readonly string[] }) {
  if (itens.length === 0) return null;
  return (
    <div>
      <h4>O que ainda falta</h4>
      <ul>
        {itens.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </div>
  );
}

/** Sem confirmação, um destes também desmente o gate que diz "Passou". */
const SEM_PROVA = new Set(["leitura_vencida", "sem_trecho"]);

/** Quem grava os gates é a análise: sem a leitura de sites, ela não roda (issue 492). */
function quandoMudam(leitura: boolean | null) {
  if (leitura === null)
    return "Com a leitura de sites ligada, a mudança pode levar até 30 segundos; com ela desligada, só depois de ligada.";
  return leitura
    ? "A mudança pode levar até 30 segundos: recarregue a página para conferir."
    : "Eles só mudam depois que a leitura de sites for ligada.";
}

/** Os gates são gravados pela análise, que pode rodar depois da confirmação. */
function Atraso({
  atual,
  identidades,
  leitura,
}: {
  atual: SituacaoDoSite;
  identidades: readonly string[];
  leitura: boolean | null;
}) {
  const desmentido =
    atual.pode_confirmar || SEM_PROVA.has(atual.impedimento ?? "");
  const atrasados = identidades.some((resultado) =>
    atual.confirmacao
      ? resultado !== "passou"
      : desmentido && resultado === "passou",
  );
  if (!atrasados) return null;
  return (
    <p className="muted">
      Os gates acima ainda não refletem esta situação do site.{" "}
      {quandoMudam(leitura)}
    </p>
  );
}

function Painel(props: Props) {
  const titulo = useId();
  const s = useSituacao(props);
  const { atual } = s;
  const porque = atual && !s.disponivel ? impedimento(atual) : "";
  return (
    <section className="site-confirmacao" aria-labelledby={titulo}>
      <h3 id={titulo}>
        {["Identidade do site", props.unidade].filter(Boolean).join(" · ")}
      </h3>
      {!atual && !s.falha && <p>Carregando a situação do site…</p>}
      {atual?.confirmacao && (
        <>
          <Registro dados={atual.confirmacao} />
          <Pendencias itens={props.pendencias ?? []} />
        </>
      )}
      {atual && (
        <Atraso
          atual={atual}
          identidades={props.identidadeNosGates ?? []}
          leitura={props.leitura ?? null}
        />
      )}
      <p
        ref={s.status}
        role="status"
        aria-live="polite"
        aria-atomic="true"
        tabIndex={-1}
      >
        {[s.aviso, porque].filter(Boolean).join(" ")}
      </p>
      {s.falha && (
        <>
          <p role="alert">{s.falha}</p>
          <button
            type="button"
            className="btn ghost"
            disabled={s.ocupado}
            onClick={s.tentar}
          >
            Tentar de novo
          </button>
        </>
      )}
      <Rascunho texto={s.anterior ?? (s.disponivel ? null : s.texto)} />
      {atual && s.disponivel && (
        <Formulario s={s} atual={atual} cadastro={props.cadastro} />
      )}
    </section>
  );
}

export function ConfirmacaoSite(props: Props) {
  return <Painel key={props.alvoId} {...props} />;
}
