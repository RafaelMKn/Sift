/** Os Leads acionáveis da lista: filtros, total e ordem vêm do servidor. */
import { type FormEvent, useState } from "react";
import { Linha, nomeDo, type Pedir } from "./LinhaDoLead";
import { NomeDoAlvo } from "./NomeDoAlvo";
import { PainelDoBriefing } from "./PainelDoBriefing";
import { Secao } from "./Secao";
import {
  type Filtros,
  type LeadComEntrega,
  type Acionaveis as Pagina,
  SEM_FILTRO,
} from "./tipos";
import { UFS } from "./ufs";
import type { Paginado } from "./usePaginado";

const empresaDe = (l: LeadComEntrega) =>
  l.empresa?.company_id ?? (l.alvo_tipo === "company" ? l.alvo_id : null);

const filtrado = (f: Filtros) => Boolean(f.uf || f.ja_entregue || f.q);

function FormularioDeFiltros({
  aplicados,
  aoFiltrar,
}: {
  aplicados: Filtros;
  aoFiltrar: (filtros: Filtros) => void;
}) {
  const [rascunho, setRascunho] = useState(aplicados);

  function enviar(evento: FormEvent) {
    evento.preventDefault();
    aoFiltrar({ ...rascunho, q: rascunho.q.trim() });
  }

  return (
    <form className="listas-filtros" aria-label="Filtros" onSubmit={enviar}>
      <label className="listas-campo">
        Nome da empresa
        <input
          type="search"
          className="input"
          maxLength={200}
          autoComplete="off"
          value={rascunho.q}
          onChange={(e) => setRascunho({ ...rascunho, q: e.target.value })}
        />
      </label>
      <label className="listas-campo">
        UF
        <select
          className="input"
          value={rascunho.uf}
          onChange={(e) => setRascunho({ ...rascunho, uf: e.target.value })}
        >
          <option value="">Todas</option>
          {UFS.map((uf) => (
            <option key={uf} value={uf}>
              {uf}
            </option>
          ))}
        </select>
      </label>
      <label className="listas-campo">
        Entrega
        <select
          className="input"
          value={rascunho.ja_entregue}
          onChange={(e) =>
            setRascunho({
              ...rascunho,
              ja_entregue: e.target.value as Filtros["ja_entregue"],
            })
          }
        >
          <option value="">Todas</option>
          <option value="false">Ainda não entregues</option>
          <option value="true">Já entregues</option>
        </select>
      </label>
      <span className="listas-acoes">
        <button type="submit" className="btn sm">
          Filtrar
        </button>
        <button
          type="button"
          className="btn ghost sm"
          onClick={() => {
            setRascunho(SEM_FILTRO);
            aoFiltrar(SEM_FILTRO);
          }}
        >
          Limpar filtros
        </button>
      </span>
    </form>
  );
}

function contagem(total: number, comFiltro: boolean): string {
  const leads = total === 1 ? "Lead acionável" : "Leads acionáveis";
  return `${total} ${leads}${comFiltro ? " com estes filtros" : ""}.`;
}

export function Acionaveis({
  ofertaId,
  filtros,
  aoFiltrar,
  leitura,
  titular,
  pedir,
}: {
  ofertaId: string;
  filtros: Filtros;
  aoFiltrar: (filtros: Filtros) => void;
  leitura: Paginado<Pagina>;
  titular: { current: HTMLElement | null };
  pedir: Pedir;
}) {
  const semQualificacao = leitura.erro?.codigo === "qualificacao_indisponivel";
  const total = leitura.dados?.total;
  const [aberto, setAberto] = useState<LeadComEntrega | null>(null);
  const empresaAberta = aberto && empresaDe(aberto);
  return (
    <>
      <Secao
        id="lista-acionaveis"
        titulo="Leads acionáveis"
        explicacao="Leads qualificados para a oferta desta lista e sem bloqueio de contato, na ordem do ranking."
        leitura={leitura}
        titular={titular}
        quantos={(d) => d.acionaveis.length + d.nao_conferidos.length}
        vazio={
          filtrado(filtros)
            ? "Nenhum Lead acionável com estes filtros."
            : "Esta lista ainda não tem Leads acionáveis."
        }
        topo={
          semQualificacao ? undefined : (
            <>
              <FormularioDeFiltros aplicados={filtros} aoFiltrar={aoFiltrar} />
              <p className="listas-total" aria-live="polite">
                {typeof total === "number" &&
                  contagem(total, filtrado(filtros))}
              </p>
            </>
          )
        }
        substituto={
          semQualificacao ? (
            <div className="listas-indisponivel">
              <p>
                <strong>
                  A qualificação ainda não está ligada neste Sift.
                </strong>
              </p>
              <p>
                Por isso não dá para dizer quem é acionável. Isso não quer dizer
                que não haja ninguém: a lista de pesquisa continua completa.
              </p>
            </div>
          ) : undefined
        }
      >
        {(d) => (
          <>
            <ul className="listas-linhas">
              {d.acionaveis.map((l) => (
                <Linha
                  key={l.membership_id}
                  lead={l}
                  acoes={["entregar", "bloquear"]}
                  pedir={pedir}
                  verBriefing={empresaDe(l) ? () => setAberto(l) : undefined}
                />
              ))}
            </ul>
            {d.nao_conferidos.length > 0 && (
              <>
                <h3>Contato não conferido</h3>
                <p className="muted">
                  Estes passariam, mas o contato gravado não pôde ser comparado
                  com os bloqueios. Confira o contato antes de abordar.
                </p>
                <ul className="listas-linhas">
                  {d.nao_conferidos.map((l) => (
                    <li key={l.membership_id}>
                      <NomeDoAlvo
                        tipo={l.alvo_tipo}
                        id={l.alvo_id}
                        empresa={l.empresa}
                      />
                      <span className="tag warn">Não conferido</span>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </>
        )}
      </Secao>
      {aberto && empresaAberta && (
        <PainelDoBriefing
          key={aberto.membership_id}
          nome={nomeDo(aberto)}
          empresaId={empresaAberta}
          ofertaId={ofertaId}
          alvo={aberto}
          destino={titular}
          aoFechar={() => setAberto(null)}
        />
      )}
    </>
  );
}
