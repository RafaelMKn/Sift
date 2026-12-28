// O que o limiar e o cliente ideal têm em comum: rascunhos, confirmação para ativar e quem ativou.
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Confirmacao } from "./Confirmacao";
import type { ErroDaEstrategia, TipoDaPrevia, VersoesVistas } from "./fonte";
import { Previa, usePrevia, VERSAO_ATIVADA } from "./Previa";
import { useEnvio } from "./useEnvio";

/** Recusa de um campo do formulário, para aparecer junto dele. */
export interface Falha {
  campo: string;
  mensagem: string;
  limpar: () => void;
}

/** O que a confirmação sabe da prévia aberta. */
interface DaPrevia {
  conferir: () => Promise<boolean>;
  vistas?: VersoesVistas;
  vencer: () => void;
}

interface Item {
  versao: number;
  resumo: ReactNode;
  /** Vem depois do botão, em linha própria. */
  detalhe?: ReactNode;
}

interface Props {
  id: string;
  titulo: string;
  /** Completa o nome do botão: "Ativar a versão 2 do limiar". */
  de: string;
  cabecalho: ReactNode;
  formulario: (
    enviando: boolean,
    salvar: (pedido: () => Promise<string>) => void,
    falha: Falha | null,
  ) => ReactNode;
  rascunhos: Item[];
  ativacoes: { versao: number; autor?: string; em: string; extra?: string }[];
  /** A ativação não pede nome. */
  semNome?: boolean;
  /** Qual prévia a confirmação mostra, e a versão em uso desta tela. */
  previa: { tipo: TipoDaPrevia; ativa: number | null };
  confirmacao: (versao: number) => { titulo: string; texto: string };
  ativar: (
    versao: number,
    autor: string,
    vistas?: VersoesVistas,
  ) => Promise<unknown>;
  ativado: (versao: number) => string;
  recarregar: () => void;
}

export function Versionado(props: Props) {
  const { rascunhos, ativacoes, recarregar } = props;
  const [confirmando, setConfirmando] = useState<number | null>(null);
  const [aviso, setAviso] = useState("");
  const { enviar, enviando, erro, campo, setErro } = useEnvio();
  const falha =
    erro && campo
      ? { campo, mensagem: erro, limpar: () => setErro(null) }
      : null;
  const situacao = useRef<HTMLParagraphElement>(null);
  const botoes = useRef(new Map<number, HTMLButtonElement>());
  const alerta = useRef<HTMLParagraphElement>(null);
  const focarAlerta = useRef(false);
  // A confirmação recusada some com o foco dentro dele: o foco vai para o aviso (L-127).
  useEffect(() => {
    if (erro && focarAlerta.current) {
      focarAlerta.current = false;
      alerta.current?.focus();
    }
  }, [erro]);
  const aberta = rascunhos.find((r) => r.versao === confirmando)?.versao;

  const salvar = (pedido: () => Promise<string>) =>
    enviar(async () => {
      setAviso("");
      setAviso(await pedido());
      recarregar();
    });

  // A tela ficou velha: pede outra prévia; sem prévia, fecha a confirmação.
  function telaVelha(daPrevia: DaPrevia) {
    if (daPrevia.vistas) daPrevia.vencer();
    else {
      focarAlerta.current = true;
      setConfirmando(null);
    }
    recarregar();
  }

  const ativar = (versao: number, autor: string, daPrevia: DaPrevia) =>
    enviar(async () => {
      setAviso("");
      if (!(await daPrevia.conferir())) return;
      try {
        await props.ativar(versao, autor, daPrevia.vistas);
      } catch (e) {
        if ((e as ErroDaEstrategia).codigo === "estrategia_mudou")
          telaVelha(daPrevia);
        // Na ativação não há campo digitado: a mensagem fica no aviso geral.
        throw new Error((e as Error).message);
      }
      setConfirmando(null);
      setAviso(props.ativado(versao));
      situacao.current?.focus();
      recarregar();
      window.dispatchEvent(new Event(VERSAO_ATIVADA));
    });

  function cancelar(versao: number) {
    setConfirmando(null);
    botoes.current.get(versao)?.focus();
  }

  return (
    <section className="card est-bloco" aria-labelledby={props.id}>
      <h2 id={props.id}>{props.titulo}</h2>
      {props.cabecalho}
      {props.formulario(enviando, salvar, falha)}
      <p ref={situacao} tabIndex={-1} role="status">
        {aviso}
      </p>
      {erro && !falha && (
        <p ref={alerta} tabIndex={-1} role="alert" className="est-erro">
          {erro}
        </p>
      )}
      {rascunhos.length > 0 && (
        <ul className="est-lista" aria-label={`Rascunhos ${props.de}`}>
          {rascunhos.map((r) => (
            <li key={r.versao}>
              <span>
                Versão {r.versao}: {r.resumo}
              </span>
              <button
                ref={(el) => {
                  if (el) botoes.current.set(r.versao, el);
                  else botoes.current.delete(r.versao);
                }}
                className="btn ghost"
                type="button"
                aria-label={`Ativar a versão ${r.versao} ${props.de}`}
                aria-expanded={confirmando === r.versao}
                onClick={() => setConfirmando(r.versao)}
              >
                Ativar
              </button>
              {r.detalhe}
            </li>
          ))}
        </ul>
      )}
      {aberta !== undefined && (
        <Ativacao
          key={aberta}
          {...props.confirmacao(aberta)}
          tipo={props.previa.tipo}
          ativa={props.previa.ativa}
          versao={aberta}
          enviando={enviando}
          semNome={props.semNome}
          recarregar={recarregar}
          aoConfirmar={(autor, daPrevia) => ativar(aberta, autor, daPrevia)}
          aoCancelar={() => cancelar(aberta)}
        />
      )}
      {ativacoes.length > 0 && (
        <>
          <h3>Quem ativou</h3>
          <ul className="est-historico">
            {ativacoes.map((a) => (
              <li key={`${a.versao}-${a.em}`}>
                Versão {a.versao}
                {a.extra}
                {a.autor && `, por ${a.autor}`}, em{" "}
                {new Date(a.em).toLocaleString("pt-BR")}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

/** A confirmação com a prévia dentro: só confirma o que a prévia ainda descreve. */
function Ativacao(props: {
  titulo: string;
  texto: string;
  tipo: TipoDaPrevia;
  ativa: number | null;
  versao: number;
  enviando: boolean;
  semNome?: boolean;
  recarregar: () => void;
  aoConfirmar: (autor: string, daPrevia: DaPrevia) => void;
  aoCancelar: () => void;
}) {
  const previa = usePrevia(props.tipo, props.versao, props.ativa);
  const botaoDeGerar = useRef<HTMLButtonElement>(null);
  const [recusas, setRecusas] = useState(0);
  const [geradas, setGeradas] = useState(0);
  // Quem tentou confirmar é levado ao botão que resolve.
  useEffect(() => {
    if (recusas > 0) botaoDeGerar.current?.focus();
  }, [recusas]);

  const conferir = async () => {
    const vale = !previa.velha && (await previa.conferir());
    if (!vale) setRecusas((n) => n + 1);
    return vale;
  };
  // O botão some com a prévia nova: o foco volta para a confirmação.
  const gerar = () => {
    props.recarregar();
    previa.gerar();
    setGeradas((n) => n + 1);
  };

  return (
    <Confirmacao
      titulo={props.titulo}
      texto={props.texto}
      enviando={props.enviando}
      semNome={props.semNome}
      invalida={previa.velha}
      refocar={geradas}
      previa={
        <Previa previa={previa} botaoDeGerar={botaoDeGerar} aoGerar={gerar} />
      }
      aoConfirmar={(autor) =>
        props.aoConfirmar(autor, {
          conferir,
          vistas: previa.dados?.versoes,
          vencer: () => {
            previa.vencer();
            setRecusas((n) => n + 1);
          },
        })
      }
      aoCancelar={props.aoCancelar}
    />
  );
}
