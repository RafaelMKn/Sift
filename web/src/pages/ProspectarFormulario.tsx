import { type FormEvent, type ReactNode, useRef, useState } from "react";
import {
  type Aprovacao,
  ORDEM_DOS_CAMPOS,
  paraEntrada,
  type ValoresDoFormulario,
} from "../prospeccao/formulario";
import {
  ROTULO_ESCOPO,
  ROTULO_TIPO,
  TEXTO_DA_META,
} from "../prospeccao/rotulos";
import {
  ESCOPOS,
  LIMITES,
  type QueryPlan,
  TIPOS_NEGOCIO,
  type TipoNegocio,
} from "../prospeccao/tipos";
import {
  type CampoComErro,
  type ErrosDoPlano,
  validarPlano,
} from "../prospeccao/validacao";

interface PropsDoCampo {
  id: string;
  "aria-describedby": string;
  "aria-invalid": boolean;
}

/** Rótulo, dica e erro de um campo; o controle recebe os ids que os ligam a ele. */
function Campo({
  campo,
  rotulo,
  dica,
  erro,
  children,
}: {
  campo: CampoComErro;
  rotulo: string;
  dica?: string;
  erro?: string;
  children: (props: PropsDoCampo) => ReactNode;
}) {
  const id = `campo-${campo}`;
  const ligados = [dica && `dica-${campo}`, erro && `erro-${campo}`]
    .filter(Boolean)
    .join(" ");
  return (
    <div className="pq-campo">
      <label htmlFor={id}>{rotulo}</label>
      {dica && (
        <p id={`dica-${campo}`} className="muted pq-dica">
          {dica}
        </p>
      )}
      {children({
        id,
        "aria-describedby": ligados,
        "aria-invalid": Boolean(erro),
      })}
      {erro && (
        <p id={`erro-${campo}`} className="pq-erro">
          {erro}
        </p>
      )}
    </div>
  );
}

function Opcoes<T extends string>({
  nome,
  legenda,
  tipo,
  opcoes,
  marcado,
  aoMudar,
  primeiroId,
  erro,
}: {
  nome: string;
  legenda: string;
  tipo: "radio" | "checkbox";
  opcoes: readonly { valor: T; rotulo: string }[];
  marcado: (valor: T) => boolean;
  aoMudar: (valor: T, marcado: boolean) => void;
  primeiroId?: string;
  erro?: string;
}) {
  return (
    <fieldset className="pq-grupo" aria-describedby={erro && `erro-${nome}`}>
      <legend>{legenda}</legend>
      {opcoes.map((o, i) => (
        <label key={o.valor} className="pq-opcao">
          <input
            type={tipo}
            name={nome}
            id={i === 0 ? primeiroId : undefined}
            checked={marcado(o.valor)}
            onChange={(e) => aoMudar(o.valor, e.target.checked)}
          />
          {o.rotulo}
        </label>
      ))}
      {erro && (
        <p id={`erro-${nome}`} className="pq-erro">
          {erro}
        </p>
      )}
    </fieldset>
  );
}

const APROVACOES: readonly { valor: Aprovacao; rotulo: string }[] = [
  {
    valor: "automatica",
    rotulo: "Automática: a execução toma os candidatos que chegarem à meta",
  },
  {
    valor: "manual",
    rotulo: "Manual: eu escolho os candidatos na prévia",
  },
];

export function ProspectarFormulario({
  valores,
  aoMudar,
  aoRevisar,
  ocupado,
  erroDaFonte,
}: {
  valores: ValoresDoFormulario;
  aoMudar: (valores: ValoresDoFormulario) => void;
  aoRevisar: (plano: QueryPlan) => void;
  ocupado: boolean;
  erroDaFonte: string | null;
}) {
  const [erros, setErros] = useState<ErrosDoPlano>({});
  const resumo = useRef<HTMLDivElement>(null);
  const troca = (parcial: Partial<ValoresDoFormulario>) =>
    aoMudar({ ...valores, ...parcial });
  const texto = (campo: keyof ValoresDoFormulario) => ({
    value: valores[campo] as string,
    onChange: (e: { target: { value: string } }) =>
      troca({ [campo]: e.target.value }),
  });

  function revisar(e: FormEvent) {
    e.preventDefault();
    if (ocupado) return;
    const resultado = validarPlano(paraEntrada(valores));
    if (resultado.ok) {
      setErros({});
      aoRevisar(resultado.plano);
      return;
    }
    setErros(resultado.erros);
    // O foco vai para o resumo depois de o React desenhá-lo.
    queueMicrotask(() => resumo.current?.focus());
  }

  const comErro = ORDEM_DOS_CAMPOS.filter((c) => erros[c]);
  const idDe = (c: CampoComErro) =>
    c === "filtros" ? "campo-ufs" : c === "plano" ? null : `campo-${c}`;

  return (
    <form className="card pq-form" onSubmit={revisar} noValidate>
      {comErro.length > 0 && (
        <div
          ref={resumo}
          tabIndex={-1}
          role="alert"
          className="pq-resumo-erros"
        >
          <strong>
            {comErro.length === 1
              ? "Corrija 1 campo antes de revisar o plano."
              : `Corrija ${comErro.length} campos antes de revisar o plano.`}
          </strong>
          <ul>
            {comErro.map((c) => {
              const alvo = idDe(c);
              return (
                <li key={c}>
                  {alvo ? (
                    <a
                      href={`#${alvo}`}
                      onClick={(e) => {
                        e.preventDefault();
                        document.getElementById(alvo)?.focus();
                      }}
                    >
                      {erros[c]}
                    </a>
                  ) : (
                    erros[c]
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}
      <Campo
        campo="texto"
        rotulo="Objetivo"
        dica={`Texto livre, até ${LIMITES.texto} caracteres. Sem objetivo, use ao menos um filtro.`}
        erro={erros.texto}
      >
        {(p) => (
          <input {...p} className="input" type="text" {...texto("texto")} />
        )}
      </Campo>

      <fieldset className="pq-grupo pq-filtros">
        <legend>Filtros</legend>
        <p className="muted pq-dica">
          Dentro de um filtro vale um OU outro; entre filtros, todos. Até{" "}
          {LIMITES.valores} valores por filtro e {LIMITES.combinacoes}{" "}
          combinações no total.
        </p>
        {erros.filtros && <p className="pq-erro">{erros.filtros}</p>}
        <Campo
          campo="ufs"
          rotulo="UFs"
          dica="Duas letras maiúsculas, separadas por espaço ou vírgula. Ex.: RJ"
          erro={erros.ufs}
        >
          {(p) => (
            <input {...p} className="input" type="text" {...texto("ufs")} />
          )}
        </Campo>
        <Campo
          campo="municipios"
          rotulo="Municípios"
          dica="Código do município da RFB."
          erro={erros.municipios}
        >
          {(p) => (
            <input
              {...p}
              className="input"
              type="text"
              {...texto("municipios")}
            />
          )}
        </Campo>
        <Campo
          campo="cnaes"
          rotulo="CNAEs"
          dica="7 dígitos, sem pontuação."
          erro={erros.cnaes}
        >
          {(p) => (
            <input {...p} className="input" type="text" {...texto("cnaes")} />
          )}
        </Campo>
        <Opcoes<TipoNegocio>
          nome="tipos_negocio"
          legenda="Tipos de negócio"
          tipo="checkbox"
          primeiroId="campo-tipos_negocio"
          erro={erros.tipos_negocio}
          opcoes={TIPOS_NEGOCIO.map((t) => ({
            valor: t,
            rotulo: ROTULO_TIPO[t],
          }))}
          marcado={(t) => valores.tipos_negocio.includes(t)}
          aoMudar={(t, marcado) =>
            troca({
              tipos_negocio: marcado
                ? [...valores.tipos_negocio, t]
                : valores.tipos_negocio.filter((x) => x !== t),
            })
          }
        />
      </fieldset>

      <div className="pq-duas">
        <Campo
          campo="icp"
          rotulo="ICP (referência)"
          dica="Referência opaca, opcional. O Sift não a interpreta aqui."
          erro={erros.icp}
        >
          {(p) => (
            <input {...p} className="input" type="text" {...texto("icp")} />
          )}
        </Campo>
        <Campo
          campo="oferta"
          rotulo="Oferta (referência)"
          dica="Referência opaca, opcional."
          erro={erros.oferta}
        >
          {(p) => (
            <input {...p} className="input" type="text" {...texto("oferta")} />
          )}
        </Campo>
      </div>

      <div className="pq-duas">
        <Campo
          campo="meta"
          rotulo="Meta de candidatos (alvo)"
          dica={`De 1 a ${LIMITES.meta.toLocaleString("pt-BR")}. ${TEXTO_DA_META}`}
          erro={erros.meta}
        >
          {(p) => (
            <input
              {...p}
              className="input"
              type="text"
              inputMode="numeric"
              {...texto("meta")}
            />
          )}
        </Campo>
        <Campo
          campo="orcamento"
          rotulo="Orçamento (registros lidos)"
          dica={`De 1 a ${LIMITES.orcamento.toLocaleString("pt-BR")}, nunca menor que a meta. É o máximo de registros que as fontes entregam, inclusive os descartados.`}
          erro={erros.orcamento}
        >
          {(p) => (
            <input
              {...p}
              className="input"
              type="text"
              inputMode="numeric"
              {...texto("orcamento")}
            />
          )}
        </Campo>
      </div>

      <Opcoes
        nome="escopo"
        legenda="Escopo"
        tipo="radio"
        primeiroId="campo-escopo"
        erro={erros.escopo}
        opcoes={ESCOPOS.map((e) => ({ valor: e, rotulo: ROTULO_ESCOPO[e] }))}
        marcado={(e) => valores.escopo === e}
        aoMudar={(escopo) => troca({ escopo })}
      />

      <Campo
        campo="exclusoes"
        rotulo="Exclusões"
        dica={`Uma identidade por linha ou separadas por espaço: cnpj:<14 dígitos> ou osm:<node|way|relation>:<id>. Até ${LIMITES.exclusoes.toLocaleString("pt-BR")}.`}
        erro={erros.exclusoes}
      >
        {(p) => (
          <textarea {...p} className="input" rows={3} {...texto("exclusoes")} />
        )}
      </Campo>

      <Opcoes<Aprovacao>
        nome="aprovacao"
        legenda="Aprovação dos candidatos"
        tipo="radio"
        opcoes={APROVACOES}
        marcado={(a) => valores.aprovacao === a}
        aoMudar={(aprovacao) => troca({ aprovacao })}
      />

      {erroDaFonte && (
        <div role="alert" className="pq-aviso erro">
          <strong>Não foi possível criar o plano.</strong>
          <p className="muted">{erroDaFonte}</p>
        </div>
      )}
      <div className="pq-acoes">
        <button type="submit" className="btn" aria-busy={ocupado}>
          {ocupado ? "Criando o plano…" : "Revisar plano"}
        </button>
      </div>
    </form>
  );
}
