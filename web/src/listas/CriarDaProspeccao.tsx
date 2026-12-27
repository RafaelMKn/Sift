/** Na prospecção concluída: criar a lista com os Leads dela (issue 330). */
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { CamposDaNovaLista } from "./CamposDaNovaLista";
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
  const [lista, setLista] = useState<ListaDeProspeccao | null>(null);
  const primeiro = useRef<HTMLInputElement>(null);
  useEffect(() => primeiro.current?.focus(), []);
  const { criar, criando, erro } = useNovaLista<ListaDeProspeccao>(
    setLista,
    () => {},
    (pedido) =>
      api.criarDeProspeccao({ ...pedido, prospecting_run_id: prospeccaoId }),
    descrever,
  );

  if (lista) return <Criada lista={lista} />;
  return (
    <CamposDaNovaLista
      className="listas-form listas-prospeccao"
      criando={criando}
      erro={erro}
      nomeRef={primeiro}
      aoCriar={(nome, oferta) => void criar(nome, oferta)}
    />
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
