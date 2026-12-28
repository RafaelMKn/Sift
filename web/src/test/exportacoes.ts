// Respostas sintéticas de `/api/exportacoes`, nos modelos de `docs/api/openapi.json`.
import { vi } from "vitest";
import { EM, empresaDoLead } from "./listas";

/** As colunas fixas da versão 2 do arquivo. */
const COLUNAS_DO_ARQUIVO = [
  "alvo_tipo",
  "alvo_id",
  "oferta_id",
  "nome",
  "cnpj",
  "segmento",
  "telefones",
  "emails",
  "fit",
  "posicao",
  "versao_do_ranking",
  "hipotese",
  "pergunta",
  "data",
  "evidencia",
  "fonte",
  "atribuicao",
];

const celulasDe = (preenchidas: Record<string, string>) =>
  Object.fromEntries(
    COLUNAS_DO_ARQUIVO.map((coluna) => [coluna, preenchidas[coluna] ?? ""]),
  );

/** Do tamanho e do alfabeto da assinatura do servidor: 64 hexadecimais. */
export const assinaturaDe = (id: string) =>
  Array.from(id, (c) => c.charCodeAt(0).toString(16))
    .join("")
    .padEnd(64, "0");

export const item = (
  id: string,
  nome: string,
  mudancas: Record<string, unknown> = {},
) => ({
  alvo_tipo: "company",
  alvo_id: id,
  oferta_id: "oferta-1",
  empresa: empresaDoLead(id, nome),
  incluido: true,
  motivo: null,
  campos_omitidos: [],
  celulas: celulasDe({
    alvo_tipo: "company",
    alvo_id: id,
    oferta_id: "oferta-1",
    nome,
  }),
  assinatura: assinaturaDe(id),
  ...mudancas,
});

export const fora = (id: string, nome: string, motivo: string) =>
  item(id, nome, {
    incluido: false,
    motivo,
    celulas: null,
    assinatura: null,
  });

export const previa = (itens: ReturnType<typeof item>[]) => ({
  list_id: "l1",
  colunas: COLUNAS_DO_ARQUIVO,
  incluidos: itens.filter((i) => i.incluido).length,
  excluidos: itens.filter((i) => !i.incluido).length,
  campos_omitidos: itens.reduce((n, i) => n + i.campos_omitidos.length, 0),
  itens,
});

export const resumo = (mudancas: Record<string, unknown> = {}) => ({
  export_id: "x1",
  criado_em: EM,
  criado_por: "sift-web",
  finalidade: "prospeccao_comercial",
  versao_das_colunas: 2,
  incluidos: 1,
  excluidos: 0,
  campos_omitidos: 0,
  ...mudancas,
});

const LINHA_DO_CSV = Object.values(
  celulasDe({
    alvo_tipo: "company",
    alvo_id: "c1",
    oferta_id: "oferta-1",
    nome: "Padaria Sintética",
  }),
);
export const CSV = `\uFEFF${COLUNAS_DO_ARQUIVO.join(";")}\r\n${LINHA_DO_CSV.join(";")}\r\n`;

export const resultado = (mudancas: Record<string, unknown> = {}) => ({
  exportacao: resumo(),
  arquivo: { nome: "exportacao-x1.csv", conteudo: CSV },
  diferenca: { sairam: [], mudaram: [] },
  entrega: { pedida: false, marcados: 0, falha: null },
  ...mudancas,
});

/** Guarda o que o navegador receberia: o nome e os bytes de cada download. */
export function espiarDownloads() {
  const baixados: { nome: string; blob: Blob }[] = [];
  let ultimo = new Blob();
  vi.stubGlobal(
    "URL",
    Object.assign(class extends URL {}, {
      createObjectURL: (blob: Blob) => {
        ultimo = blob;
        return "blob:sintetico";
      },
      revokeObjectURL: () => {},
    }),
  );
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    if (this.download) baixados.push({ nome: this.download, blob: ultimo });
  });
  return baixados;
}

export const bytes = (blob: Blob) =>
  new Promise<number[]>((resolver) => {
    const leitor = new FileReader();
    leitor.onload = () =>
      resolver(Array.from(new Uint8Array(leitor.result as ArrayBuffer)));
    leitor.readAsArrayBuffer(blob);
  });
