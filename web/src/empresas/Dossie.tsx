// O dossiê da empresa: afirmações com evidência, oportunidades, briefing e linha do tempo.
// Todo texto gravado entra como texto: nada dele vira elemento ou link.
import {
  type ReactNode,
  type Ref,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import { useCarregar } from "../hooks";
import { Briefing } from "./BriefingDoDossie";
import { SitesDasUnidades } from "./confirmacao-site/SitesDasUnidades";
import {
  type Afirmacao,
  type Analise,
  carregarDossie,
  type Dossie,
  type Evento,
  type OfertaDoDossie,
} from "./dossie";
import { Evidencias } from "./Evidencias";
import { Cobertura, ListaDeGates } from "./Gates";
import { dia, TEXTO_BLOQUEADO } from "./rotulos";
import {
  ESTADOS_DA_AFIRMACAO,
  GRUPOS,
  rotuloDaNatureza,
  rotuloDaOportunidade,
  rotuloDoCampo,
  rotuloDoEvento,
  rotuloDoFit,
  rotuloDoMotivo,
} from "./rotulosDoDossie";
import { nomeDoAlvo } from "./Secoes";
import type { DetalheDaEmpresa } from "./tipos";

function Secao({
  id,
  titulo,
  alvo,
  children,
}: {
  id: string;
  titulo: string;
  /** Recebe o foco quando o controle que o tinha sai da tela. */
  alvo?: Ref<HTMLHeadingElement>;
  children: ReactNode;
}) {
  return (
    <section className="card emp-secao emp-larga" aria-labelledby={id}>
      <h2 id={id} ref={alvo} tabIndex={alvo ? -1 : undefined}>
        {titulo}
      </h2>
      {children}
    </section>
  );
}

function ItemDeAfirmacao({ a, dono }: { a: Afirmacao; dono: string }) {
  const estado = ESTADOS_DA_AFIRMACAO[a.estado] ?? {
    texto: a.estado,
    classe: "neutral",
  };
  const rotulo = rotuloDoCampo(a.campo);
  return (
    <li data-claim={a.claim_id}>
      <p className="emp-rotulo">
        {rotulo} · {dono}
      </p>
      <p>
        <span className={`tag dot ${estado.classe}`}>{estado.texto}</span>{" "}
        <span className="muted">{rotuloDaNatureza(a.natureza)}</span>
      </p>
      {a.valor !== null && <p className="emp-texto">{a.valor}</p>}
      {a.contato_bloqueado && <p className="muted">{TEXTO_BLOQUEADO}</p>}
      {estado.frase && !a.contato_bloqueado && (
        <p className="muted">{estado.frase}</p>
      )}
      {a.corrigido && <p className="muted">Valor corrigido por uma pessoa.</p>}
      <Evidencias evidencias={a.evidencias} de={`${rotulo}, ${dono}`} />
    </li>
  );
}

function Rubricas({
  afirmacoes,
  cobertura,
  dono,
}: {
  afirmacoes: readonly Afirmacao[];
  cobertura: Dossie["cobertura"];
  dono: (id: string | null) => string;
}) {
  return (
    <Secao id="emp-afirmacoes" titulo="Afirmações por rubrica">
      <Cobertura cobertura={cobertura} dono={dono} />
      {GRUPOS.map(([grupo, titulo]) => {
        const itens = afirmacoes.filter((a) => a.grupo === grupo);
        const sempre =
          grupo === "presenca_institucional" ||
          grupo === "maturidade_atendimento";
        if (itens.length === 0 && !sempre) return null;
        return (
          <div key={grupo}>
            <h3>{titulo}</h3>
            {itens.length === 0 ? (
              <p className="muted">Nenhuma afirmação gravada.</p>
            ) : (
              <ul className="emp-itens">
                {itens.map((a) => (
                  <ItemDeAfirmacao
                    key={a.claim_id}
                    a={a}
                    dono={dono(a.establishment_id)}
                  />
                ))}
              </ul>
            )}
          </div>
        );
      })}
    </Secao>
  );
}

function Fit({ analise }: { analise: Analise }) {
  return (
    <div>
      <h4>Fit com a oferta</h4>
      <p>
        {rotuloDoFit(analise.fit_estado)}
        {analise.fit_nota !== null && ` · nota ${analise.fit_nota} de 10`}
      </p>
      <Evidencias evidencias={analise.fit_evidencias} de="Fit com a oferta" />
    </div>
  );
}

function Ressalvas({
  analise,
  afirmacoes,
}: {
  analise: Analise;
  afirmacoes: readonly Afirmacao[];
}) {
  return (
    <>
      {analise.condicoes.length > 0 && (
        <div>
          <h4>Condições</h4>
          <ul>
            {analise.condicoes.map((c) => (
              <li key={c}>{c}</li>
            ))}
          </ul>
        </div>
      )}
      {analise.contraindicacoes.length > 0 && (
        <div>
          <h4>Contraindicações</h4>
          <ul className="emp-itens">
            {analise.contraindicacoes.map((c) => (
              <li key={c.descricao}>
                <p className="emp-texto">{c.descricao}</p>
                <Evidencias
                  de={c.descricao}
                  evidencias={afirmacoes
                    .filter((a) => c.claim_ids.includes(a.claim_id))
                    .flatMap((a) => a.evidencias)}
                />
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  );
}

interface Contexto {
  id: string;
  dossie: Dossie;
  dono: (id: string | null) => string;
  aoEditar: (novo: Dossie) => void;
}

function Oferta({ oferta, c }: { oferta: OfertaDoDossie; c: Contexto }) {
  const vigente = oferta.analises.at(-1);
  if (!vigente) return null;
  return (
    <li className="emp-analise">
      <h3>
        {oferta.nome ?? oferta.oferta_id} · {c.dono(oferta.establishment_id)}
      </h3>
      <p>
        {rotuloDaOportunidade(vigente.estado)} · analisada em{" "}
        <time dateTime={vigente.criada_em}>{dia(vigente.criada_em)}</time>
      </p>
      <p className="muted">{vigente.motivos.map(rotuloDoMotivo).join("; ")}</p>
      <Fit analise={vigente} />
      <Ressalvas analise={vigente} afirmacoes={c.dossie.afirmacoes} />
      <Briefing
        empresa={c.id}
        analises={oferta.analises}
        afirmacoes={c.dossie.afirmacoes}
        editavel={c.dossie.edicao_habilitada}
        aoEditar={c.aoEditar}
      />
    </li>
  );
}

function Oportunidades({ c }: { c: Contexto }) {
  return (
    <Secao id="emp-oportunidades" titulo="Oportunidades e briefing">
      {c.dossie.ofertas.length === 0 ? (
        <p className="muted">Nenhuma oportunidade gravada para esta empresa.</p>
      ) : (
        <ul className="emp-itens">
          {c.dossie.ofertas.map((o) => (
            <Oferta
              key={JSON.stringify([o.oferta_id, o.establishment_id])}
              oferta={o}
              c={c}
            />
          ))}
        </ul>
      )}
    </Secao>
  );
}

const hora = (instante: string) =>
  new Date(instante).toLocaleTimeString("pt-BR", {
    hour: "2-digit",
    minute: "2-digit",
  });

function LinhaDoTempo({ eventos }: { eventos: readonly Evento[] }) {
  return (
    <Secao id="emp-linha-do-tempo" titulo="Linha do tempo da investigação">
      <p className="muted">
        Aparecem só as investigações que deixaram evidência desta empresa.
        Descartes ainda não são ligados à empresa.
      </p>
      {eventos.length === 0 ? (
        <p className="muted">Nenhuma investigação registrada.</p>
      ) : (
        <ol className="emp-linha-do-tempo">
          {eventos.map((e, i) => (
            // A lista é só de leitura e não muda de ordem.
            // biome-ignore lint/suspicious/noArrayIndexKey: eventos iguais no mesmo instante são possíveis
            <li key={i}>
              <time dateTime={e.quando}>
                {dia(e.quando)} {hora(e.quando)}
              </time>{" "}
              · Investigação {e.investigacao} · {rotuloDoEvento(e.evento)}
              {e.motivo !== null && ` · motivo: ${e.motivo}`}
            </li>
          ))}
        </ol>
      )}
    </Secao>
  );
}

const ACOES = [
  {
    id: "emp-atualizar",
    nome: "Atualizar",
    texto: "Busca as fontes de novo: usa a rede.",
  },
  {
    id: "emp-reanalisar",
    nome: "Reanalisar",
    texto: "Refaz a análise só com o que já está guardado: não usa a rede.",
  },
] as const;

function Acoes() {
  return (
    <Secao id="emp-acoes-do-dossie" titulo="Atualizar ou reanalisar">
      {ACOES.map((a) => (
        <div key={a.id} className="emp-acoes">
          <button
            type="button"
            className="btn"
            aria-disabled="true"
            aria-describedby={a.id}
          >
            {a.nome}
          </button>
          <span id={a.id}>{a.texto}</span>
        </div>
      ))}
      <p className="muted">As duas ações ainda não estão disponíveis.</p>
    </Secao>
  );
}

function Indisponivel({
  id,
  titulo,
  texto,
}: {
  id: string;
  titulo: string;
  texto: string;
}) {
  return (
    <Secao id={id} titulo={titulo}>
      <p>
        <strong>Indisponível.</strong> <span className="muted">{texto}</span>
      </p>
    </Secao>
  );
}

/**
 * Vale o que chegou por último: a leitura ou a resposta de uma edição. Edição
 * gravada durante uma releitura pede outra, porque a que está a caminho pode ser
 * anterior a ela.
 */
function useEdicao(lido: Dossie | null, lendo: boolean, reler: () => void) {
  const [editado, setEditado] = useState<Dossie | null>(null);
  const [base, setBase] = useState(lido);
  if (base !== lido) {
    setBase(lido);
    setEditado(null);
  }
  const emVoo = useRef(lendo);
  useEffect(() => {
    emVoo.current = lendo;
  }, [lendo]);
  const aoEditar = useCallback(
    (novo: Dossie) => {
      setEditado(novo);
      if (emVoo.current) reler();
    },
    [reler],
  );
  return { dossie: editado ?? lido, aoEditar };
}

function SecaoDosGates({
  empresa,
  gates,
  erro,
  reler,
}: {
  empresa: DetalheDaEmpresa;
  gates: Dossie["gates"];
  /** A releitura falhou: o que está na tela é o de antes. */
  erro: string | null;
  reler: () => void;
}) {
  const titulo = useRef<HTMLHeadingElement>(null);
  return (
    <Secao id="emp-gates" titulo="Gates" alvo={titulo}>
      {erro && (
        <div className="emp-acoes">
          <p role="alert">O dossiê não foi atualizado. {erro}</p>
          <button
            type="button"
            className="btn"
            onClick={() => {
              // O botão sai da tela assim que a leitura começa.
              titulo.current?.focus();
              reler();
            }}
          >
            Carregar o dossiê de novo
          </button>
        </div>
      )}
      <ListaDeGates
        gates={gates}
        dono={(alvo) => nomeDoAlvo(empresa.unidades, alvo)}
      />
      <SitesDasUnidades empresa={empresa} gates={gates ?? []} aoMudar={reler} />
    </Secao>
  );
}

export function DossieDaEmpresa({ empresa }: { empresa: DetalheDaEmpresa }) {
  const id = empresa.company_id;
  const { dados, erro, carregando, recarregar } = useCarregar(
    () => carregarDossie(id),
    [id],
  );
  const { dossie, aoEditar } = useEdicao(dados, carregando, recarregar);

  if (!dossie)
    return (
      <Secao id="emp-dossie" titulo="Dossiê">
        {carregando || !erro ? (
          <p className="muted" role="status">
            Carregando o dossiê…
          </p>
        ) : (
          <>
            <p role="alert">{erro}</p>
            <div className="emp-acoes">
              <button type="button" className="btn" onClick={recarregar}>
                Carregar o dossiê de novo
              </button>
            </div>
          </>
        )}
      </Secao>
    );

  const dono = (alvo: string | null) => nomeDoAlvo(empresa.unidades, alvo);
  return (
    <>
      <Acoes />
      <Indisponivel
        id="emp-reputacao"
        titulo="Reputação"
        texto="O Sift ainda não tem fonte de reputação."
      />
      <Rubricas
        afirmacoes={dossie.afirmacoes}
        cobertura={dossie.cobertura}
        dono={dono}
      />
      <Oportunidades c={{ id, dossie, dono, aoEditar }} />
      <SecaoDosGates
        empresa={empresa}
        gates={dossie.gates}
        erro={erro}
        reler={recarregar}
      />
      <LinhaDoTempo eventos={dossie.linha_do_tempo} />
    </>
  );
}
