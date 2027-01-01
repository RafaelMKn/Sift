// Regras de exibição e ordenação do fit (spec: .scratch/fit-por-produto/spec.md).
import type { CSSProperties } from "react";
import {
  type FitProduto,
  type LinhaFit,
  type Porte,
  type Produto,
  ROTULO_PORTE,
  ROTULO_TIPO_NEGOCIO,
} from "../../api";
import { contaDoRegistro } from "./conta";

export type PorteFiltro = Porte | "pendente";
export const PORTES: PorteFiltro[] = [
  "micro",
  "pequeno",
  "medio",
  "grande",
  "pendente",
];
export const ROTULO_PORTE_FILTRO: Record<PorteFiltro, string> = {
  ...ROTULO_PORTE,
  pendente: "Porte pendente",
};

export const porteDe = (l: LinhaFit): PorteFiltro => l.porte ?? "pendente";

export function resumoPerfil(l: LinhaFit): string {
  const partes: string[] = [];
  if (l.tipo_negocio) partes.push(ROTULO_TIPO_NEGOCIO[l.tipo_negocio]);
  if (l.segmento) partes.push(l.segmento);
  partes.push(ROTULO_PORTE_FILTRO[porteDe(l)]);
  return partes.join(" · ");
}

export const ROTULO_ESTADO: Record<
  FitProduto["estado"],
  { texto: string; classe: string }
> = {
  pontuado: { texto: "Pontuado", classe: "ok" },
  proibido: { texto: "Proibido", classe: "err" },
  revisao: { texto: "Revisão humana", classe: "warn" },
  sem_dados: { texto: "Sem dados", classe: "neutral" },
};

/** Nomes curtos para o cabeçalho da matriz; o nome completo vai no title. */
const CURTO: Record<string, string> = {
  "Automação de processos (n8n)": "Automação n8n",
  "Agentes de IA sob medida": "Agentes IA",
  "Integrações CRM/ERP": "Integrações",
  "Produção de vídeo em motion": "Vídeo Motion",
};
export const nomeCurto = (nome: string) => CURTO[nome] ?? nome;

/** Célula com nota válida no ranking: pontuada e com nota. Proibido (0) vai para bloqueios. */
export const pontuada = (
  c: FitProduto | null,
): c is FitProduto & { nota: number } =>
  !!c && c.estado === "pontuado" && c.nota !== null;

export const CORES_FIT = {
  "9–10": {
    backgroundColor:
      "color-mix(in oklab, var(--ds-success) 16%, var(--ds-bg-surface))",
    color: "var(--ds-success)",
    borderColor: "var(--ds-success-border)",
  },
  "6–8": {
    backgroundColor: "var(--ds-success-bg)",
    color: "var(--ds-success)",
    borderColor: "var(--ds-success-border)",
  },
  "3–5": {
    backgroundColor: "var(--ds-info-bg)",
    color: "var(--ds-info)",
    borderColor: "var(--ds-info-border)",
  },
  "0–2": {
    backgroundColor: "var(--ds-warning-bg)",
    color: "var(--ds-warning)",
    borderColor: "var(--ds-warning-border)",
  },
  proib: {
    backgroundColor: "var(--ds-danger-bg)",
    color: "var(--ds-danger)",
    borderColor: "var(--ds-danger-border)",
  },
  rev: {
    backgroundColor: "var(--ds-warning-bg)",
    color: "var(--ds-warning)",
    borderColor: "var(--ds-warning)",
    borderStyle: "dashed",
  },
  "—": {
    backgroundColor: "var(--ds-bg-canvas)",
    color: "var(--ds-text-muted)",
    borderColor: "var(--ds-line-subtle)",
  },
} satisfies Record<string, CSSProperties>;

function faixa(nota: number) {
  if (nota >= 9) return "9–10";
  if (nota >= 6) return "6–8";
  return nota >= 3 ? "3–5" : "0–2";
}

/** Proibido e sem nota saem do estado: nota 0 sozinha não quer dizer proibido. */
export function estiloCelula(c: FitProduto | null): CSSProperties {
  if (!c || c.estado === "sem_dados") return CORES_FIT["—"];
  if (c.estado === "proibido") return CORES_FIT.proib;
  if (c.estado === "revisao") return CORES_FIT.rev;
  return c.nota === null ? CORES_FIT["—"] : CORES_FIT[faixa(c.nota)];
}

export function textoCelula(c: FitProduto | null): string {
  if (!c || c.estado === "sem_dados") return "—";
  if (c.estado === "revisao") return "rev";
  if (c.estado === "proibido") return "proib";
  return c.nota === null ? "—" : String(c.nota);
}

export function descreverCelula(c: FitProduto | null): string {
  if (!c) return "sem dados";
  const conta = contaDoRegistro(c);
  if (conta) return conta;
  if (c.estado === "pontuado" && c.nota !== null) return `nota ${c.nota}`;
  return ROTULO_ESTADO[c.estado].texto.toLowerCase();
}

/** A lista da oferta; resposta sem ela traz os dois primeiros nos campos antigos. */
export const criteriosDaOferta = (p: Produto): string[] =>
  p.criterios ?? [p.criterio_3, p.criterio_7].filter(Boolean);

const cmpId = (a: string, b: string) =>
  a.localeCompare(b, "pt-BR", { numeric: true });

/** Leads por produto: pontuados por nota desc, empate por id asc; o resto vai à parte. */
export function leadsDoProduto(linhas: LinhaFit[], produto: string) {
  const ranking: { linha: LinhaFit; celula: FitProduto & { nota: number } }[] =
    [];
  const aParte: { linha: LinhaFit; celula: FitProduto | null }[] = [];
  for (const linha of linhas) {
    const celula = linha.celulas[produto] ?? null;
    if (pontuada(celula)) ranking.push({ linha, celula });
    else aParte.push({ linha, celula });
  }
  ranking.sort(
    (a, b) => b.celula.nota - a.celula.nota || cmpId(a.linha.id, b.linha.id),
  );
  aParte.sort(
    (a, b) =>
      ordemEstado(a.celula) - ordemEstado(b.celula) ||
      cmpId(a.linha.id, b.linha.id),
  );
  return { ranking, aParte };
}

/** Produtos por lead: nota desc, empate pelo nome do produto; bloqueios e pendências à parte. */
export function produtosDoLead(linha: LinhaFit, produtos: string[]) {
  const ranking: { produto: string; celula: FitProduto & { nota: number } }[] =
    [];
  const aParte: { produto: string; celula: FitProduto | null }[] = [];
  for (const produto of produtos) {
    const celula = linha.celulas[produto] ?? null;
    if (pontuada(celula)) ranking.push({ produto, celula });
    else aParte.push({ produto, celula });
  }
  ranking.sort(
    (a, b) =>
      b.celula.nota - a.celula.nota ||
      a.produto.localeCompare(b.produto, "pt-BR"),
  );
  aParte.sort(
    (a, b) =>
      ordemEstado(a.celula) - ordemEstado(b.celula) ||
      a.produto.localeCompare(b.produto, "pt-BR"),
  );
  return { ranking, aParte };
}

function ordemEstado(c: FitProduto | null): number {
  if (!c) return 3;
  return { proibido: 0, revisao: 1, sem_dados: 2, pontuado: 3 }[c.estado];
}

export const nomeLoja = (l: LinhaFit) => l.dominio || l.url_bruta;

export function hostDe(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}
export const ehLink = (s: string) => /^https?:\/\//i.test(s);
