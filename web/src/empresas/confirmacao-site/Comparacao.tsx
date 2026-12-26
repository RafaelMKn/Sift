import { useId } from "react";
import { rotuloDaFonte } from "../rotulos";
import { Quando } from "../Valor";
import { elegiveis, type LeituraSite } from "./identidade";

type Trecho = LeituraSite["trechos"][number];

export function Comparacao({
  leitura,
  escolha,
  escolher,
}: {
  leitura: LeituraSite;
  escolha: Trecho | null;
  escolher: (t: Trecho) => void;
}) {
  const grupo = useId();
  const trechos = elegiveis(leitura);
  return (
    <div className="site-comparacao">
      <div>
        <h3>Cadastro da empresa</h3>
        <strong>{leitura.nome}</strong>
        <p>
          <span>{leitura.municipio || "Município não informado"}</span> ·{" "}
          <span>{leitura.uf || "UF não informada"}</span>
        </p>
        {leitura.enderecoProtegido && (
          <p className="muted">
            Não mostramos o endereço porque pode ser residencial.
          </p>
        )}
      </div>
      <div>
        <h3>Site da empresa</h3>
        <strong>{leitura.dominio}</strong>
        <fieldset>
          <legend>Escolha um trecho lido no site</legend>
          {trechos.length === 0 && (
            <p>Nenhum trecho disponível para esta unidade.</p>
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
                  <a href={t.fonte} target="_blank" rel="noopener noreferrer">
                    {rotuloDaFonte(t.fonte)}
                    <span className="sr-only"> (abre em outra aba)</span>
                  </a>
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
