import { type ReactNode, useState } from "react";
import { Link } from "react-router-dom";
import { type Destino, Dialogo } from "./Dialogo";
import { api } from "./fonte";
import {
  type Alvo,
  type Lista,
  MAXIMO_DE_LEADS,
  type MotivoDeEntrada,
} from "./tipos";
import { juntarItens, usePaginado } from "./usePaginado";

/** Escolhe a lista e inclui os Leads: todos ou nenhum, como a API grava. */
export function IncluirDialogo({
  leads,
  motivo,
  destino,
  aoIncluir,
  aoFechar,
  children,
}: {
  leads: Alvo[];
  motivo: MotivoDeEntrada;
  destino: Destino;
  aoIncluir: (lista: Lista, incluidos: number) => void;
  aoFechar: () => void;
  children?: ReactNode;
}) {
  const listas = usePaginado(api.listas, juntarItens<Lista>);
  const [escolhida, setEscolhida] = useState("");
  const itens = listas.dados?.itens ?? [];
  const lista = itens.find((l) => l.list_id === escolhida) ?? itens[0];
  const demais = leads.length > MAXIMO_DE_LEADS;
  return (
    <Dialogo
      titulo="Incluir em uma lista"
      confirmar="Incluir na lista"
      impedido={!lista || leads.length === 0 || demais}
      destino={destino}
      aoFechar={aoFechar}
      aoConfirmar={async () => {
        if (!lista) return;
        const { alterados } = await api.incluir(lista.list_id, leads, motivo);
        aoIncluir(lista, alterados);
      }}
    >
      {children}
      {demais && (
        <p className="listas-falha">
          Inclua no máximo {MAXIMO_DE_LEADS} por vez.
        </p>
      )}
      {listas.pedindo === "inicio" && <p role="status">Carregando listas…</p>}
      {listas.erro && (
        <div className="listas-falha" role="alert">
          <p>{listas.erro.message}</p>
          <button
            type="button"
            className="btn ghost sm"
            onClick={listas.recarregar}
          >
            Tentar de novo
          </button>
        </div>
      )}
      {listas.dados && itens.length === 0 && (
        <p>
          Você ainda não tem listas. <Link to="/listas">Criar uma lista</Link>
        </p>
      )}
      {lista && (
        <label className="listas-campo">
          Lista
          <select
            className="input"
            value={lista.list_id}
            onChange={(e) => setEscolhida(e.target.value)}
          >
            {itens.map((l) => (
              <option key={l.list_id} value={l.list_id}>
                {l.nome}
              </option>
            ))}
          </select>
        </label>
      )}
      {listas.dados?.proxima && (
        <button
          type="button"
          className="btn ghost sm"
          aria-disabled={listas.pedindo !== null}
          onClick={listas.carregarMais}
        >
          Carregar mais listas
        </button>
      )}
    </Dialogo>
  );
}
