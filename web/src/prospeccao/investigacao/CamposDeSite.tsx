import { useEffect, useId, useRef } from "react";
import { lugarDe, nomeDe } from "../../execucoes/investigacaoFrases";
import type { EmpresaEscolhida } from "./empresas";
import { usaSugestao } from "./formulario";
import { LIMITE_DE_SITES } from "./tipos";

/** O id do campo de site `n` (de 0) de um grupo; o resumo de erros leva o foco até ele. */
export const idDoSite = (grupo: string, n: number) => `${grupo}-site-${n}`;

/**
 * De um a três sites de uma empresa. A sugestão vem escrita no campo, com a origem ao lado,
 * enquanto a pessoa não a troca; o erro fica junto do campo.
 */
export function CamposDeSite({
  grupo,
  empresa,
  valores,
  erros,
  desabilitado = false,
  aoMudar,
}: {
  /** Prefixo dos ids dos campos. */
  grupo: string;
  empresa: EmpresaEscolhida;
  valores: readonly string[];
  erros: readonly (string | null)[] | undefined;
  desabilitado?: boolean;
  aoMudar: (valores: string[]) => void;
}) {
  const origem = useId();
  const nome = nomeDe(empresa.nome);
  const sugerido = usaSugestao(empresa, valores);
  const focarNovo = useRef(false);
  const ultimo = useRef<HTMLInputElement>(null);

  // Depois de "Adicionar outro site", o foco vai para o campo que apareceu.
  useEffect(() => {
    if (!focarNovo.current) return;
    focarNovo.current = false;
    if (valores.length > 1) ultimo.current?.focus();
  }, [valores.length]);

  return (
    <fieldset className="pq-grupo iv-empresa" disabled={desabilitado}>
      <legend>
        {nome}{" "}
        <span className="muted iv-lugar">
          {lugarDe(empresa.municipio, empresa.uf)}
        </span>
      </legend>
      {valores.map((valor, n) => {
        const id = idDoSite(grupo, n);
        const erro = erros?.[n];
        const ligados = [sugerido && origem, erro && `${id}-erro`];
        return (
          // biome-ignore lint/suspicious/noArrayIndexKey: os campos só crescem no fim; o índice é a identidade deles
          <div key={n} className="pq-campo">
            <label htmlFor={id}>
              {n === 0 ? "Site" : `Site ${n + 1}`}{" "}
              <span className="sr-only">de {nome}</span>
            </label>
            <input
              id={id}
              ref={n === valores.length - 1 ? ultimo : undefined}
              className="input"
              type="text"
              inputMode="url"
              autoCapitalize="none"
              autoComplete="off"
              spellCheck={false}
              value={valor}
              aria-invalid={Boolean(erro)}
              aria-describedby={ligados.filter(Boolean).join(" ") || undefined}
              onChange={(e) =>
                aoMudar(valores.map((v, i) => (i === n ? e.target.value : v)))
              }
            />
            {erro && (
              <p id={`${id}-erro`} className="pq-erro">
                {erro}
              </p>
            )}
          </div>
        );
      })}
      {sugerido && (
        <p id={origem} className="muted pq-dica">
          {empresa.sugestao?.doOpenStreetMap
            ? "Sugestão do OpenStreetMap. Confirme ou troque."
            : "Sugestão da busca de empresas. Confirme ou troque."}
        </p>
      )}
      {valores.length < LIMITE_DE_SITES && (
        <button
          type="button"
          className="btn ghost sm iv-mais-site"
          onClick={() => {
            focarNovo.current = true;
            aoMudar([...valores, ""]);
          }}
        >
          Adicionar outro site <span className="sr-only">para {nome}</span>
        </button>
      )}
    </fieldset>
  );
}
