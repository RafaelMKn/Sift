/** Os Leads da prévia e do registro: quem entra, quem fica fora e por quê. */
import { NomeDoAlvo } from "../listas/NomeDoAlvo";
import {
  COLUNAS,
  chaveDo,
  type Item,
  type ItemGravado,
  MOTIVOS_DE_EXCLUSAO,
  MOTIVOS_DE_OMISSAO,
  rotulo,
} from "./tipos";

const EM_LISTA = new Intl.ListFormat("pt-BR");
const ficaFora = (n: number) =>
  n === 1 ? "Fica fora" : `Ficam fora ${n} campos`;

/** Uma linha por motivo: o servidor manda um item por telefone ou e-mail. */
function Omitidos({ campos }: { campos: ItemGravado["campos_omitidos"] }) {
  if (campos.length === 0) return null;
  const porMotivo = new Map<string, string[]>();
  for (const { campo, motivo } of campos) {
    const nomes = porMotivo.get(motivo) ?? [];
    porMotivo.set(motivo, [...nomes, rotulo(COLUNAS, campo)]);
  }
  return (
    <ul className="exportar-omitidos">
      {Array.from(porMotivo, ([motivo, nomes]) => (
        <li key={motivo}>
          {ficaFora(nomes.length)}: {EM_LISTA.format(new Set(nomes))} (
          {rotulo(MOTIVOS_DE_OMISSAO, motivo)})
        </li>
      ))}
    </ul>
  );
}

function Celulas({ celulas }: { celulas: Record<string, string> }) {
  return (
    <details>
      <summary>Ver o que vai no arquivo</summary>
      <dl className="exportar-celulas">
        {Object.entries(celulas).map(([coluna, valor]) => (
          <div key={coluna}>
            <dt>{rotulo(COLUNAS, coluna)}</dt>
            <dd>{valor || "vazio"}</dd>
          </div>
        ))}
      </dl>
    </details>
  );
}

function LinhaDoItem({ item }: { item: ItemGravado & Partial<Item> }) {
  return (
    <li>
      <NomeDoAlvo
        tipo={item.alvo_tipo}
        id={item.alvo_id}
        empresa={item.empresa}
      />
      {!item.incluido && (
        <span className="exportar-motivo">
          {item.motivo
            ? rotulo(MOTIVOS_DE_EXCLUSAO, item.motivo)
            : "Motivo não informado"}
        </span>
      )}
      <Omitidos campos={item.campos_omitidos} />
      {item.celulas && <Celulas celulas={item.celulas} />}
    </li>
  );
}

function Grupo({ titulo, itens }: { titulo: string; itens: ItemGravado[] }) {
  if (itens.length === 0) return null;
  return (
    <>
      <h3>
        {titulo} ({itens.length})
      </h3>
      <ul className="listas-linhas exportar-linhas">
        {itens.map((i) => (
          <LinhaDoItem key={chaveDo(i)} item={i} />
        ))}
      </ul>
    </>
  );
}

export function Grupos({ itens }: { itens: ItemGravado[] }) {
  return (
    <>
      <Grupo
        titulo="Entram no arquivo"
        itens={itens.filter((i) => i.incluido)}
      />
      <Grupo titulo="Ficam fora" itens={itens.filter((i) => !i.incluido)} />
    </>
  );
}
