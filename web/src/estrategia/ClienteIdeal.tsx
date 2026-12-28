import { Fragment, type ReactNode, useEffect, useRef, useState } from "react";
import { Confirmacao } from "./Confirmacao";
import { Codigo, CriterioEmPalavras } from "./CriterioEmPalavras";
import { CAMPOS, OPERADORES } from "./criterios";
import {
  ativarIcp,
  type Criterios,
  type Estrategia,
  salvarRascunhoDoIcp,
} from "./fonte";
import { type Falha, Versionado } from "./Versionado";

const GRUPOS = [
  ["obrigatorios", "Obrigatórios", "A empresa precisa atender a todos."],
  ["impeditivos", "Impeditivos", "Se atender a um, a empresa sai."],
  ["opcionais", "Opcionais", "Ajudam na ordem da fila, sem eliminar."],
] as const;

const linhas = (texto: string) =>
  texto
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);

function Lista({ criterios }: { criterios: Criterios }) {
  return (
    <dl className="est-criterios">
      {GRUPOS.map(([nome, rotulo]) => (
        <div key={nome}>
          <dt>{rotulo}</dt>
          {criterios[nome].length === 0 && <dd className="muted">Nenhum.</dd>}
          {criterios[nome].map((criterio) => (
            <dd key={criterio}>
              <CriterioEmPalavras criterio={criterio} />
            </dd>
          ))}
        </div>
      ))}
    </dl>
  );
}

const AJUDA = [
  ["est-operadores", "Operadores", OPERADORES],
  ["est-campos", "Campos", CAMPOS],
] as const;

/** Cada operador e cada campo em palavras, com um exemplo que o salvar aceita. */
function Ajuda() {
  return (
    <div className="est-ajuda muted">
      {AJUDA.map(([id, titulo, tabela]) => (
        <Fragment key={id}>
          <h3 id={id}>{titulo}</h3>
          <ul aria-labelledby={id}>
            {Object.entries(tabela).map(([nome, { ajuda, exemplo }]) => (
              <li key={nome}>
                <code>{nome}</code>: {ajuda}. Exemplo:{" "}
                <Codigo texto={exemplo} />
              </li>
            ))}
          </ul>
        </Fragment>
      ))}
    </div>
  );
}

function Campo({
  nome,
  rotulo,
  valor,
  falha,
  mudar,
}: {
  nome: string;
  rotulo: string;
  valor: string;
  falha: Falha | null;
  mudar: (texto: string) => void;
}) {
  const caixa = useRef<HTMLTextAreaElement>(null);
  const mensagem = falha?.campo === nome ? falha.mensagem : null;
  useEffect(() => {
    if (mensagem) caixa.current?.focus();
  }, [mensagem]);
  return (
    <div className="est-grupo">
      <label className="est-campo">
        {rotulo}
        <textarea
          ref={caixa}
          className="input"
          rows={3}
          spellCheck={false}
          autoCapitalize="none"
          aria-describedby={
            mensagem ? `est-forma est-falha-${nome}` : "est-forma"
          }
          aria-invalid={mensagem ? true : undefined}
          value={valor}
          onChange={(e) => {
            if (mensagem) falha?.limpar();
            mudar(e.target.value);
          }}
        />
      </label>
      {mensagem && (
        <p id={`est-falha-${nome}`} role="alert" className="est-erro">
          {mensagem}
        </p>
      )}
    </div>
  );
}

const comoTexto = (criterios: Criterios | null) => ({
  obrigatorios: criterios?.obrigatorios.join("\n") ?? "",
  impeditivos: criterios?.impeditivos.join("\n") ?? "",
  opcionais: criterios?.opcionais.join("\n") ?? "",
});

/** Critérios de uma proposta, para o formulário. */
export interface Sugestao {
  criterios: Criterios;
  /** O botão que pediu: recebe o foco de volta se a pessoa cancelar. */
  origem: HTMLButtonElement;
}

/**
 * O texto do formulário e a proposta que quer entrar nele. Preencher não salva
 * nem ativa; com texto nas caixas, a pessoa confirma antes.
 */
function useFormulario(ativa: Criterios | null, sugestao: Sugestao | null) {
  // O formulário começa pelos critérios em uso, para mudar só o que precisa.
  const [texto, setTexto] = useState(() => comoTexto(ativa));
  const [pendente, setPendente] = useState<Sugestao | null>(null);
  const [preenchido, setPreenchido] = useState(false);
  const aviso = useRef<HTMLParagraphElement>(null);
  const aplicar = ({ criterios }: Sugestao) => {
    setTexto(comoTexto(criterios));
    setPendente(null);
    setPreenchido(true);
    aviso.current?.focus();
  };
  // biome-ignore lint/correctness/useExhaustiveDependencies: só uma proposta nova pede decisão
  useEffect(() => {
    setPendente(null);
    if (!sugestao) return;
    if (Object.values(texto).some((t) => t.trim())) setPendente(sugestao);
    else aplicar(sugestao);
  }, [sugestao]);
  return {
    texto,
    setTexto,
    pendente,
    aplicar,
    desistir: () => {
      pendente?.origem.focus();
      setPendente(null);
    },
    preenchido,
    esquecer: () => setPreenchido(false),
    aviso,
  };
}

interface Props {
  icp: Estrategia["icp"];
  recarregar: () => void;
  sugestao?: Sugestao | null;
  /** O teste no histórico de uma versão. */
  teste?: (versao: number) => ReactNode;
}

export function ClienteIdeal({ icp, recarregar, sugestao, teste }: Props) {
  const { ativa, rascunhos, ativacoes } = icp;
  const form = useFormulario(ativa, sugestao ?? null);
  const { texto, setTexto, pendente } = form;

  return (
    <Versionado
      id="est-icp"
      titulo="Cliente ideal"
      de="do cliente ideal"
      previa={{ tipo: "icp", ativa: ativa?.versao ?? null }}
      recarregar={recarregar}
      cabecalho={
        <>
          <p className="muted">
            Os critérios que dizem quais empresas interessam.
          </p>
          {ativa ? (
            <>
              <Lista criterios={ativa} />
              {teste?.(ativa.versao)}
            </>
          ) : (
            <p>Nenhum cliente ideal em uso.</p>
          )}
        </>
      }
      formulario={(enviando, salvar, falha) => (
        <>
          {pendente && (
            <Confirmacao
              titulo="Substituir o que está no formulário?"
              texto="As três caixas recebem os critérios da proposta. Nada é salvo nem ativado."
              confirmar="Substituir"
              enviando={false}
              semNome
              aoConfirmar={() => {
                falha?.limpar();
                form.aplicar(pendente);
              }}
              aoCancelar={form.desistir}
            />
          )}
          <p ref={form.aviso} tabIndex={-1} role="status">
            {form.preenchido &&
              "A proposta está no formulário. Nada foi salvo: revise e salve o rascunho."}
          </p>
          <form
            className="est-criterios"
            onSubmit={(e) => {
              e.preventDefault();
              form.esquecer();
              salvar(async () => {
                const r = await salvarRascunhoDoIcp({
                  obrigatorios: linhas(texto.obrigatorios),
                  impeditivos: linhas(texto.impeditivos),
                  opcionais: linhas(texto.opcionais),
                });
                return r.criada
                  ? `Rascunho na versão ${r.versao} salvo. Nada mudou ainda.`
                  : `Já existe um rascunho igual, na versão ${r.versao}.`;
              });
            }}
          >
            <p id="est-forma" className="muted">
              Um critério por linha, na forma <code>campo:operador:valor</code>,
              como <Codigo texto={OPERADORES.um_de.exemplo} />.
            </p>
            <Ajuda />
            {GRUPOS.map(([nome, rotulo, ajuda]) => (
              <Campo
                key={nome}
                nome={nome}
                rotulo={`${rotulo}. ${ajuda}`}
                valor={texto[nome]}
                falha={falha}
                mudar={(valor) => setTexto({ ...texto, [nome]: valor })}
              />
            ))}
            <button
              className="btn"
              type="submit"
              disabled={linhas(texto.obrigatorios).length === 0}
              aria-disabled={enviando}
            >
              Salvar rascunho
            </button>
          </form>
        </>
      )}
      rascunhos={rascunhos.map((r) => ({
        versao: r.versao,
        resumo: <Lista criterios={r} />,
        detalhe: teste?.(r.versao),
      }))}
      ativacoes={ativacoes}
      confirmacao={(versao) => ({
        titulo: `Ativar a versão ${versao} do cliente ideal?`,
        texto: ativa
          ? `As qualificações feitas com a versão ${ativa.versao} passam a ficar desatualizadas.`
          : "Este será o primeiro cliente ideal em uso.",
      })}
      ativar={(versao, autor, vistas) =>
        ativarIcp(versao, ativa?.versao ?? null, autor, vistas)
      }
      ativado={(versao) => `Cliente ideal na versão ${versao} ativado.`}
    />
  );
}
