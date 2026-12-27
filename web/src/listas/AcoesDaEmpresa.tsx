import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { cnpj, municipio, quantas } from "../empresas/rotulos";
import type { Campo, DetalheDaEmpresa, Unidade } from "../empresas/tipos";
import { useAviso } from "./Aviso";
import { BloquearDialogo } from "./BloquearDialogo";
import { IncluirDialogo } from "./IncluirDialogo";
import { type Alvo, ESCOPO, type TipoDeAlvo } from "./tipos";
import "./Listas.css";

interface Opcao {
  tipo: TipoDeAlvo;
  id: string;
  rotulo: string;
}

/** O valor só quando há um e a fonte deixa mostrar. */
function valorUnico({ estado, leituras }: Campo): string | null {
  if (estado !== "presente" && estado !== "desatualizado") return null;
  return leituras[0]?.valor ?? null;
}

/** O número é o da seção Unidades; cidade e CNPJ evitam marcar a errada. */
function rotuloDaUnidade(u: Unidade, indice: number): string {
  const cidade = valorUnico(u.municipio);
  const lugar = [cidade && municipio(cidade), valorUnico(u.uf)]
    .filter(Boolean)
    .join("/");
  const numero = valorUnico(u.cnpj);
  return [`Unidade ${indice + 1}`, lugar, numero && `CNPJ ${cnpj(numero)}`]
    .filter(Boolean)
    .join(" · ");
}

const opcoesDe = (empresa: DetalheDaEmpresa): Opcao[] => [
  { tipo: "company", id: empresa.company_id, rotulo: "A empresa" },
  ...empresa.unidades.map((u, i) => ({
    tipo: "establishment" as const,
    id: u.establishment_id,
    rotulo: rotuloDaUnidade(u, i),
  })),
];

const comoLead = (o: Opcao): Alvo => ({
  alvo_tipo: o.tipo,
  alvo_id: o.id,
  escopo: ESCOPO,
});

/** Na página da empresa: incluir a empresa ou unidades em uma lista, ou bloquear. */
export function AcoesDaEmpresa({ empresa }: { empresa: DetalheDaEmpresa }) {
  const opcoes = opcoesDe(empresa);
  const [aberto, setAberto] = useState<"incluir" | "bloquear" | null>(null);
  const [marcadas, setMarcadas] = useState<string[]>([]);
  const [alvo, setAlvo] = useState(empresa.company_id);
  const titulo = useRef<HTMLHeadingElement>(null);
  const { aviso, avisar } = useAviso();
  const bloqueado = opcoes.find((o) => o.id === alvo) ?? opcoes[0];
  const fechar = () => setAberto(null);

  return (
    <section className="card listas-secao" aria-labelledby="emp-listas">
      <h2 id="emp-listas" ref={titulo} tabIndex={-1}>
        Listas e contato
      </h2>
      <div className="listas-acoes">
        <button
          type="button"
          className="btn ghost"
          onClick={() => {
            setMarcadas([]);
            setAberto("incluir");
          }}
        >
          Incluir em uma lista
        </button>
        <button
          type="button"
          className="btn ghost"
          onClick={() => {
            setAlvo(empresa.company_id);
            setAberto("bloquear");
          }}
        >
          Bloquear contato
        </button>
      </div>
      {aviso}
      {aberto === "incluir" && (
        <IncluirDialogo
          leads={opcoes.filter((o) => marcadas.includes(o.id)).map(comoLead)}
          motivo="inclusao_manual"
          destino={titulo}
          aoFechar={fechar}
          aoIncluir={(lista, n) =>
            avisar(
              <>
                {n === 0
                  ? "Já estava na lista "
                  : `${quantas(n, "inclusão feita", "inclusões feitas")} em `}
                <Link to={`/listas/${encodeURIComponent(lista.list_id)}`}>
                  {lista.nome}
                </Link>
                .
              </>,
            )
          }
        >
          <fieldset className="listas-opcoes">
            <legend>O que incluir</legend>
            {opcoes.map((o) => (
              <label key={o.id}>
                <input
                  type="checkbox"
                  checked={marcadas.includes(o.id)}
                  onChange={(e) =>
                    setMarcadas((antes) =>
                      e.target.checked
                        ? [...antes, o.id]
                        : antes.filter((id) => id !== o.id),
                    )
                  }
                />
                {o.rotulo}
              </label>
            ))}
          </fieldset>
        </IncluirDialogo>
      )}
      {aberto === "bloquear" && bloqueado && (
        <BloquearDialogo
          titulo="Bloquear contato"
          tipo={bloqueado.tipo}
          valor={bloqueado.id}
          destino={titulo}
          aoFechar={fechar}
          aoBloquear={() => avisar(`Bloqueio registrado: ${bloqueado.rotulo}.`)}
        >
          <p>
            Quem está bloqueado sai dos prontos para abordar em todas as listas.
            Bloquear a empresa também bloqueia as unidades dela.
          </p>
          <label className="listas-campo">
            O que bloquear
            <select
              className="input"
              value={alvo}
              onChange={(e) => setAlvo(e.target.value)}
            >
              {opcoes.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.rotulo}
                </option>
              ))}
            </select>
          </label>
        </BloquearDialogo>
      )}
    </section>
  );
}
