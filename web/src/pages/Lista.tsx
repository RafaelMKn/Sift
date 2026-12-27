import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { dia } from "../empresas/rotulos";
import { useCarregar } from "../hooks";
import { useAviso } from "../listas/Aviso";
import { BloquearDialogo } from "../listas/BloquearDialogo";
import { Dialogo, Escolha } from "../listas/Dialogo";
import { api, ErroDeListas } from "../listas/fonte";
import { NomeDoAlvo, nomeEmTexto } from "../listas/NomeDoAlvo";
import { Secao } from "../listas/Secao";
import {
  type Acionaveis,
  type Evento,
  type LeadComEntrega,
  type LeadDaPesquisa,
  MOTIVOS_DE_ENTRADA,
  MOTIVOS_DE_SAIDA,
  MOTIVOS_DO_LEAD_BLOQUEADO,
  type MotivoDeSaida,
  TIPOS_DE_BLOQUEIO,
} from "../listas/tipos";
import { juntarItens, type Paginado, usePaginado } from "../listas/usePaginado";

const MOTIVOS = { ...MOTIVOS_DE_ENTRADA, ...MOTIVOS_DE_SAIDA };

const juntarAcionaveis = (antes: Acionaveis, mais: Acionaveis): Acionaveis => ({
  acionaveis: [...antes.acionaveis, ...mais.acionaveis],
  nao_conferidos: [...antes.nao_conferidos, ...mais.nao_conferidos],
  proxima: mais.proxima,
});

type Acao = "entregar" | "retirar" | "bloquear";
interface Pedida {
  acao: Acao;
  lead: LeadComEntrega;
  destino: { current: HTMLElement | null };
}
type Pedir = (acao: Acao, lead: LeadComEntrega) => void;

const nomeDo = (l: LeadComEntrega) =>
  nomeEmTexto(l.alvo_tipo, l.alvo_id, l.empresa);

/** Na recusa, o nome de cada Lead bloqueado; outro erro segue como veio. */
function emLinguagemComum(erro: unknown, pedidos: LeadComEntrega[]): unknown {
  if (!(erro instanceof ErroDeListas) || erro.bloqueados.length === 0)
    return erro;
  const quais = erro.bloqueados.map((b) => {
    const lead = pedidos.find(
      (l) => l.alvo_tipo === b.alvo_tipo && l.alvo_id === b.alvo_id,
    );
    const nome = lead
      ? nomeDo(lead)
      : `${TIPOS_DE_BLOQUEIO[b.alvo_tipo as LeadComEntrega["alvo_tipo"]]} ${b.alvo_id}`;
    return `${nome} (${MOTIVOS_DO_LEAD_BLOQUEADO[b.motivo_do_bloqueio]})`;
  });
  return new Error(
    `A entrega não foi registrada. Bloqueado: ${quais.join("; ")}.`,
  );
}

/** Só a lista de pesquisa diz quem está bloqueado; os prontos nunca estão. */
type LeadDaLinha = LeadComEntrega & Partial<LeadDaPesquisa>;

function Bloqueado({ lead }: { lead: LeadDaLinha }) {
  if (!lead.bloqueado) return null;
  return (
    <span className="listas-bloqueado">
      <span className="tag warn">Bloqueado</span>
      {lead.motivo_do_bloqueio && (
        <span className="listas-lugar">
          Não registre entrega:{" "}
          {MOTIVOS_DO_LEAD_BLOQUEADO[lead.motivo_do_bloqueio]}.
        </span>
      )}
    </span>
  );
}

function Linha({
  lead,
  acoes,
  pedir,
}: {
  lead: LeadDaLinha;
  acoes: Acao[];
  pedir: Pedir;
}) {
  const rotulos: Record<Acao, string> = {
    entregar: "Registrar entrega",
    retirar: "Retirar",
    bloquear: "Bloquear",
  };
  return (
    <li>
      <NomeDoAlvo
        tipo={lead.alvo_tipo}
        id={lead.alvo_id}
        empresa={lead.empresa}
      />
      {lead.ja_entregue && <span className="tag ok">Entregue</span>}
      <span className="listas-acoes">
        <Bloqueado lead={lead} />
        {acoes
          .filter(
            (a) => a !== "entregar" || !(lead.ja_entregue || lead.bloqueado),
          )
          .map((a) => (
            <button
              key={a}
              type="button"
              className="btn ghost sm"
              aria-label={`${rotulos[a]}: ${nomeDo(lead)}`}
              onClick={() => pedir(a, lead)}
            >
              {rotulos[a]}
            </button>
          ))}
      </span>
    </li>
  );
}

function Prontos({
  leitura,
  titular,
  pedir,
}: {
  leitura: Paginado<Acionaveis>;
  titular: { current: HTMLElement | null };
  pedir: Pedir;
}) {
  const semQualificacao = leitura.erro?.codigo === "qualificacao_indisponivel";
  return (
    <Secao
      id="lista-prontos"
      titulo="Prontos para abordar"
      explicacao="Leads qualificados para a oferta desta lista e sem bloqueio de contato."
      leitura={leitura}
      titular={titular}
      quantos={(d) => d.acionaveis.length + d.nao_conferidos.length}
      vazio="Nenhum Lead está pronto para abordar agora."
      substituto={
        semQualificacao ? (
          <div className="listas-indisponivel">
            <p>
              <strong>A qualificação ainda não está ligada neste Sift.</strong>
            </p>
            <p>
              Por isso não dá para dizer quem está pronto para abordar. Isso não
              quer dizer que não haja ninguém: a lista de pesquisa continua
              completa.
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
  );
}

function Confirmacoes({
  listId,
  pedida,
  aoConcluir,
  aoFalhar,
  aoFechar,
}: {
  listId: string;
  pedida: Pedida;
  aoConcluir: (mensagem: string) => void;
  aoFalhar: () => void;
  aoFechar: () => void;
}) {
  const [motivo, setMotivo] = useState<MotivoDeSaida>("retirada_manual");
  const { acao, lead, destino } = pedida;
  const nome = nomeDo(lead);
  if (acao === "bloquear")
    return (
      <BloquearDialogo
        titulo="Bloquear contato"
        tipo={lead.alvo_tipo}
        valor={lead.alvo_id}
        destino={destino}
        aoFechar={aoFechar}
        aoFalhar={aoFalhar}
        aoBloquear={() => aoConcluir(`Bloqueio registrado: ${nome}.`)}
      >
        <p>
          Bloquear {nome}? Sai dos prontos para abordar em todas as listas.
          {lead.alvo_tipo === "company" &&
            " As unidades dela também ficam bloqueadas."}
        </p>
      </BloquearDialogo>
    );
  if (acao === "retirar")
    return (
      <Dialogo
        titulo="Retirar da lista"
        confirmar="Retirar da lista"
        perigo
        destino={destino}
        aoFechar={aoFechar}
        aoFalhar={aoFalhar}
        aoConfirmar={async () => {
          const { alterados } = await api.retirar(listId, [lead], motivo);
          // Outra aba já tinha retirado: o pedido não muda nada.
          aoConcluir(
            alterados === 0
              ? `${nome} já não estava nesta lista. Nada mudou.`
              : `Retirada da lista: ${nome}.`,
          );
        }}
      >
        <p>
          Retirar {nome} desta lista? A empresa continua na base; o histórico
          guarda a saída.
        </p>
        <Escolha
          rotulo="Motivo da retirada"
          opcoes={MOTIVOS_DE_SAIDA}
          valor={motivo}
          aoMudar={setMotivo}
        />
      </Dialogo>
    );
  return (
    <Dialogo
      titulo="Registrar entrega"
      confirmar="Registrar entrega"
      destino={destino}
      aoFechar={aoFechar}
      aoFalhar={aoFalhar}
      aoConfirmar={async () => {
        try {
          await api.entregar(listId, [lead]);
        } catch (e) {
          throw emLinguagemComum(e, [lead]);
        }
        aoConcluir(`Entrega registrada: ${nome}.`);
      }}
    >
      <p>
        Marcar {nome} como já entregue para a oferta desta lista? O registro não
        pode ser desfeito.
      </p>
    </Dialogo>
  );
}

/** O evento não tem id: os que coincidem em tudo levam a ordem entre eles. */
function comChave(eventos: Evento[]): [string, Evento][] {
  const vistos = new Map<string, number>();
  return eventos.map((e) => {
    const base = `${e.membership_id} ${e.em} ${e.presente} ${e.motivo}`;
    const vez = vistos.get(base) ?? 0;
    vistos.set(base, vez + 1);
    return [`${base} ${vez}`, e];
  });
}

function Leads({ id }: { id: string }) {
  const pesquisa = usePaginado(
    (depois) => api.pesquisa(id, depois),
    juntarItens<LeadDaPesquisa>,
  );
  const prontos = usePaginado(
    (depois) => api.acionaveis(id, depois),
    juntarAcionaveis,
  );
  const historico = usePaginado(
    (depois) => api.historico(id, depois),
    juntarItens<Evento>,
  );
  const tituloPesquisa = useRef<HTMLElement>(null);
  const tituloProntos = useRef<HTMLElement>(null);
  const tituloHistorico = useRef<HTMLElement>(null);
  const [pedida, setPedida] = useState<Pedida | null>(null);
  const { aviso, avisar } = useAviso();

  const reler = () => {
    pesquisa.recarregar();
    prontos.recarregar();
    historico.recarregar();
  };

  const pedirDe =
    (destino: Pedida["destino"]): Pedir =>
    (acao, lead) =>
      setPedida({ acao, lead, destino });

  return (
    <>
      {aviso}
      <Secao
        id="lista-pesquisa"
        titulo="Lista de pesquisa"
        explicacao="Todos os Leads desta lista, prontos ou não."
        leitura={pesquisa}
        titular={tituloPesquisa}
        quantos={(d) => d.itens.length}
        vazio="Nenhum Lead nesta lista. Inclua empresas pela tela Empresas."
      >
        {(d) => (
          <ul className="listas-linhas">
            {d.itens.map((l) => (
              <Linha
                key={l.membership_id}
                lead={l}
                acoes={["entregar", "retirar", "bloquear"]}
                pedir={pedirDe(tituloPesquisa)}
              />
            ))}
          </ul>
        )}
      </Secao>
      <Prontos
        leitura={prontos}
        titular={tituloProntos}
        pedir={pedirDe(tituloProntos)}
      />
      <Secao
        id="lista-historico"
        titulo="Histórico"
        explicacao="Entradas e saídas, com o motivo."
        leitura={historico}
        titular={tituloHistorico}
        quantos={(d) => d.itens.length}
        vazio="Nenhuma entrada ou saída ainda."
      >
        {(d) => (
          <ul className="listas-linhas">
            {comChave(d.itens).map(([chave, e]) => (
              <li key={chave}>
                <NomeDoAlvo
                  tipo={e.alvo_tipo}
                  id={e.alvo_id}
                  empresa={e.empresa}
                />
                <span className="listas-lugar">
                  {e.presente ? "Entrou" : "Saiu"}: {MOTIVOS[e.motivo]} ·{" "}
                  {dia(e.em)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Secao>
      {pedida && (
        <Confirmacoes
          listId={id}
          pedida={pedida}
          aoFechar={() => setPedida(null)}
          aoFalhar={reler}
          aoConcluir={(mensagem) => {
            avisar(mensagem);
            reler();
          }}
        />
      )}
    </>
  );
}

function PaginaDaLista({ id }: { id: string }) {
  const { dados, erro, carregando, recarregar } = useCarregar(async () => {
    try {
      return { lista: await api.lista(id) };
    } catch (e) {
      if (e instanceof ErroDeListas && e.codigo === "lista_inexistente")
        return { lista: null };
      throw e;
    }
  }, [id]);
  const titulo = useRef<HTMLHeadingElement>(null);
  const lista = dados?.lista;
  useEffect(() => {
    if (lista && document.activeElement === document.body)
      titulo.current?.focus({ preventScroll: true });
  }, [lista]);

  return (
    <div className="page listas">
      <nav className="listas-voltar" aria-label="Localização">
        <Link to="/listas">Listas</Link>
        <span aria-hidden="true">›</span>
        <span aria-current="page">{lista?.nome ?? "Lista"}</span>
      </nav>
      {carregando && <p role="status">Carregando a lista…</p>}
      {!carregando && erro && (
        <div className="card listas-secao">
          <h1>Não foi possível carregar a lista</h1>
          <p role="alert">{erro}</p>
          <button type="button" className="btn" onClick={recarregar}>
            Tentar de novo
          </button>
        </div>
      )}
      {lista === null && (
        <div className="card listas-secao">
          <h1>Lista não encontrada</h1>
          <p>Não existe lista com esse endereço.</p>
          <Link className="btn" to="/listas">
            Ver as listas
          </Link>
        </div>
      )}
      {lista && (
        <>
          <header className="page-head">
            <div>
              <h1 ref={titulo} tabIndex={-1}>
                {lista.nome}
              </h1>
              <p>Criada em {dia(lista.criada_em)}</p>
            </div>
          </header>
          <Leads id={lista.list_id} />
        </>
      )}
    </div>
  );
}

/** Uma instância por lista: a página nunca mostra os Leads da anterior. */
export default function Lista() {
  const { id = "" } = useParams();
  return <PaginaDaLista key={id} id={id} />;
}
