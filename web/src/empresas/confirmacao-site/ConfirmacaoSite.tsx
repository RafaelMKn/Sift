import {
  type FormEvent,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { dia } from "../rotulos";
import { Campos, type Texto } from "./Campos";
import { Comparacao } from "./Comparacao";
import { confirmarSite, desfazerConfirmacao, ErroDeConfirmacao } from "./fonte";
import {
  chave,
  impedimento,
  type LeituraSite,
  mesmaEscolha,
  type Props,
  permitido,
} from "./identidade";
import "./confirmacao.css";

type Trecho = LeituraSite["trechos"][number];
const vazio = { nome: "", motivo: "" };

function Registro({
  dados,
}: {
  dados: NonNullable<LeituraSite["confirmacao"]>;
}) {
  return (
    <div className="site-registro">
      <h3>
        Site confirmado por {dados.confirmado_por} em{" "}
        <time dateTime={dados.em}>{dia(dados.em)}</time>
      </h3>
      <strong>{dados.dominio}</strong>
      <p>{dados.motivo}</p>
      <blockquote>{dados.trecho}</blockquote>
    </div>
  );
}

function avisoDaMudanca(
  antes: LeituraSite,
  depois: LeituraSite,
  escolha: Trecho | null,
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

function useSituacao({ leitura, reler }: Props) {
  const [origem, setOrigem] = useState(leitura);
  const [atual, setAtual] = useState(leitura);
  const [escolha, escolher] = useState<Trecho | null>(null);
  const [texto, editar] = useState<Texto>(vazio);
  const [anterior, guardar] = useState<Texto | null>(null);
  const [aviso, avisar] = useState("");
  const [ocupado, ocupar] = useState(false);
  const [desatualizado, exigirLeitura] = useState(false);
  const pedido = useRef<LeituraSite | null>(null);
  const status = useRef<HTMLParagraphElement>(null);

  function receber(nova: LeituraSite, sucesso = false) {
    if (sucesso || atual.confirmacao?.id !== nova.confirmacao?.id) {
      if (sucesso) guardar(null);
      if (!sucesso && (texto.nome || texto.motivo)) guardar(texto);
      editar(vazio);
    }
    escolher(
      sucesso || atual.dominio !== nova.dominio
        ? null
        : mesmaEscolha(nova, escolha),
    );
    setAtual(nova);
    exigirLeitura(false);
  }

  // A página também pode substituir a leitura enquanto a pessoa escreve.
  if (origem !== leitura) {
    setOrigem(leitura);
    receber(leitura);
    ocupar(false);
    avisar(avisoDaMudanca(atual, leitura, escolha));
  }
  useLayoutEffect(
    () => () => {
      if (pedido.current === leitura) pedido.current = null;
    },
    [leitura],
  );
  useLayoutEffect(() => {
    if (aviso && !ocupado) status.current?.focus();
  }, [aviso, ocupado]);

  const alvo = atual.confirmacao?.id ?? escolha?.evidence_id;
  const disponivel = Boolean(atual.confirmacao) || !impedimento(atual);
  const valido = disponivel && permitido(texto.nome, texto.motivo, alvo);

  function gravar() {
    const pessoa = {
      nome: texto.nome.trim(),
      motivo: texto.motivo.trim(),
    };
    return atual.confirmacao
      ? desfazerConfirmacao(alvo ?? "", pessoa)
      : confirmarSite({
          alvo_id: atual.establishment_id,
          evidence_id: alvo ?? "",
          ...pessoa,
        });
  }

  async function gravarOuReler(soLeitura: boolean) {
    if (soLeitura) return { nova: await reler(), releu: true, gravou: false };
    try {
      await gravar();
    } catch (erro) {
      if (!mudouNoServidor(erro) || pedido.current !== leitura) throw erro;
      exigirLeitura(true);
      avisar("A situação mudou. Atualizando…");
      return { nova: await reler(), releu: true, gravou: false };
    }
    if (pedido.current !== leitura) return null;
    // Gravado: o rascunho já cumpriu o papel e não pode ser reenviado.
    editar(vazio);
    guardar(null);
    exigirLeitura(true);
    avisar(`${resultado()} Atualizando situação…`);
    try {
      return { nova: await reler(), releu: false, gravou: true };
    } catch {
      throw new ErroDeConfirmacao(
        `${resultado()} Não foi possível atualizar a situação.`,
      );
    }
  }

  function resultado() {
    return atual.confirmacao
      ? "Confirmação desfeita."
      : "Confirmação registrada.";
  }

  function concluir(nova: LeituraSite, gravou: boolean) {
    if (chave(nova) !== chave(atual)) {
      exigirLeitura(true);
      avisar(
        "A resposta pertence a outra empresa ou unidade. Atualize a situação.",
      );
      return;
    }
    receber(nova, gravou);
    avisar(
      gravou
        ? `${resultado()} Situação da empresa: ${nova.situacao}.`
        : avisoDaMudanca(atual, nova, escolha),
    );
  }

  async function executar(soLeitura: boolean) {
    if (pedido.current) return;
    pedido.current = leitura;
    ocupar(true);
    avisar(soLeitura ? "Atualizando situação…" : "Salvando…");
    try {
      const lido = await gravarOuReler(soLeitura);
      if (lido && pedido.current === leitura) concluir(lido.nova, lido.gravou);
    } catch (erro) {
      if (pedido.current === leitura) avisar(mensagemDaFalha(erro));
    } finally {
      if (pedido.current === leitura) {
        pedido.current = null;
        ocupar(false);
      }
    }
  }

  function enviar(e: FormEvent) {
    e.preventDefault();
    if (valido && !desatualizado && !ocupado) void executar(false);
  }

  return {
    atual,
    escolha,
    escolher,
    texto,
    editar,
    anterior,
    aviso,
    status,
    ocupado,
    desatualizado,
    disponivel,
    valido,
    enviar,
    atualizar: () => executar(true),
  };
}

function Painel(props: Props) {
  const titulo = useId();
  const s = useSituacao(props);
  const { atual } = s;
  const registro = atual.confirmacao;
  const rascunho = s.anterior ?? (!s.disponivel ? s.texto : null);
  return (
    <section className="card site-confirmacao" aria-labelledby={titulo}>
      <h2 id={titulo}>Identidade do site</h2>
      <p>
        Situação da empresa · <strong>{atual.situacao}</strong>
      </p>
      {atual.impedimentos.length > 0 && (
        <div>
          <h3>O que ainda falta</h3>
          <ul>
            {atual.impedimentos.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      )}
      {registro && <Registro dados={registro} />}
      <p
        ref={s.status}
        role="status"
        aria-live="polite"
        aria-atomic="true"
        tabIndex={-1}
      >
        {[s.aviso, !s.disponivel && impedimento(atual)]
          .filter(Boolean)
          .join(" ")}
      </p>
      {s.desatualizado && (
        <button
          type="button"
          className="btn ghost"
          disabled={s.ocupado}
          onClick={s.atualizar}
        >
          Atualizar situação
        </button>
      )}
      {rascunho && (rascunho.nome || rascunho.motivo) && (
        <details>
          <summary>Texto não enviado</summary>
          <input
            className="input"
            aria-label="Nome anterior"
            readOnly
            value={rascunho.nome}
          />
          <textarea
            className="input"
            aria-label="Motivo anterior"
            readOnly
            value={rascunho.motivo}
          />
        </details>
      )}
      {s.disponivel && (
        <form onSubmit={s.enviar} autoComplete="off">
          <fieldset disabled={s.ocupado || s.desatualizado}>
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
                leitura={atual}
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
      )}
    </section>
  );
}

export function ConfirmacaoSite(props: Props) {
  return <Painel key={chave(props.leitura)} {...props} />;
}
