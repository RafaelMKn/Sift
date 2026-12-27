import { useRef } from "react";
import { Link, useNavigate } from "react-router-dom";
import { dia } from "../empresas/rotulos";
import { Bloqueios } from "../listas/Bloqueios";
import { CamposDaNovaLista } from "../listas/CamposDaNovaLista";
import { api } from "../listas/fonte";
import { Secao } from "../listas/Secao";
import type { Lista } from "../listas/tipos";
import { useNovaLista } from "../listas/useNovaLista";
import { juntarItens, usePaginado } from "../listas/usePaginado";

function NovaLista({ aoAchar }: { aoAchar: () => void }) {
  const navegar = useNavigate();
  const { criar, criando, erro } = useNovaLista(
    (lista) => navegar(`/listas/${encodeURIComponent(lista.list_id)}`),
    aoAchar,
  );
  return (
    <CamposDaNovaLista
      className="card listas-secao listas-form"
      rotulo="listas-nova"
      criando={criando}
      erro={erro}
      aoCriar={(nome, oferta) => void criar(nome, oferta)}
    >
      <h2 id="listas-nova">Nova lista</h2>
    </CamposDaNovaLista>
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
