import type { ReactNode } from "react";
import {
  cnae,
  cnpj,
  municipio,
  rotuloDaFonte,
  rotuloDaOrigemDoApelido,
  rotuloDoContato,
  rotuloDoRecurso,
  situacao,
  TEXTO_BLOQUEADO,
} from "./rotulos";
import type { Campo, DetalheDaEmpresa, Unidade } from "./tipos";
import { Quando, ValorDoCampo } from "./Valor";

function Secao({
  id,
  titulo,
  children,
}: {
  id: string;
  titulo: string;
  children: ReactNode;
}) {
  return (
    <section className="card emp-secao" aria-labelledby={id}>
      <h2 id={id}>{titulo}</h2>
      {children}
    </section>
  );
}

/** Uma lista gravada; vazia, a seção continua e diz que não há nada. */
function SecaoComLista({
  id,
  titulo,
  vazio,
  children,
}: {
  id: string;
  titulo: string;
  vazio: string;
  children: ReactNode[];
}) {
  const n = children.length;
  return (
    <Secao id={id} titulo={n > 0 ? `${titulo} (${n})` : titulo}>
      {n > 0 ? (
        <ul className="emp-itens">{children}</ul>
      ) : (
        <p className="muted">{vazio}</p>
      )}
    </Secao>
  );
}

type Linha = [
  rotulo: string,
  campo: Campo,
  formatar?: (valor: string) => string,
  deQuem?: (valor: string) => string,
];

function Campos({ linhas }: { linhas: Linha[] }) {
  return (
    <dl className="emp-campos">
      {linhas.map(([rotulo, campo, formatar, deQuem]) => (
        <div key={rotulo}>
          <dt>{rotulo}</dt>
          <dd>
            <ValorDoCampo campo={campo} formatar={formatar} deQuem={deQuem} />
          </dd>
        </div>
      ))}
    </dl>
  );
}

const semAcento = (valor: string) =>
  valor.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().trim();

/**
 * Quando a empresa tem mais de um valor, de qual unidade é cada um. O que nenhuma
 * unidade tem foi lido para a própria empresa.
 */
function donoDoValor(
  empresa: DetalheDaEmpresa,
  campo: "situacao" | "municipio" | "uf",
) {
  if (empresa[campo].leituras.length < 2) return undefined;
  return (valor: string) => {
    const igual = semAcento(valor);
    const donas = empresa.unidades.flatMap((u, i) =>
      u[campo].leituras.some((l) => semAcento(l.valor ?? "") === igual)
        ? [nomeDaUnidade(i)]
        : [],
    );
    return donas.join(", ") || "Empresa";
  };
}

/** Empresário individual sem endereço: ele pode ser a casa da pessoa (issue 313). */
export function enderecoProtegido(empresa: DetalheDaEmpresa) {
  const mascara = "***.***.***-**";
  return (
    (empresa.nome.valor.includes(mascara) ||
      empresa.razao_social.leituras.some(({ valor }) =>
        valor?.includes(mascara),
      )) &&
    empresa.unidades.length > 0 &&
    empresa.unidades.every(
      ({ endereco }) =>
        endereco.estado === "ausente" && endereco.leituras.length === 0,
    )
  );
}

export function Identidade({ empresa }: { empresa: DetalheDaEmpresa }) {
  return (
    <Secao id="emp-identidade" titulo="Identidade">
      <Campos
        linhas={[
          ["Razão social", empresa.razao_social],
          ["Nome fantasia", empresa.nome_fantasia],
          ["CNPJ raiz", empresa.cnpj_raiz, cnpj],
          [
            "Situação cadastral",
            empresa.situacao,
            situacao,
            donoDoValor(empresa, "situacao"),
          ],
          ["CNAE principal", empresa.cnae_principal, cnae],
          [
            "Município",
            empresa.municipio,
            municipio,
            donoDoValor(empresa, "municipio"),
          ],
          ["UF", empresa.uf, undefined, donoDoValor(empresa, "uf")],
        ]}
      />
      {enderecoProtegido(empresa) && (
        <p>Não mostramos o endereço porque pode ser residencial.</p>
      )}
      <p className="muted">
        {empresa.origens.length > 0
          ? `Origem das leituras: ${empresa.origens.map(rotuloDaFonte).join(", ")}.`
          : "Nenhuma leitura de fonte gravada para esta empresa."}
      </p>
    </Secao>
  );
}

const nomeDaUnidade = (indice: number) => `Unidade ${indice + 1}`;

/** De quem é o apelido ou o contato: da empresa ou de uma unidade desta página. */
export function nomeDoAlvo(
  unidades: readonly Unidade[],
  id: string | null,
): string {
  if (id === null) return "Empresa";
  const indice = unidades.findIndex((u) => u.establishment_id === id);
  return indice < 0 ? "Unidade" : nomeDaUnidade(indice);
}

export function Unidades({ unidades }: { unidades: readonly Unidade[] }) {
  return (
    <SecaoComLista
      id="emp-unidades"
      titulo="Unidades"
      vazio="Nenhuma unidade gravada."
    >
      {unidades.map((u, i) => (
        <li key={u.establishment_id}>
          <h3>{nomeDaUnidade(i)}</h3>
          <Campos
            linhas={[
              ["CNPJ", u.cnpj, cnpj],
              ["Situação cadastral", u.situacao, situacao],
              ["Endereço", u.endereco],
              ["Município", u.municipio, municipio],
              ["UF", u.uf],
            ]}
          />
        </li>
      ))}
    </SecaoComLista>
  );
}

export function Contatos({ empresa }: { empresa: DetalheDaEmpresa }) {
  return (
    <SecaoComLista
      id="emp-contatos"
      titulo="Contatos"
      vazio="Nenhum contato gravado."
    >
      {empresa.contatos.map((c) => (
        <li
          key={JSON.stringify([
            c.campo,
            c.establishment_id,
            c.leitura.fonte,
            c.leitura.valor,
          ])}
        >
          <p className="emp-rotulo">
            {rotuloDoContato(c.campo)} ·{" "}
            {nomeDoAlvo(empresa.unidades, c.establishment_id)}
          </p>
          {c.bloqueado ? (
            <p className="muted">{TEXTO_BLOQUEADO}</p>
          ) : (
            <ValorDoCampo campo={{ estado: c.estado, leituras: [c.leitura] }} />
          )}
        </li>
      ))}
    </SecaoComLista>
  );
}

export function Apelidos({ empresa }: { empresa: DetalheDaEmpresa }) {
  return (
    <SecaoComLista
      id="emp-apelidos"
      titulo="Apelidos"
      vazio="Nenhum apelido gravado."
    >
      {empresa.apelidos.map((a) => (
        <li
          key={JSON.stringify([
            a.nome,
            a.origem,
            a.establishment_id,
            a.gravado_em,
          ])}
        >
          <p className="emp-rotulo">
            {nomeDoAlvo(empresa.unidades, a.establishment_id)}
          </p>
          <span className="emp-leitura">
            <span className="emp-texto">{a.nome}</span>
            <span className="emp-procedencia">
              {rotuloDaOrigemDoApelido(a.origem)} ·{" "}
              <Quando gravadoEm={a.gravado_em} />
            </span>
          </span>
        </li>
      ))}
    </SecaoComLista>
  );
}

export function Recursos({ empresa }: { empresa: DetalheDaEmpresa }) {
  return (
    <SecaoComLista
      id="emp-recursos"
      titulo="Recursos"
      vazio="Nenhum site ou perfil gravado."
    >
      {empresa.recursos.map((r) => (
        <li key={JSON.stringify([r.tipo, r.valor])}>
          <p className="emp-rotulo">{rotuloDoRecurso(r.tipo)}</p>
          <ValorDoCampo
            campo={{
              estado: "presente",
              leituras: [{ ...r, desatualizada: false }],
            }}
          />
        </li>
      ))}
    </SecaoComLista>
  );
}
