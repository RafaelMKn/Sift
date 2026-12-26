import { useEffect, useRef } from "react";
import { CamposDeSite } from "./CamposDeSite";
import type { EmpresaEscolhida } from "./empresas";
import type { SitesDigitados } from "./formulario";

/** Empresas por página do formulário. */
export const EMPRESAS_NA_TELA = 20;

export type ErrosDeSite = ReadonlyMap<string, readonly (string | null)[]>;

/** O prefixo dos ids dos campos de uma empresa: a posição dela, não a identidade. */
export const grupoDe = (indice: number) => `iv-empresa-${indice}`;

function Paginas({
  pagina,
  paginas,
  aoMudar,
}: {
  pagina: number;
  paginas: number;
  aoMudar: (pagina: number) => void;
}) {
  if (paginas <= 1) return null;
  return (
    <nav className="pq-paginacao" aria-label="Páginas de empresas">
      <button
        type="button"
        className="btn ghost sm"
        aria-disabled={pagina === 1}
        onClick={() => pagina > 1 && aoMudar(pagina - 1)}
      >
        Empresas anteriores
      </button>
      <span aria-live="polite">
        Página {pagina} de {paginas}
      </span>
      <button
        type="button"
        className="btn ghost sm"
        aria-disabled={pagina === paginas}
        onClick={() => pagina < paginas && aoMudar(pagina + 1)}
      >
        Próximas empresas
      </button>
    </nav>
  );
}

/** Os sites de cada empresa, em páginas. O que foi digitado numa página fica ao mudar de página. */
export function SitesPorEmpresa({
  empresas,
  digitados,
  erros,
  pagina,
  aoMudarPagina,
  aoMudar,
  sugeridos,
  conferidos,
  erroDaConferencia,
  aoConferir,
}: {
  empresas: readonly EmpresaEscolhida[];
  digitados: SitesDigitados;
  erros: ErrosDeSite;
  pagina: number;
  aoMudarPagina: (pagina: number) => void;
  aoMudar: (identidade: string, valores: string[]) => void;
  /** Quantas empresas mantêm um site sugerido, em todas as páginas. */
  sugeridos: number;
  conferidos: boolean;
  erroDaConferencia: string | null;
  aoConferir: (conferidos: boolean) => void;
}) {
  const inicio = (pagina - 1) * EMPRESAS_NA_TELA;
  const titulo = useRef<HTMLHeadingElement>(null);
  const anterior = useRef(pagina);
  useEffect(() => {
    if (anterior.current === pagina) return;
    anterior.current = pagina;
    // Quem veio do resumo de erros já está no campo; os outros começam do alto da página nova.
    if (!document.activeElement?.closest(".iv-empresa"))
      titulo.current?.focus();
  }, [pagina]);
  return (
    <section aria-labelledby="iv-sites" className="iv-sites">
      <h3 id="iv-sites" ref={titulo} tabIndex={-1}>
        Site de cada empresa
      </h3>
      <p className="muted">
        De um a três por empresa. Escreva só o endereço, sem https:// e sem
        barra. Sem site, a empresa fica aguardando e não é investigada.
      </p>
      <div className="iv-empresas">
        {empresas
          .slice(inicio, inicio + EMPRESAS_NA_TELA)
          .map((empresa, posicao) => (
            <CamposDeSite
              key={empresa.identidade}
              grupo={grupoDe(inicio + posicao)}
              empresa={empresa}
              valores={digitados.get(empresa.identidade) ?? [""]}
              erros={erros.get(empresa.identidade)}
              aoMudar={(valores) => aoMudar(empresa.identidade, valores)}
            />
          ))}
      </div>
      <Paginas
        pagina={pagina}
        paginas={Math.ceil(empresas.length / EMPRESAS_NA_TELA)}
        aoMudar={aoMudarPagina}
      />
      {sugeridos > 0 && (
        <div>
          <label className="pq-opcao">
            <input
              id="iv-conferidos"
              type="checkbox"
              checked={conferidos}
              aria-invalid={erroDaConferencia !== null}
              aria-describedby={
                erroDaConferencia ? "iv-conferidos-erro" : undefined
              }
              onChange={(e) => aoConferir(e.target.checked)}
            />
            {sugeridos === 1
              ? "Conferi o site sugerido que mantive: ele é da empresa."
              : `Conferi os ${sugeridos.toLocaleString("pt-BR")} sites sugeridos que mantive: eles são das empresas.`}
          </label>
          {erroDaConferencia && (
            <p id="iv-conferidos-erro" className="pq-erro">
              {erroDaConferencia}
            </p>
          )}
        </div>
      )}
    </section>
  );
}
