// Respostas sintéticas de `/api/empresas`: nenhum dado real, domínios reservados.
import { vi } from "vitest";
import type { Dossie } from "../empresas/dossie";
import type {
  Campo,
  DetalheDaEmpresa,
  Leitura,
  PaginaDeEmpresas,
  ResumoDaEmpresa,
  Unidade,
} from "../empresas/tipos";

export const GRAVADO_EM = "2026-12-19T12:00:00+00:00";
export const LIDO_EM = "2026-12-18T09:30:00+00:00";

export const leitura = (
  valor: string,
  mudancas: Partial<Leitura> = {},
): Leitura & { valor: string } => ({
  fonte: "rfb",
  lido_em: LIDO_EM,
  gravado_em: GRAVADO_EM,
  desatualizada: false,
  ...mudancas,
  valor,
});

export const presente = (
  valor: string,
  mudancas: Partial<Leitura> = {},
): Campo => ({ estado: "presente", leituras: [leitura(valor, mudancas)] });

export const AUSENTE: Campo = { estado: "ausente", leituras: [] };

export const RESTRITO: Campo = {
  estado: "restrito",
  leituras: [{ ...leitura(""), valor: null, fonte: "osm" }],
};

export const DESATUALIZADO: Campo = {
  estado: "desatualizado",
  leituras: [
    leitura("ativa", {
      lido_em: "2026-10-01T00:00:00+00:00",
      desatualizada: true,
    }),
  ],
};

export const conflito = (...valores: [string, string][]): Campo => ({
  estado: "conflitante",
  leituras: valores.map(([valor, fonte]) => leitura(valor, { fonte })),
});

export const resumo = (
  id: string,
  nome: string,
  mudancas: Partial<ResumoDaEmpresa> = {},
): ResumoDaEmpresa => ({
  company_id: id,
  nome: leitura(nome),
  cnpj_raiz: AUSENTE,
  uf: AUSENTE,
  municipio: AUSENTE,
  situacao: AUSENTE,
  origens: ["rfb"],
  total_de_unidades: 0,
  ...mudancas,
});

export const pagina = (
  itens: ResumoDaEmpresa[],
  mudancas: Partial<PaginaDeEmpresas> = {},
): PaginaDeEmpresas => ({
  itens,
  proximo: null,
  total: itens.length,
  total_na_base: itens.length,
  opcoes: {
    ufs: ["RJ", "SP"],
    municipios: ["Campinas", "Niterói"],
    situacoes: ["ativa", "baixada"],
    origens: ["osm", "rfb"],
  },
  ...mudancas,
});

export const unidade = (
  id: string,
  mudancas: Partial<Unidade> = {},
): Unidade => ({
  establishment_id: id,
  cnpj: AUSENTE,
  endereco: AUSENTE,
  uf: AUSENTE,
  municipio: AUSENTE,
  situacao: AUSENTE,
  ...mudancas,
});

export const detalhe = (
  id: string,
  nome: string,
  mudancas: Partial<DetalheDaEmpresa> = {},
): DetalheDaEmpresa => ({
  ...resumo(id, nome),
  razao_social: AUSENTE,
  nome_fantasia: AUSENTE,
  cnae_principal: AUSENTE,
  unidades: [],
  apelidos: [],
  recursos: [],
  contatos: [],
  ...mudancas,
});

export const json = (corpo: unknown, status = 200) =>
  new Response(JSON.stringify(corpo), {
    status,
    headers: { "content-type": "application/json" },
  });

export const recusa = (status: number, codigo: string, mensagem: string) =>
  json({ detail: { codigo, mensagem } }, status);

export const DOSSIE_VAZIO: Dossie = {
  edicao_habilitada: false,
  afirmacoes: [],
  ofertas: [],
  linha_do_tempo: [],
  investigacoes: [],
  investigacoes_total: 0,
  gates: [],
  cobertura: [],
};

/**
 * Troca o `fetch`: cada pedido chega como URL, e as URLs pedidas ficam na lista
 * devolvida. O dossiê tem resposta própria (vazio) e não entra na lista nem na conta.
 */
export function servir(
  responder: (url: URL, vez: number) => Response | Promise<Response>,
  dossie: (pedido: RequestInit) => Response | Promise<Response> = () =>
    json(DOSSIE_VAZIO),
): URL[] {
  const pedidas: URL[] = [];
  vi.stubGlobal("fetch", async (caminho: string, pedido: RequestInit) => {
    const url = new URL(caminho, "http://sift.example");
    if (/\/(dossie|briefing)$/.test(url.pathname)) return dossie(pedido);
    pedidas.push(url);
    return responder(url, pedidas.length);
  });
  return pedidas;
}
