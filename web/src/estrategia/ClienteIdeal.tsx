import { useEffect, useRef, useState } from "react";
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
              <code>{criterio}</code>
            </dd>
          ))}
        </div>
      ))}
    </dl>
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

interface Props {
  icp: Estrategia["icp"];
  recarregar: () => void;
}

export function ClienteIdeal({ icp, recarregar }: Props) {
  const { ativa, rascunhos, ativacoes } = icp;
  // O formulário começa pelos critérios em uso, para mudar só o que precisa.
  const [texto, setTexto] = useState(() => ({
    obrigatorios: ativa?.obrigatorios.join("\n") ?? "",
    impeditivos: ativa?.impeditivos.join("\n") ?? "",
    opcionais: ativa?.opcionais.join("\n") ?? "",
  }));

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
            <Lista criterios={ativa} />
          ) : (
            <p>Nenhum cliente ideal em uso.</p>
          )}
        </>
      }
      formulario={(enviando, salvar, falha) => (
        <form
          className="est-criterios"
          onSubmit={(e) => {
            e.preventDefault();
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
            Um critério por linha. Exemplos: <code>uf:um_de:RJ,SP</code> (estado
            é um destes), <code>cnae_principal:comeca_com:86</code> (atividade
            principal começa com), <code>email:presente</code> (tem e-mail).
            Campos: uf, municipio_codigo, cnae_principal, perfil_social,
            telefone, email e tipo_negocio.
          </p>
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
      )}
      rascunhos={rascunhos.map((r) => ({
        versao: r.versao,
        resumo: <Lista criterios={r} />,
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
