/** As exportações já feitas, da mais nova para a mais antiga. */
import { useRef } from "react";
import { Link } from "react-router-dom";
import { Secao } from "../listas/Secao";
import { juntarItens, usePaginado } from "../listas/usePaginado";
import { dataHora } from "../pages/loja/formato";
import { api } from "./fonte";
import { FINALIDADES, type Resumo } from "./tipos";

export const contagens = (
  r: Pick<Resumo, "incluidos" | "excluidos" | "campos_omitidos">,
) => {
  const n = r.campos_omitidos;
  const omitidos = n === 1 ? "1 campo omitido" : `${n} campos omitidos`;
  return `${r.incluidos} no arquivo, ${r.excluidos} fora, ${omitidos}`;
};

export default function Historico() {
  const leitura = usePaginado(api.historico, juntarItens<Resumo>);
  const titulo = useRef<HTMLElement>(null);
  return (
    <div className="page listas">
      <header className="page-head">
        <div>
          <h1>Exportações</h1>
          <p>Os arquivos CSV gerados a partir das listas.</p>
        </div>
        <Link className="btn ghost" to="/listas">
          Ver as listas
        </Link>
      </header>
      <Secao
        id="exportacoes-historico"
        titulo="Histórico"
        leitura={leitura}
        titular={titulo}
        quantos={(d) => d.itens.length}
        vazio="Nenhuma exportação ainda. Abra uma lista e escolha Exportar CSV."
      >
        {(d) => (
          <ul className="listas-linhas">
            {d.itens.map((r) => (
              <li key={r.export_id}>
                <span className="listas-nome">
                  <Link to={`/exportacoes/${encodeURIComponent(r.export_id)}`}>
                    {FINALIDADES[r.finalidade]} · {dataHora(r.criado_em)}
                  </Link>
                  <span className="listas-lugar">{contagens(r)}</span>
                  <span className="listas-lugar">
                    Versão das colunas: {r.versao_das_colunas}
                  </span>
                  <span className="listas-lugar">
                    Gerada por {r.criado_por}
                  </span>
                </span>
              </li>
            ))}
          </ul>
        )}
      </Secao>
    </div>
  );
}
