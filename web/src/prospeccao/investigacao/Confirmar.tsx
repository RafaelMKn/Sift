import { type FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { mensagemDoErro } from "../../execucoes/fonte";
import { nomeDe } from "../../execucoes/investigacaoFrases";
import { useEnvioUnico } from "../../pages/ProspectarEnvio";
import { CamposDeLimite, idDoLimite } from "./CamposDeLimite";
import { idDoSite } from "./CamposDeSite";
import type { EmpresaEscolhida } from "./empresas";
import {
  CAMPOS_DE_LIMITE,
  type CampoDeLimite,
  conferirLimites,
  conferirTodosOsSites,
  limitesIniciais,
  type PropostaDeLimite,
  type SitesDigitados,
  sitesIniciais,
} from "./formulario";
import { Revisao } from "./Revisao";
import {
  EMPRESAS_NA_TELA,
  type ErrosDeSite,
  grupoDe,
  SitesPorEmpresa,
} from "./SitesPorEmpresa";
import type { PedidoDeInicio } from "./tipos";

/** Quantos erros o resumo lista; o resto entra na contagem. */
const ERROS_NO_RESUMO = 10;

interface ErroDoCampo {
  id: string;
  texto: string;
  /** A página de empresas em que o campo está; nula fora da lista. */
  pagina: number | null;
}
interface Erros {
  limites: Partial<Record<CampoDeLimite, string>>;
  sites: ErrosDeSite;
  conferencia: string | null;
}
const SEM_ERROS: Erros = { limites: {}, sites: new Map(), conferencia: null };

const NOME_DO_LIMITE: Record<CampoDeLimite, string> = {
  acoes: "Ações",
  dados: "Dados",
  tokens: "Tokens de IA",
};

/** Os erros na ordem da tela, com o campo e a página de cada um. */
function listarErros(
  erros: Erros,
  empresas: readonly EmpresaEscolhida[],
): ErroDoCampo[] {
  const lista: ErroDoCampo[] = CAMPOS_DE_LIMITE.flatMap((campo) => {
    const texto = erros.limites[campo];
    return texto
      ? [
          {
            id: idDoLimite(campo),
            texto: `${NOME_DO_LIMITE[campo]}: ${texto}`,
            pagina: null,
          },
        ]
      : [];
  });
  empresas.forEach((empresa, indice) => {
    erros.sites.get(empresa.identidade)?.forEach((texto, n) => {
      if (texto)
        lista.push({
          id: idDoSite(grupoDe(indice), n),
          texto: `${nomeDe(empresa.nome)}: ${texto}`,
          pagina: Math.floor(indice / EMPRESAS_NA_TELA) + 1,
        });
    });
  });
  if (erros.conferencia)
    lista.push({ id: "iv-conferidos", texto: erros.conferencia, pagina: null });
  return lista;
}

function ResumoDosErros({
  erros,
  aoIr,
}: {
  erros: readonly ErroDoCampo[];
  aoIr: (erro: ErroDoCampo) => void;
}) {
  const resto = erros.length - ERROS_NO_RESUMO;
  return (
    <>
      <strong>
        {erros.length === 1
          ? "Corrija 1 campo antes de continuar."
          : `Corrija ${erros.length} campos antes de continuar.`}
      </strong>
      <ul>
        {erros.slice(0, ERROS_NO_RESUMO).map((erro) => (
          <li key={erro.id}>
            <a
              href={`#${erro.id}`}
              onClick={(e) => {
                e.preventDefault();
                aoIr(erro);
              }}
            >
              {erro.texto}
            </a>
          </li>
        ))}
        {resto > 0 && <li>e mais {resto}.</li>}
      </ul>
    </>
  );
}

/**
 * A confirmação do limite e dos sites, em dois passos: preencher e revisar. Só o botão da
 * revisão envia, uma vez, com o que está na tela naquele momento.
 */
export function ConfirmarInvestigacao({
  empresas,
  proposta,
  atual,
  leituraAtiva,
  enviar: enviarPedido,
}: {
  /** As empresas que ainda esperam para começar. Pode diminuir com a tela aberta. */
  empresas: readonly EmpresaEscolhida[];
  /** O último teto lido permite preservar o rascunho, mas não autoriza o envio sozinho. */
  proposta: PropostaDeLimite;
  atual: boolean;
  leituraAtiva: boolean;
  /** Resolve quando o servidor aceitou; quem chama troca a tela. */
  enviar: (pedido: PedidoDeInicio) => Promise<unknown>;
}) {
  const { sugestao, candidatos } = proposta;
  const [revisando, setRevisando] = useState(false);
  const [digitados, setDigitados] = useState(() => limitesIniciais(sugestao));
  const [sites, setSites] = useState<SitesDigitados>(() =>
    sitesIniciais(empresas),
  );
  const [conferidos, setConferidos] = useState(false);
  const [paginaPedida, setPagina] = useState(1);
  const [erros, setErros] = useState<Erros>(SEM_ERROS);
  const [falha, setFalha] = useState<string | null>(null);
  const [inicialmente] = useState(empresas.length);
  const { ocupado, enviar, gesto } = useEnvioUnico();
  const titulo = useRef<HTMLHeadingElement>(null);
  const resumo = useRef<HTMLDivElement>(null);
  const voltou = useRef(false);

  const conferencia = useMemo(
    () => conferirTodosOsSites(empresas, sites),
    [empresas, sites],
  );
  const limites = conferirLimites(digitados, sugestao);
  const listados = listarErros(erros, empresas);
  const paginas = Math.max(1, Math.ceil(empresas.length / EMPRESAS_NA_TELA));
  const pagina = Math.min(paginaPedida, paginas);
  const sairam = inicialmente - empresas.length;

  // Uma revisão interrompida não pode voltar sozinha com outros números.
  useEffect(() => {
    if (!revisando || (atual && limites.ok)) return;
    voltou.current = true;
    setRevisando(false);
  }, [atual, limites.ok, revisando]);

  useEffect(() => {
    if (revisando || !voltou.current) return;
    voltou.current = false;
    titulo.current?.focus();
  }, [revisando]);

  function revisar(e: FormEvent) {
    e.preventDefault();
    if (!atual) return;
    const novos: Erros = {
      limites: limites.ok ? {} : limites.erros,
      sites: conferencia.erros,
      conferencia:
        conferencia.sugeridos > 0 && !conferidos
          ? "Confira os sites sugeridos e marque a caixa, ou apague os que não servem."
          : null,
    };
    if (listarErros(novos, empresas).length === 0) {
      setErros(SEM_ERROS);
      setFalha(null);
      setRevisando(true);
      return;
    }
    flushSync(() => setErros(novos));
    resumo.current?.focus();
  }

  function irAoCampo(erro: ErroDoCampo) {
    if (erro.pagina !== null) flushSync(() => setPagina(erro.pagina ?? 1));
    document.getElementById(erro.id)?.focus();
  }

  if (atual && revisando && limites.ok) {
    const pedido: PedidoDeInicio = {
      confirmacao_orcamento: limites.limites,
      sites: conferencia.sites,
    };
    const confirmar = () => {
      setFalha(null);
      void enviar(
        async (concluir) => {
          await enviarPedido(pedido);
          concluir();
        },
        (e) => setFalha(mensagemDoErro(e)),
      );
    };
    return (
      <>
        <AvisoDeSaida empresas={sairam} />
        <Revisao
          leituraAtiva={leituraAtiva}
          pedido={pedido}
          semSite={conferencia.semSite}
          bytesPorEmpresa={Math.floor(sugestao.bytes / candidatos)}
          ocupado={ocupado}
          erro={falha}
          aoConfirmar={gesto(confirmar)}
          aoVoltar={() => {
            voltou.current = true;
            setRevisando(false);
          }}
        />
      </>
    );
  }

  return (
    <form className="card pq-form" onSubmit={revisar} noValidate>
      <div className="iv-titulo">
        <h2 ref={titulo} tabIndex={-1}>
          Confirme o limite e os sites
        </h2>
        <p>
          {leituraAtiva
            ? "A leitura de sites está ligada. Confirmar o limite e os sites inicia a leitura deles."
            : "O leitor de sites está desligado. Você pode confirmar os sites e o limite sem iniciar leituras reais."}
        </p>
        <AvisoDeSaida empresas={sairam} />
      </div>
      {listados.length > 0 && (
        <div
          ref={resumo}
          tabIndex={-1}
          role="alert"
          className="pq-resumo-erros"
        >
          <ResumoDosErros erros={listados} aoIr={irAoCampo} />
        </div>
      )}
      <CamposDeLimite
        proposta={proposta}
        digitados={digitados}
        erros={erros.limites}
        aoMudar={(campo, valor) => {
          setDigitados((antes) => ({ ...antes, [campo]: valor }));
          setErros((antes) => ({
            ...antes,
            limites: { ...antes.limites, [campo]: undefined },
          }));
        }}
      />
      <SitesPorEmpresa
        empresas={empresas}
        digitados={sites}
        erros={erros.sites}
        pagina={pagina}
        aoMudarPagina={setPagina}
        aoMudar={(identidade, valores) => {
          setSites((antes) => new Map(antes).set(identidade, valores));
          setErros((antes) => {
            const restantes = new Map(antes.sites);
            restantes.delete(identidade);
            return { ...antes, sites: restantes };
          });
        }}
        sugeridos={conferencia.sugeridos}
        conferidos={conferidos}
        erroDaConferencia={erros.conferencia}
        aoConferir={(marcado) => {
          setConferidos(marcado);
          setErros((antes) => ({ ...antes, conferencia: null }));
        }}
      />
      <div className="pq-acoes">
        {atual ? (
          <button type="submit" className="btn">
            Revisar antes de confirmar
          </button>
        ) : (
          <p role="status">
            Rascunho preservado. Atualize o limite sugerido em “Tentar de novo”
            para revisar.
          </p>
        )}
      </div>
    </form>
  );
}

/** Diz que a situação de alguma empresa mudou enquanto a confirmação estava aberta. */
function AvisoDeSaida({ empresas }: { empresas: number }) {
  return (
    <div role="status">
      {empresas > 0 && (
        <p className="pq-aviso">
          {empresas === 1
            ? "A situação de 1 empresa mudou, e ela saiu desta confirmação."
            : `A situação de ${empresas.toLocaleString("pt-BR")} empresas mudou, e elas saíram desta confirmação.`}
        </p>
      )}
    </div>
  );
}
