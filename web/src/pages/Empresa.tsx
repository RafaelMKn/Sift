import { type ReactNode, type RefObject, useEffect } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import { DossieDaEmpresa } from "../empresas/Dossie";
import { lerEmpresa } from "../empresas/fonte";
import {
  Apelidos,
  Contatos,
  Identidade,
  Recursos,
  Unidades,
} from "../empresas/Secoes";
import type { DetalheDaEmpresa } from "../empresas/tipos";
import { useDevolverFoco } from "../empresas/useDevolverFoco";
import { Procedencia } from "../empresas/Valor";
import { useCarregar } from "../hooks";
import { AcoesDaEmpresa } from "../listas/AcoesDaEmpresa";
import "./Empresas.css";

/** A lista de onde a pessoa veio, com os filtros; aberta direto, a base inteira. */
function useVoltarParaALista() {
  const estado: unknown = useLocation().state;
  const filtros =
    typeof estado === "object" && estado !== null && "filtros" in estado
      ? estado.filtros
      : null;
  return {
    pathname: "/empresas",
    search: typeof filtros === "string" && filtros ? `?${filtros}` : "",
  };
}

/**
 * A aba traz o nome como a API o entrega (já mascarado). Ao abrir a empresa pela
 * lista, o foco vai para o título, sem tirar de quem já está em outro lugar.
 */
function useTituloDaEmpresa(nome: string | undefined, alvo: Titulo) {
  useEffect(() => {
    if (nome === undefined) return;
    const anterior = document.title;
    document.title = `${nome} · Sift`;
    if (document.activeElement === document.body)
      alvo.current?.focus({ preventScroll: true });
    return () => {
      document.title = anterior;
    };
  }, [nome, alvo]);
}

type Titulo = RefObject<HTMLHeadingElement | null>;

function Estado({
  titulo,
  alvo,
  children,
}: {
  titulo: string;
  alvo: Titulo;
  children: ReactNode;
}) {
  return (
    <div className="card emp-secao">
      <h1 className="page-title" ref={alvo} tabIndex={-1}>
        {titulo}
      </h1>
      {children}
    </div>
  );
}

function Conteudo({
  empresa,
  alvo,
}: {
  empresa: DetalheDaEmpresa;
  alvo: Titulo;
}) {
  return (
    <>
      <header className="page-head">
        <div>
          <h1 ref={alvo} tabIndex={-1}>
            {empresa.nome.valor}
          </h1>
          <Procedencia leitura={empresa.nome} comLink />
        </div>
      </header>
      <AcoesDaEmpresa empresa={empresa} />
      <div className="emp-grade">
        <Identidade empresa={empresa} />
        <Unidades unidades={empresa.unidades} />
        <Contatos empresa={empresa} />
        <Apelidos empresa={empresa} />
        <Recursos empresa={empresa} />
        <DossieDaEmpresa id={empresa.company_id} unidades={empresa.unidades} />
      </div>
    </>
  );
}

function PaginaDaEmpresa({ id }: { id: string }) {
  const lista = useVoltarParaALista();
  const { dados, erro, carregando, recarregar } = useCarregar(
    async () => ({ empresa: await lerEmpresa(id) }),
    [id],
  );
  const { alvo, marcar } = useDevolverFoco(carregando);
  const titulo = alvo as Titulo;
  const empresa = dados?.empresa;
  useTituloDaEmpresa(empresa?.nome.valor, titulo);

  return (
    <div className="page empresas">
      <nav className="emp-voltar" aria-label="Localização">
        <Link to={lista}>Empresas</Link>
        <span aria-hidden="true">›</span>
        <span aria-current="page">{empresa?.nome.valor ?? "Empresa"}</span>
      </nav>
      {carregando && (
        <div className="card emp-carregando" role="status">
          <span className="emp-barra" />
          <span className="emp-barra curta" />
          <p className="muted">Carregando a empresa…</p>
        </div>
      )}
      {!carregando && erro && (
        <Estado titulo="Não foi possível carregar a empresa" alvo={titulo}>
          <p role="alert">{erro}</p>
          <div className="emp-acoes">
            <button
              type="button"
              className="btn"
              onClick={() => {
                marcar();
                recarregar();
              }}
            >
              Tentar de novo
            </button>
          </div>
        </Estado>
      )}
      {empresa === null && (
        <Estado titulo="Empresa não encontrada" alvo={titulo}>
          <p>Não existe empresa com esse endereço na sua base.</p>
          <div className="emp-acoes">
            <Link className="btn" to={lista}>
              Ver as empresas
            </Link>
          </div>
        </Estado>
      )}
      {empresa && <Conteudo empresa={empresa} alvo={titulo} />}
    </div>
  );
}

/** Uma instância por empresa: a página nunca mostra os dados da anterior. */
export default function Empresa() {
  const { id = "" } = useParams();
  return <PaginaDaEmpresa key={id} id={id} />;
}
