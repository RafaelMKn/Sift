import {
  type ReactNode,
  type KeyboardEvent as TeclaReact,
  useEffect,
  useRef,
  useState,
} from "react";
import {
  Link,
  matchPath,
  NavLink,
  useLocation,
  useNavigate,
} from "react-router-dom";
import { api, EVENTO_CONFIG_IA_ATUALIZADA, ROTULO_PROVEDOR_IA } from "../api";
import { useCarregar } from "../hooks";
import { useTema } from "../tema";
import {
  BuscaIcon,
  CloseIcon,
  ConsultaIcon,
  EmpresasIcon,
  EstrategiaIcon,
  FilaIcon,
  FitIcon,
  ListasIcon,
  MenuIcon,
  MoonIcon,
  ProspectarIcon,
  ProvedorIcon,
  SunIcon,
} from "./Icons";
import { Wordmark } from "./Logo";
import "./Shell.css";

export function Shell({ children }: { children: ReactNode }) {
  const { pathname } = useLocation();
  const navegar = useNavigate();
  const filaAtiva = ["/", "/lojas/*"].some((rota) => matchPath(rota, pathname));
  const { tema, alternar } = useTema();
  const temaPreto = tema === "preto";
  const { dados: status, recarregar } = useCarregar(api.status);
  const ia = status?.ia;
  const [aberta, setAberta] = useState(false);
  const botaoMenu = useRef<HTMLButtonElement>(null);
  const botaoFechar = useRef<HTMLButtonElement>(null);
  const sidebar = useRef<HTMLElement>(null);

  function fechar() {
    setAberta(false);
    botaoMenu.current?.focus();
  }

  useEffect(() => {
    if (aberta) botaoFechar.current?.focus();
  }, [aberta]);

  // Ao escolher um destino, a gaveta fecha e o foco volta ao botão do menu,
  // mas só se ela estava aberta (no desktop o foco fica no conteúdo).
  const pathAnterior = useRef(pathname);
  const estavaAberta = useRef(aberta);
  useEffect(() => {
    estavaAberta.current = aberta;
  }, [aberta]);
  useEffect(() => {
    if (pathAnterior.current === pathname) return;
    pathAnterior.current = pathname;
    if (!estavaAberta.current) return;
    setAberta(false);
    botaoMenu.current?.focus();
  }, [pathname]);

  useEffect(() => {
    if (!aberta) return;
    function aoEsc(evento: KeyboardEvent) {
      if (evento.key !== "Escape" || evento.defaultPrevented) return;
      setAberta(false);
      botaoMenu.current?.focus();
    }
    document.addEventListener("keydown", aoEsc);
    return () => document.removeEventListener("keydown", aoEsc);
  }, [aberta]);

  // Mantém o Tab dentro da gaveta enquanto ela está aberta.
  function circularFoco(evento: TeclaReact<HTMLElement>) {
    if (!aberta || evento.key !== "Tab" || !sidebar.current) return;
    const focaveis = sidebar.current.querySelectorAll<HTMLElement>(
      "a[href], button:not(:disabled)",
    );
    const primeiro = focaveis[0];
    const ultimo = focaveis[focaveis.length - 1];
    if (!primeiro || !ultimo) return;
    if (evento.shiftKey && document.activeElement === primeiro) {
      evento.preventDefault();
      ultimo.focus();
    } else if (!evento.shiftKey && document.activeElement === ultimo) {
      evento.preventDefault();
      primeiro.focus();
    }
  }

  useEffect(() => {
    window.addEventListener(EVENTO_CONFIG_IA_ATUALIZADA, recarregar);
    return () =>
      window.removeEventListener(EVENTO_CONFIG_IA_ATUALIZADA, recarregar);
  }, [recarregar]);

  useEffect(() => {
    function aoAtalho(evento: KeyboardEvent) {
      if (
        evento.defaultPrevented ||
        evento.repeat ||
        evento.altKey ||
        evento.shiftKey ||
        !(evento.ctrlKey || evento.metaKey) ||
        evento.key.toLowerCase() !== "k" ||
        document.querySelector(
          'dialog[open], [role="dialog"][aria-modal="true"]',
        )
      )
        return;
      evento.preventDefault();
      navegar("/consulta");
    }
    window.addEventListener("keydown", aoAtalho);
    return () => window.removeEventListener("keydown", aoAtalho);
  }, [navegar]);

  return (
    <div className="shell">
      <aside
        id="navegacao-lateral"
        ref={sidebar}
        className="shell-sidebar sidebar"
        data-aberta={aberta ? "true" : undefined}
        onKeyDown={circularFoco}
      >
        <div className="side-head">
          <Link to="/" className="shell-wordmark">
            <Wordmark />
          </Link>
          <button
            ref={botaoFechar}
            className="shell-icon-button nav-close"
            type="button"
            aria-label="Fechar navegação"
            onClick={fechar}
          >
            <CloseIcon />
          </button>
        </div>
        <p className="side-label">Operação</p>
        <nav aria-label="Principal" className="side-nav">
          <Link
            to="/"
            className="menu-item"
            aria-current={filaAtiva ? "page" : undefined}
          >
            <FilaIcon />
            Fila
          </Link>
          <NavLink to="/consulta" end className="menu-item">
            <ConsultaIcon />
            Consulta
          </NavLink>
          <NavLink to="/prospectar" end className="menu-item">
            <ProspectarIcon />
            Prospectar
          </NavLink>
          <NavLink to="/empresas" className="menu-item">
            <EmpresasIcon />
            Empresas
          </NavLink>
          <NavLink to="/listas" className="menu-item">
            <ListasIcon />
            Listas
          </NavLink>
          <NavLink to="/fit" end className="menu-item">
            <FitIcon />
            Fit com portfólio
          </NavLink>
          <NavLink to="/estrategia" end className="menu-item">
            <EstrategiaIcon />
            Estratégia
          </NavLink>
          <NavLink to="/config" end className="menu-item">
            <ProvedorIcon />
            Provedor de IA
          </NavLink>
        </nav>
        <div className="shell-provider side-foot" aria-live="polite">
          {ia &&
            (ia.configurado ? (
              <>
                <strong>{ROTULO_PROVEDOR_IA[ia.provedor_ativo]}</strong>
                <br />
                <span className="mono">{ia.modelo}</span>
              </>
            ) : (
              <>
                <strong>Provedor de IA indisponível.</strong>{" "}
                {ia.motivo_indisponivel}
                <br />
                <Link to="/config">Configurar provedor</Link>
              </>
            ))}
        </div>
      </aside>
      <div
        className="shell-fundo"
        aria-hidden="true"
        data-aberta={aberta ? "true" : undefined}
        onClick={fechar}
      />
      <div className="shell-workspace">
        <header className="shell-header topbar">
          <div className="top-left">
            <button
              ref={botaoMenu}
              className="shell-icon-button top-mobile"
              type="button"
              aria-controls="navegacao-lateral"
              aria-expanded={aberta}
              aria-label="Abrir navegação"
              onClick={() => setAberta(true)}
            >
              <MenuIcon />
            </button>
            <Link to="/" className="shell-wordmark top-mobile">
              <Wordmark />
            </Link>
            <button
              className="top-search"
              type="button"
              aria-label="Buscar leads"
              aria-keyshortcuts="Control+K Meta+K"
              onClick={() => navegar("/consulta")}
            >
              <BuscaIcon />
              <span>Buscar leads</span>
              {/* biome-ignore lint/a11y/noAriaHiddenOnFocusable: dica de atalho decorativa; o botão que a contém já tem nome acessível */}
              <kbd aria-hidden="true">Ctrl / ⌘ K</kbd>
            </button>
          </div>
          <button
            className="shell-icon-button"
            type="button"
            aria-label="Tema preto"
            aria-pressed={temaPreto}
            title={temaPreto ? "Usar tema claro" : "Usar tema preto"}
            onClick={alternar}
          >
            {temaPreto ? <SunIcon /> : <MoonIcon />}
          </button>
        </header>
        <main className="shell-main">{children}</main>
      </div>
    </div>
  );
}
