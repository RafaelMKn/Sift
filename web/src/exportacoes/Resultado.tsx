/** O que aconteceu na geração: o arquivo, quem saiu, quem mudou e a entrega. */
import { type ReactNode, useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { NomeDoAlvo } from "../listas/NomeDoAlvo";
import {
  chaveDo,
  FALHAS_DA_MARCACAO,
  type ItemGravado,
  type Lead,
  MOTIVOS_DE_EXCLUSAO,
  type Resultado,
  rotulo,
} from "./tipos";

const leads = (n: number) => (n === 1 ? "1 Lead" : `${n} Leads`);

function Diferenca({
  titulo,
  explicacao,
  itens,
  nomes,
}: {
  titulo: string;
  explicacao: string;
  itens: (Lead & { motivo?: string })[];
  nomes: ItemGravado[];
}) {
  if (itens.length === 0) return null;
  return (
    <>
      <h3>
        {titulo} ({itens.length})
      </h3>
      <p className="muted">{explicacao}</p>
      <ul className="listas-linhas">
        {itens.map((l) => (
          <li key={chaveDo(l)}>
            <NomeDoAlvo
              tipo={l.alvo_tipo}
              id={l.alvo_id}
              empresa={
                nomes.find((n) => chaveDo(n) === chaveDo(l))?.empresa ?? null
              }
            />
            {l.motivo && <span>{rotulo(MOTIVOS_DE_EXCLUSAO, l.motivo)}</span>}
          </li>
        ))}
      </ul>
    </>
  );
}

function Entrega({ resultado }: { resultado: Resultado }) {
  const { pedida, marcados, falha } = resultado.entrega;
  if (!pedida) return null;
  // A marcação é uma gravação só: quando falha, nenhum Lead fica marcado.
  if (falha !== null)
    return (
      <p className="listas-falha" role="alert">
        {resultado.arquivo ? "O arquivo foi gerado, mas nenhum" : "Nenhum"} Lead
        foi marcado como entregue: {rotulo(FALHAS_DA_MARCACAO, falha)}. Dá para
        marcar pela lista, em “Registrar entrega”.
      </p>
    );
  if (marcados === 0) return <p>Nenhum Lead foi marcado como entregue.</p>;
  return <p>Marcados como entregues: {leads(marcados)}.</p>;
}

export function ResultadoDaGeracao({
  resultado,
  nomes,
  children,
}: {
  resultado: Resultado;
  /** A prévia ou o registro de onde o pedido saiu, para dar nome a quem mudou. */
  nomes: ItemGravado[];
  /** O que dá para fazer em seguida, ao lado do link para o registro. */
  children?: ReactNode;
}) {
  const titulo = useRef<HTMLHeadingElement>(null);
  useEffect(() => titulo.current?.focus(), []);
  const { arquivo, exportacao, diferenca } = resultado;
  return (
    <section className="card listas-secao" aria-labelledby="exportar-resultado">
      <h2 id="exportar-resultado" ref={titulo} tabIndex={-1}>
        {arquivo ? "Arquivo gerado" : "Nenhum arquivo foi gerado"}
      </h2>
      <p>
        {arquivo
          ? `${arquivo.nome} foi baixado com ${leads(exportacao.incluidos)}. Ele não foi enviado a ninguém.`
          : "Nenhum Lead passou na conferência, então nada foi baixado."}
      </p>
      <Entrega resultado={resultado} />
      <Diferenca
        titulo="Saíram"
        explicacao="Deixaram de passar na conferência e não estão no arquivo."
        itens={diferenca.sairam}
        nomes={nomes}
      />
      <Diferenca
        titulo="Mudaram"
        explicacao="Estão no arquivo com o valor conferido agora, diferente do da prévia."
        itens={diferenca.mudaram}
        nomes={nomes}
      />
      <span className="listas-acoes">
        {children}
        <Link
          className="btn ghost"
          to={`/exportacoes/${encodeURIComponent(exportacao.export_id)}`}
        >
          Ver o registro desta exportação
        </Link>
      </span>
    </section>
  );
}
