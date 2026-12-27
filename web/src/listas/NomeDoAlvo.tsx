import { Link } from "react-router-dom";
import { municipio } from "../empresas/rotulos";
import { ValorDoCampo } from "../empresas/Valor";
import {
  type EmpresaDoLead,
  TIPOS_DE_BLOQUEIO,
  type TipoDeAlvo,
} from "./tipos";

/** O nome em texto, para rotular os botões de cada linha. */
export const nomeEmTexto = (
  tipo: TipoDeAlvo,
  id: string,
  empresa: EmpresaDoLead | null,
) => {
  if (!empresa) return `${TIPOS_DE_BLOQUEIO[tipo]} ${id}`;
  return tipo === "company"
    ? empresa.nome.valor
    : `unidade ${id} de ${empresa.nome.valor}`;
};

export function NomeDoAlvo({
  tipo,
  id,
  empresa,
}: {
  tipo: TipoDeAlvo;
  id: string;
  empresa: EmpresaDoLead | null;
}) {
  if (!empresa)
    return (
      <span className="listas-nome">
        {TIPOS_DE_BLOQUEIO[tipo]} <span className="mono">{id}</span>
      </span>
    );
  return (
    <span className="listas-nome">
      <Link to={`/empresas/${encodeURIComponent(empresa.company_id)}`}>
        {empresa.nome.valor}
      </Link>
      <span className="listas-lugar">
        {TIPOS_DE_BLOQUEIO[tipo]}
        {tipo === "establishment" && <span className="mono"> {id}</span>}
      </span>
      {/* Uma linha para cada: separa os dois mesmo quando um deles falta. */}
      <span className="listas-lugar">
        Município:{" "}
        <ValorDoCampo campo={empresa.municipio} formatar={municipio} resumido />
      </span>
      <span className="listas-lugar">
        UF: <ValorDoCampo campo={empresa.uf} resumido />
      </span>
    </span>
  );
}
