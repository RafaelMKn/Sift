// A fonte da investigação sobre as rotas do contrato da #325. Elas ainda não existem no
// servidor (parte B): até lá, só os testes exercitam este arquivo, com respostas sintéticas.
import { lerEstado } from "../../execucoes/fonteHttp";
import { lerInvestigacao } from "../../execucoes/investigacao";
import { contagem, textoLimpo } from "../../execucoes/resposta";
import { type Buscar, criarPedir, type ErrosDoPedido, objeto } from "../pedir";
import { ErroDaInvestigacao, ehCodigoDaInvestigacao } from "./erros";
import { EMPRESAS_POR_PAGINA, type FonteDaInvestigacao } from "./fonte";
import type {
  InvestigacaoListada,
  LimitesDaInvestigacao,
  OrcamentoDaProspeccao,
  PaginaDeInvestigacoes,
} from "./tipos";

const ERROS: ErrosDoPedido = {
  doServidor: (codigo) =>
    new ErroDaInvestigacao(
      ehCodigoDaInvestigacao(codigo) ? codigo : "resposta_inesperada",
    ),
  doCliente: (codigo) => new ErroDaInvestigacao(codigo),
};

/** Um item da lista tem os nomes de `GET /api/tarefas/{id}`; sem id não há como mostrá-lo. */
function lerItem(bruto: unknown): InvestigacaoListada | null {
  if (!objeto(bruto)) return null;
  const { id } = bruto;
  if (typeof id !== "string" || !id) return null;
  return {
    investigation_run_id: id,
    estado: lerEstado(bruto).estado,
    terminada_em: textoLimpo(bruto.terminada_em),
    investigacao: lerInvestigacao(bruto.investigacao),
  };
}

function lerPagina(
  corpo: unknown,
  depois: string | null,
): PaginaDeInvestigacoes {
  if (!objeto(corpo) || !Array.isArray(corpo.itens))
    throw new ErroDaInvestigacao("resposta_inesperada");
  const proximo = corpo.proximo ?? null;
  // Um cursor que não anda repetiria a mesma página sem fim.
  if (proximo !== null && (typeof proximo !== "string" || proximo === depois))
    throw new ErroDaInvestigacao("resposta_inesperada");
  const lidos = corpo.itens.map(lerItem);
  const itens = lidos.filter((i) => i !== null);
  return {
    itens,
    proximo,
    total: contagem(corpo.total),
    ilegiveis: lidos.length - itens.length,
  };
}

/** Os três limites, ou nulo se falta algum: a tela não completa número. */
function lerLimites(valor: unknown): LimitesDaInvestigacao | null {
  if (!objeto(valor)) return null;
  const acoes = contagem(valor.acoes);
  const bytes = contagem(valor.bytes);
  const tokens = contagem(valor.tokens);
  return acoes === null || bytes === null || tokens === null
    ? null
    : { acoes, bytes, tokens };
}

function lerOrcamento(corpo: unknown): OrcamentoDaProspeccao {
  if (!objeto(corpo)) throw new ErroDaInvestigacao("resposta_inesperada");
  const sugestao = lerLimites(corpo.sugestao);
  const confirmado = corpo.confirmado ?? null;
  return {
    candidatos: contagem(corpo.candidatos),
    // Sem ações ou sem dados não há o que confirmar.
    sugestao: sugestao?.acoes && sugestao.bytes ? sugestao : null,
    ia_com_limite:
      typeof corpo.ia_com_limite === "boolean" ? corpo.ia_com_limite : null,
    confirmado:
      confirmado === null ? null : (lerLimites(confirmado) ?? "incompleto"),
    leitura_ativa: corpo.leitura_ativa === true,
  };
}

export function criarFonteDaInvestigacao(buscar?: Buscar): FonteDaInvestigacao {
  const pedir = criarPedir("/api/prospeccoes", ERROS, buscar);
  const rota = (id: string) => `/${encodeURIComponent(id)}`;
  return {
    async lerOrcamento(id) {
      return lerOrcamento(
        await pedir("GET", `${rota(id)}/investigacao`, [200]),
      );
    },
    async listar(id, depois) {
      const consulta = new URLSearchParams({
        limite: String(EMPRESAS_POR_PAGINA),
      });
      if (depois !== null) consulta.set("depois", depois);
      return lerPagina(
        await pedir("GET", `${rota(id)}/investigacoes?${consulta}`, [200]),
        depois,
      );
    },
    async iniciar(id, pedido) {
      const corpo = await pedir(
        "POST",
        `${rota(id)}/investigacao`,
        [200, 201],
        pedido,
      );
      // O status já diz que o pedido foi aceito; só um `false` diz que nada novo foi criado.
      return {
        criada: !objeto(corpo) || corpo.criada !== false,
        sites_gravados: objeto(corpo) ? contagem(corpo.sites_gravados) : null,
      };
    },
  };
}
