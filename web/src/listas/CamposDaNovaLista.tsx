import { type FormEvent, type ReactNode, type Ref, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { useCarregar } from "../hooks";
import type { ErroDaCriacao } from "./useNovaLista";

/** Nome, oferta e envio de uma lista nova, com as falhas de cada um. */
export function CamposDaNovaLista({
  className,
  rotulo,
  criando,
  erro,
  nomeRef,
  aoCriar,
  children,
}: {
  className: string;
  /** Id do título que nomeia o formulário. */
  rotulo?: string;
  criando: boolean;
  erro: ErroDaCriacao | null;
  nomeRef?: Ref<HTMLInputElement>;
  aoCriar: (nome: string, ofertaId: string) => void;
  /** Título do formulário. */
  children?: ReactNode;
}) {
  const ofertas = useCarregar(() => api.listarPortfolio(false));
  const ativas = (ofertas.dados ?? []).filter((o) => o.ativo);
  const [nome, setNome] = useState("");
  const [escolhida, setEscolhida] = useState("");
  const oferta = ativas.find((o) => o.id === escolhida) ?? ativas[0];

  function enviar(evento: FormEvent) {
    evento.preventDefault();
    if (oferta && nome.trim()) aoCriar(nome.trim(), oferta.id);
  }

  return (
    <form className={className} aria-labelledby={rotulo} onSubmit={enviar}>
      {children}
      <label className="listas-campo">
        Nome da lista
        <input
          ref={nomeRef}
          className="input"
          value={nome}
          maxLength={200}
          required
          autoComplete="off"
          onChange={(e) => setNome(e.target.value)}
        />
      </label>
      <label className="listas-campo">
        Oferta do Portfólio
        <select
          className="input"
          value={oferta?.id ?? ""}
          required
          onChange={(e) => setEscolhida(e.target.value)}
        >
          {ativas.map((o) => (
            <option key={o.id} value={o.id}>
              {o.nome}
            </option>
          ))}
        </select>
      </label>
      {ofertas.erro && (
        <div className="listas-falha" role="alert">
          <p>{ofertas.erro}</p>
          <button
            type="button"
            className="btn ghost sm"
            onClick={ofertas.recarregar}
          >
            Carregar as ofertas de novo
          </button>
        </div>
      )}
      {ofertas.dados && ativas.length === 0 && (
        <p>
          Não há oferta ativa no Portfólio.{" "}
          <Link to="/fit">Cadastrar uma oferta</Link>
        </p>
      )}
      {erro && (
        <p key={erro.vez} className="listas-falha" role="alert">
          {erro.texto}
          {erro.lista && (
            <>
              {" "}
              <Link to={`/listas/${encodeURIComponent(erro.lista.list_id)}`}>
                Abrir a lista {erro.lista.nome}
              </Link>
            </>
          )}
        </p>
      )}
      <button
        type="submit"
        className="btn"
        aria-disabled={criando || !oferta || !nome.trim()}
      >
        {criando ? "Criando…" : "Criar lista"}
      </button>
    </form>
  );
}
