// O histórico de vendas: enviar, ver o que entrou e o que ficou de fora, trocar e remover (issue 333).
import { type ChangeEvent, useRef, useState } from "react";
import { AlertaComFoco, Falhou } from "./Avisos";
import { Confirmacao } from "./Confirmacao";
import {
  comAsPalavras,
  contar,
  emLinhas,
  motivoDoDescarte,
  nomeDaOferta,
  numero,
} from "./frases";
import {
  type Descarte,
  enviarPlanilha,
  type Historico,
  type OfertaDoHistorico,
  removerHistorico,
} from "./historico";
import { useEnvio } from "./useEnvio";
import type { Vendas } from "./useHistorico";

const saldo = ({ total, aceitos }: Historico) =>
  `${contar(aceitos, "linha entrou", "linhas entraram")} e ${contar(total - aceitos, "ficou", "ficaram")} de fora`;

function Ofertas({ ofertas }: { ofertas: OfertaDoHistorico[] }) {
  // O servidor lista toda oferta do arquivo, também com 0 e 0.
  if (ofertas.every((o) => o.ganhos + o.perdidos === 0))
    return <p>Nenhuma linha entrou. Corrija a planilha e troque o arquivo.</p>;
  return (
    <table className="est-tabela">
      <caption className="sr-only">Vendas por oferta</caption>
      <thead>
        <tr>
          <th scope="col">Oferta</th>
          <th scope="col">Ganhos</th>
          <th scope="col">Perdidos</th>
        </tr>
      </thead>
      <tbody>
        {ofertas.map((o) => (
          <tr key={o.oferta ?? ""}>
            <th scope="row">
              {nomeDaOferta(o.oferta)}{" "}
              {o.aviso && (
                <span className="tag warn">amostra insuficiente</span>
              )}
            </th>
            <td className="num">{numero(o.ganhos)}</td>
            <td className="num">{numero(o.perdidos)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Descartes({ descartes }: { descartes: Descarte[] }) {
  if (descartes.length === 0) return null;
  return (
    <>
      <h3>Linhas que ficaram de fora</h3>
      <ul>
        {descartes.map((d) => (
          <li key={d.codigo}>
            {motivoDoDescarte(d.codigo)} ({emLinhas(d.linhas, d.quantidade)})
          </li>
        ))}
      </ul>
      {descartes.some((d) => d.codigo === "alvo_nao_resolvido") && (
        <p>
          Se a empresa só tem o site e não está na sua base, inclua o CNPJ e
          envie de novo.
        </p>
      )}
    </>
  );
}

function Resumo({ historico }: { historico: Historico }) {
  return (
    <>
      <p>
        Enviado em {new Date(historico.criado_em).toLocaleDateString("pt-BR")}:{" "}
        {saldo(historico)}.
      </p>
      <Ofertas ofertas={historico.ofertas} />
      <Descartes descartes={historico.descartes} />
    </>
  );
}

interface Pendente {
  /** O histórico que a confirmação apaga: se ele mudar, ela fecha (L-110). */
  id: string;
  /** A planilha que entra no lugar; sem ela, é remoção. */
  arquivo?: File;
}

const daConfirmacao = (arquivo?: File) =>
  arquivo
    ? {
        titulo: "Trocar a planilha?",
        texto: `O histórico atual e as propostas feitas com ele serão apagados e substituídos por “${arquivo.name}”. As versões do cliente ideal já salvas continuam.`,
        confirmar: "Trocar",
      }
    : {
        titulo: "Remover o histórico de vendas?",
        texto:
          "As linhas enviadas e as propostas feitas com elas serão apagadas. As versões do cliente ideal já salvas continuam.",
        confirmar: "Remover",
      };

function Envio({ vendas }: { vendas: Vendas }) {
  const { historico, dados, avisar, anunciar } = vendas;
  const { enviar, enviando, erro, setErro } = useEnvio();
  const [pendente, setPendente] = useState<Pendente | null>(null);
  const campo = useRef<HTMLInputElement>(null);
  const remover = useRef<HTMLButtonElement>(null);
  const aberta = pendente && pendente.id === historico?.id ? pendente : null;

  const executar = (andamento: string, pedido: () => Promise<string>) =>
    enviar(async () => {
      avisar(andamento);
      try {
        anunciar(await pedido());
      } catch (e) {
        avisar("");
        throw e;
      } finally {
        setPendente(null);
        vendas.recarregar();
      }
    });

  const subir = async (arquivo: File, substitui: string | null) => {
    const lido = await comAsPalavras(
      enviarPlanilha(arquivo, substitui),
      dados?.parametros.maximo_de_linhas,
    );
    return `Planilha enviada: ${saldo(lido.historico)}.`;
  };

  const apagar = async (id: string) => {
    await comAsPalavras(removerHistorico(id));
    return "Histórico removido. As versões do cliente ideal salvas continuam.";
  };

  function escolher(e: ChangeEvent<HTMLInputElement>) {
    const arquivo = e.target.files?.[0];
    // Limpo, o campo aceita o mesmo arquivo outra vez.
    e.target.value = "";
    if (!arquivo) return;
    setErro(null);
    if (historico) setPendente({ id: historico.id, arquivo });
    else executar("Enviando a planilha…", () => subir(arquivo, null));
  }

  function confirmar({ id, arquivo }: Pendente) {
    if (arquivo) executar("Enviando a planilha…", () => subir(arquivo, id));
    else executar("Removendo o histórico…", () => apagar(id));
  }

  function cancelar({ arquivo }: Pendente) {
    setPendente(null);
    (arquivo ? campo : remover).current?.focus();
  }

  return (
    <>
      <p id="est-planilha-forma" className="muted">
        Planilha em CSV com as colunas Resultado (ganho ou perdido) e CNPJ ou
        Site. Oferta e Data são opcionais.
      </p>
      <div className="est-acoes est-arquivo">
        <input
          ref={campo}
          id="est-planilha"
          className="sr-only"
          type="file"
          accept=".csv,text/csv"
          aria-describedby="est-planilha-forma"
          aria-disabled={enviando}
          onClick={(e) => {
            if (enviando) e.preventDefault();
          }}
          onChange={escolher}
        />
        <label
          className={historico ? "btn ghost" : "btn"}
          htmlFor="est-planilha"
        >
          {historico ? "Trocar planilha" : "Enviar planilha"}
        </label>
        {historico && (
          <button
            ref={remover}
            className="btn ghost"
            type="button"
            aria-expanded={aberta !== null && !aberta.arquivo}
            aria-disabled={enviando}
            onClick={() => {
              if (enviando) return;
              setErro(null);
              setPendente({ id: historico.id });
            }}
          >
            Remover histórico
          </button>
        )}
      </div>
      {aberta && (
        <Confirmacao
          key={aberta.arquivo?.name ?? ""}
          {...daConfirmacao(aberta.arquivo)}
          enviando={enviando}
          semNome
          apaga
          aoConfirmar={() => confirmar(aberta)}
          aoCancelar={() => cancelar(aberta)}
        />
      )}
      <p ref={vendas.situacao} tabIndex={-1} role="status">
        {vendas.aviso}
      </p>
      {erro && <AlertaComFoco texto={erro} />}
    </>
  );
}

function SeletorDeOferta({ vendas }: { vendas: Vendas }) {
  return (
    <label className="est-campo">
      Oferta analisada
      <select
        className="input"
        value={vendas.oferta ?? ""}
        onChange={(e) => vendas.escolherOferta(e.target.value || null)}
      >
        {vendas.ofertas.map((o) => (
          <option key={o.oferta ?? ""} value={o.oferta ?? ""}>
            {nomeDaOferta(o.oferta)}
          </option>
        ))}
      </select>
    </label>
  );
}

export function HistoricoDeVendas({ vendas }: { vendas: Vendas }) {
  const { dados, erro, historico, recarregar } = vendas;
  return (
    <section className="card est-bloco" aria-labelledby="est-vendas">
      <h2 id="est-vendas">Histórico de vendas</h2>
      <p className="muted">
        Vendas ganhas e perdidas mostram quem compra: servem para propor e
        conferir o cliente ideal.
      </p>
      {erro && <Falhou erro={erro} tentar={recarregar} />}
      {!dados && !erro && <p role="status">Carregando o histórico…</p>}
      {dados && (
        <>
          {!dados.catalogo_ligado && (
            <p>
              O cadastro público de empresas está desligado: só a sua base é
              consultada.
            </p>
          )}
          {historico ? (
            <Resumo historico={historico} />
          ) : (
            <p>Nenhum histórico enviado.</p>
          )}
          {vendas.ofertas.length > 1 && <SeletorDeOferta vendas={vendas} />}
          <Envio vendas={vendas} />
        </>
      )}
    </section>
  );
}
