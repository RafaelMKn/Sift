/** Na prospecção concluída: criar a lista com os Leads dela (issue 330). */
import { type FormEvent, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api as apiGeral } from "../api";
import { useCarregar } from "../hooks";
import { api, ErroDeListas } from "./fonte";
import type { ListaDeProspeccao } from "./tipos";
import { useNovaLista } from "./useNovaLista";
import "./Listas.css";

/** Cada recusa do contrato, com o que a pessoa faz agora. */
const RECUSAS: Record<string, string> = {
  prospeccao_inexistente:
    "Esta prospecção não foi encontrada. Abra Prospectar e comece por lá.",
  prospeccao_nao_concluida:
    "A prospecção ainda não terminou. Espere todas as empresas escolhidas serem processadas e tente de novo.",
  prospeccao_sem_leads:
    "Nenhuma empresa desta prospecção tem qualificação para esta oferta. Escolha outra oferta ou confira se as empresas já foram qualificadas.",
  qualificacao_indisponivel:
    "A qualificação não está ligada neste Sift, então não dá para montar a lista. Peça a quem cuida da instalação para ligá-la.",
  listas_indisponiveis:
    "As listas não estão ligadas neste Sift. Peça a quem cuida da instalação para ligar o banco.",
  banco_ocupado:
    "O Sift está ocupado agora. Espere um instante e envie de novo.",
  pedido_invalido: "Confira o nome e a oferta e envie de novo.",
  listas_falharam:
    "Não foi possível gravar a lista. Envie de novo: o mesmo pedido não cria duas.",
};

const descrever = (erro: Error) =>
  (erro instanceof ErroDeListas && Object.hasOwn(RECUSAS, erro.codigo)
    ? RECUSAS[erro.codigo]
    : undefined) ?? erro.message;

const empresas = (n: number) => (n === 1 ? "1 Lead" : `${n} Leads`);

function Criada({ lista }: { lista: ListaDeProspeccao }) {
  const aviso = useRef<HTMLDivElement>(null);
  useEffect(() => aviso.current?.focus(), []);
  return (
    <div ref={aviso} tabIndex={-1} role="status">
      <p>
        {lista.criada ? "Lista criada" : "Esta lista já tinha sido criada"} com{" "}
        {empresas(lista.leads)}.
      </p>
      {lista.sem_qualificacao > 0 && (
        <p>
          Ficaram de fora por não ter qualificação para a oferta:{" "}
          {lista.sem_qualificacao}.
        </p>
      )}
      <Link className="btn" to={`/listas/${encodeURIComponent(lista.list_id)}`}>
        Abrir a lista {lista.nome}
      </Link>
    </div>
  );
}

function Formulario({ prospeccaoId }: { prospeccaoId: string }) {
  const ofertas = useCarregar(() => apiGeral.listarPortfolio(false));
  const ativas = (ofertas.dados ?? []).filter((o) => o.ativo);
  const [nome, setNome] = useState("");
  const [escolhida, setEscolhida] = useState("");
  const [lista, setLista] = useState<ListaDeProspeccao | null>(null);
  const oferta = ativas.find((o) => o.id === escolhida) ?? ativas[0];
  const primeiro = useRef<HTMLInputElement>(null);
  useEffect(() => primeiro.current?.focus(), []);
  const { criar, criando, erro } = useNovaLista<ListaDeProspeccao>(
    setLista,
    () => {},
    (pedido) =>
      api.criarDeProspeccao({ ...pedido, prospecting_run_id: prospeccaoId }),
    descrever,
  );

  function enviar(evento: FormEvent) {
    evento.preventDefault();
    if (oferta && nome.trim()) void criar(nome.trim(), oferta.id);
  }

  if (lista) return <Criada lista={lista} />;
  return (
    <form className="listas-form listas-prospeccao" onSubmit={enviar}>
      <label className="listas-campo">
        Nome da lista
        <input
          ref={primeiro}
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

export function CriarDaProspeccao({ prospeccaoId }: { prospeccaoId: string }) {
  const [aberto, setAberto] = useState(false);
  return (
    <section
      className="card listas listas-secao"
      aria-labelledby="lista-da-prospeccao"
    >
      <h2 id="lista-da-prospeccao">Lista desta prospecção</h2>
      <p className="muted">
        Com a prospecção concluída, guarde os Leads dela em uma lista para uma
        oferta.
      </p>
      {aberto ? (
        <Formulario prospeccaoId={prospeccaoId} />
      ) : (
        <button
          type="button"
          className="btn ghost"
          onClick={() => setAberto(true)}
        >
          Criar lista com estes Leads
        </button>
      )}
    </section>
  );
}
