import { type FormEvent, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api as apiGeral } from "../api";
import { dia } from "../empresas/rotulos";
import { useCarregar } from "../hooks";
import { Bloqueios } from "../listas/Bloqueios";
import { api } from "../listas/fonte";
import { Secao } from "../listas/Secao";
import type { Lista } from "../listas/tipos";
import { useNovaLista } from "../listas/useNovaLista";
import { juntarItens, usePaginado } from "../listas/usePaginado";

function NovaLista({ aoAchar }: { aoAchar: () => void }) {
  const ofertas = useCarregar(() => apiGeral.listarPortfolio(false));
  const ativas = (ofertas.dados ?? []).filter((o) => o.ativo);
  const [nome, setNome] = useState("");
  const [ofertaEscolhida, setOferta] = useState("");
  const oferta = ativas.find((o) => o.id === ofertaEscolhida) ?? ativas[0];
  const navegar = useNavigate();
  const { criar, criando, erro } = useNovaLista(
    (lista) => navegar(`/listas/${encodeURIComponent(lista.list_id)}`),
    aoAchar,
  );

  function enviar(evento: FormEvent) {
    evento.preventDefault();
    if (oferta && nome.trim()) void criar(nome.trim(), oferta.id);
  }

  return (
    <form
      className="card listas-secao listas-form"
      aria-labelledby="listas-nova"
      onSubmit={enviar}
    >
      <h2 id="listas-nova">Nova lista</h2>
      <label className="listas-campo">
        Nome da lista
        <input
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
          onChange={(e) => setOferta(e.target.value)}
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

export default function Listas() {
  const listas = usePaginado(api.listas, juntarItens<Lista>);
  const titulo = useRef<HTMLElement>(null);
  return (
    <div className="page listas">
      <header className="page-head">
        <div>
          <h1>Listas</h1>
          <p>Listas de Leads por oferta, entrega e bloqueio de contato.</p>
        </div>
      </header>
      <NovaLista aoAchar={listas.recarregar} />
      <Secao
        id="listas-suas"
        titulo="Suas listas"
        leitura={listas}
        titular={titulo}
        quantos={(d) => d.itens.length}
        vazio="Nenhuma lista ainda. Crie a primeira no formulário acima."
      >
        {(d) => (
          <ul className="listas-linhas">
            {d.itens.map((l) => (
              <li key={l.list_id}>
                <span className="listas-nome">
                  <Link to={`/listas/${encodeURIComponent(l.list_id)}`}>
                    {l.nome}
                  </Link>
                  <span className="listas-lugar">
                    Criada em {dia(l.criada_em)}
                  </span>
                </span>
              </li>
            ))}
          </ul>
        )}
      </Secao>
      <Bloqueios />
    </div>
  );
}
