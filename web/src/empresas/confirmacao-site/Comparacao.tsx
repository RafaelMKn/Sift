import { useId } from "react";
import { enderecoWeb, rotuloDaFonte } from "../rotulos";
import { Quando } from "../Valor";
import type { SituacaoDoSite, TrechoDoSite } from "./fonte";
import type { Cadastro } from "./identidade";

function Fonte({ url }: { url: string }) {
  if (!enderecoWeb(url)) return <span>Fonte sem endereço web</span>;
  return (
    <a href={url} target="_blank" rel="noopener noreferrer">
      {rotuloDaFonte(url)}
      <span className="sr-only"> (abre em outra aba)</span>
    </a>
  );
}

export function Comparacao({
  cadastro,
  situacao,
  escolha,
  escolher,
}: {
  cadastro: Cadastro;
  situacao: SituacaoDoSite;
  escolha: TrechoDoSite | null;
  escolher: (t: TrechoDoSite) => void;
}) {
  const grupo = useId();
  const { trechos, trechos_total: total } = situacao;
  return (
    <div className="site-comparacao">
      <div>
        <h4>Cadastro da empresa</h4>
        <strong>{cadastro.nome}</strong>
        <p>
          <span>{cadastro.municipio || "Município não informado"}</span> ·{" "}
          <span>{cadastro.uf || "UF não informada"}</span>
        </p>
        {cadastro.enderecoProtegido && (
          <p className="muted">
            Não mostramos o endereço porque pode ser residencial.
          </p>
        )}
      </div>
      <div>
        <h4>Site da empresa</h4>
        <strong>{situacao.dominio}</strong>
        <fieldset>
          <legend>Escolha um trecho lido no site</legend>
          {total > trechos.length && (
            <p className="muted">
              Mostrando os {trechos.length} mais recentes de {total}.
            </p>
          )}
          {trechos.map((t) => {
            const id = `${grupo}-${t.evidence_id}`;
            return (
              <div className="site-trecho" key={t.evidence_id}>
                <label>
                  <input
                    type="radio"
                    name={grupo}
                    checked={escolha === t}
                    onChange={() => escolher(t)}
                    aria-describedby={id}
                    required
                  />
                  {t.trecho}
                </label>
                <div id={id} className="muted">
                  <Fonte url={t.url} />
                  {" · "}
                  <Quando lidoEm={t.lido_em} gravadoEm={t.lido_em} />
                </div>
              </div>
            );
          })}
        </fieldset>
      </div>
    </div>
  );
}
