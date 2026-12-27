import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { quantas } from "../empresas/rotulos";
import { useAviso } from "./Aviso";
import { IncluirDialogo } from "./IncluirDialogo";
import { ESCOPO } from "./tipos";
import "./Listas.css";

/** As empresas marcadas na base. Outro filtro começa a seleção de novo. */
export function useSelecao(filtros: string) {
  const [ativa, setAtiva] = useState(false);
  const [marcadas, setMarcadas] = useState<ReadonlySet<string>>(new Set());
  const limpar = useCallback(() => setMarcadas(new Set()), []);
  const anterior = useRef(filtros);
  useEffect(() => {
    if (anterior.current === filtros) return;
    anterior.current = filtros;
    limpar();
  }, [filtros, limpar]);
  return {
    ativa,
    marcadas,
    limpar,
    ligar: () => {
      setAtiva((era) => !era);
      limpar();
    },
    alternar: (id: string) =>
      setMarcadas((antes) => {
        const depois = new Set(antes);
        if (!depois.delete(id)) depois.add(id);
        return depois;
      }),
  };
}

export function SelecaoParaLista({
  selecao,
}: {
  selecao: ReturnType<typeof useSelecao>;
}) {
  const [incluindo, setIncluindo] = useState(false);
  const contagem = useRef<HTMLParagraphElement>(null);
  const { aviso, avisar } = useAviso();
  const n = selecao.marcadas.size;
  return (
    <div className="card listas-secao">
      <p ref={contagem} tabIndex={-1} aria-live="polite">
        {quantas(n, "empresa selecionada", "empresas selecionadas")}
      </p>
      <button
        type="button"
        className="btn"
        aria-disabled={n === 0}
        onClick={() => {
          if (n > 0) setIncluindo(true);
        }}
      >
        Incluir em uma lista
      </button>
      {aviso}
      {incluindo && (
        <IncluirDialogo
          leads={[...selecao.marcadas].map((id) => ({
            alvo_tipo: "company",
            alvo_id: id,
            escopo: ESCOPO,
          }))}
          motivo="selecao"
          destino={contagem}
          aoFechar={() => setIncluindo(false)}
          aoIncluir={(lista, incluidas) => {
            selecao.limpar();
            avisar(
              <>
                {incluidas === 0
                  ? "Já estavam na lista "
                  : `${quantas(incluidas, "empresa incluída", "empresas incluídas")} em `}
                <Link to={`/listas/${encodeURIComponent(lista.list_id)}`}>
                  {lista.nome}
                </Link>
                .
              </>,
            );
          }}
        />
      )}
    </div>
  );
}
