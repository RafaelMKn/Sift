import type { RefObject } from "react";
import { Link } from "react-router-dom";
import { cnpj, municipio, quantas, rotuloDaFonte, situacao } from "./rotulos";
import type { ResumoDaEmpresa } from "./tipos";
import { Procedencia, ValorDoCampo } from "./Valor";

const COLUNAS = [
  { nome: "CNPJ raiz", campo: "cnpj_raiz", formatar: cnpj },
  { nome: "Município", campo: "municipio", formatar: municipio },
  { nome: "UF", campo: "uf", formatar: undefined },
  { nome: "Situação cadastral", campo: "situacao", formatar: situacao },
] as const;

/** Sem espaço para as colunas, cada linha vira um cartão; `data-rotulo` repete o título. */
export function TabelaDeEmpresas({
  empresas,
  filtros,
  primeiraNova,
  alvo,
  selecao,
}: {
  empresas: readonly ResumoDaEmpresa[];
  /** A consulta do endereço: a página da empresa a usa para voltar à mesma lista. */
  filtros: string;
  primeiraNova: string | null;
  alvo: RefObject<HTMLElement | null>;
  /** Presente só enquanto a pessoa está escolhendo empresas para uma lista. */
  selecao?: {
    marcadas: ReadonlySet<string>;
    alternar: (id: string) => void;
  };
}) {
  return (
    <div className="card emp-tabela">
      <table aria-label="Empresas da base">
        <thead>
          <tr>
            <th scope="col">Empresa</th>
            {COLUNAS.map((c) => (
              <th scope="col" key={c.nome}>
                {c.nome}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {empresas.map((e) => (
            <tr key={e.company_id}>
              <th scope="row">
                {selecao && (
                  <label className="emp-marcar">
                    <input
                      type="checkbox"
                      aria-label={`Selecionar ${e.nome.valor}`}
                      checked={selecao.marcadas.has(e.company_id)}
                      onChange={() => selecao.alternar(e.company_id)}
                    />
                  </label>
                )}
                <Link
                  to={`/empresas/${encodeURIComponent(e.company_id)}`}
                  state={{ filtros }}
                  ref={
                    e.company_id === primeiraNova
                      ? (no) => {
                          alvo.current = no;
                        }
                      : undefined
                  }
                >
                  {e.nome.valor}
                </Link>
                <Procedencia leitura={e.nome} />
                <span className="emp-procedencia">
                  {quantas(e.total_de_unidades, "unidade", "unidades")} ·
                  Origem:{" "}
                  {e.origens.map(rotuloDaFonte).join(", ") || "não registrada"}
                </span>
              </th>
              {COLUNAS.map((c) => (
                <td key={c.nome} data-rotulo={c.nome}>
                  <ValorDoCampo
                    campo={e[c.campo]}
                    formatar={c.formatar}
                    resumido
                  />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
