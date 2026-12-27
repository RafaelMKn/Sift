// Servidor sintético das listas: nenhum dado real, domínios reservados.
import { vi } from "vitest";
import { json, leitura, presente } from "./empresas";

export const EM = "2026-12-19T12:00:00+00:00";

export const lista = (id: string, nome: string) => ({
  list_id: id,
  oferta_id: "oferta-1",
  nome,
  criada_em: EM,
});

export const empresaDoLead = (id: string, nome: string) => ({
  company_id: id,
  nome: leitura(nome),
  municipio: presente("Campinas"),
  uf: presente("SP"),
});

export const lead = (id: string, nome: string | null, mudancas = {}) => ({
  membership_id: `m-${id}`,
  alvo_tipo: "company",
  alvo_id: id,
  escopo: "padrao",
  ...(nome === null ? {} : { empresa: empresaDoLead(id, nome) }),
  ja_entregue: false,
  bloqueado: false,
  motivo_do_bloqueio: null,
  ...mudancas,
});

export const bloqueio = (mudancas = {}) => ({
  bloqueio_id: "b-1",
  tipo: "telefone",
  valor: "***67",
  motivo: "reclamacao",
  criado_em: EM,
  criado_por: "sift-web",
  desfeito_em: null,
  desfeito_por: null,
  ativo: true,
  ...mudancas,
});

export const paginaDe = (itens: unknown[], proxima: string | null = null) => ({
  itens,
  proxima,
});

export const acionaveis = (
  itens: unknown[] = [],
  nao_conferidos: unknown[] = [],
  proxima: string | null = null,
) => ({ acionaveis: itens, nao_conferidos, proxima });

export interface Pedido {
  metodo: string;
  url: URL;
  corpo: unknown;
}

type Resposta = () => Response | Promise<Response>;

/**
 * Troca o `fetch` por rotas `"MÉTODO /caminho"`. As respostas padrão são leituras
 * vazias; devolve os pedidos feitos, para conferir corpo e contagem.
 */
export function servirListas(iniciais: Record<string, Resposta> = {}) {
  const rotas = { ...iniciais };
  const padrao: Record<string, Resposta> = {
    "GET /api/portfolio": () =>
      json([{ id: "oferta-1", nome: "Oferta Sintética", ativo: true }]),
    "GET /api/listas": () => json(paginaDe([lista("l1", "Lista Alfa")])),
    "GET /api/bloqueios": () => json(paginaDe([])),
    "GET /api/listas/l1": () => json(lista("l1", "Lista Alfa")),
    "GET /api/listas/l1/pesquisa": () => json(paginaDe([])),
    "GET /api/listas/l1/acionaveis": () => json(acionaveis()),
    "GET /api/listas/l1/historico": () => json(paginaDe([])),
  };
  const pedidos: Pedido[] = [];
  vi.stubGlobal("fetch", async (caminho: string, opcoes?: RequestInit) => {
    const url = new URL(caminho, "http://sift.example");
    const metodo = opcoes?.method ?? "GET";
    const corpo = opcoes?.body ? JSON.parse(String(opcoes.body)) : undefined;
    pedidos.push({ metodo, url, corpo });
    const chave = `${metodo} ${url.pathname}`;
    const responder = rotas[chave] ?? padrao[chave];
    if (!responder) throw new Error(`Rota não prevista: ${chave}`);
    return responder();
  });
  /** Acrescenta uma rota depois, para um id que só o pedido revela. */
  return Object.assign(pedidos, {
    rota: (chave: string, responder: Resposta) => {
      rotas[chave] = responder;
    },
  });
}

export const envios = (pedidos: Pedido[], caminho: string) =>
  pedidos.filter((p) => p.metodo === "POST" && p.url.pathname === caminho);
