import type { Alerta, Dimensao, Loja, StatusLoja } from "../../api";

export const DIMENSOES: Dimensao[] = ["comercial", "cs", "suporte", "risco"];
export const SIGLA_DIMENSAO: Record<Dimensao, string> = {
  comercial: "C",
  cs: "CS",
  suporte: "S",
  risco: "R",
};
export const ROTULO_ESTADO_DIM = {
  liberada: "liberada",
  pendente: "pendente",
  nao_avaliada: "não avaliada",
} as const;
export const ROTULO_GRAVIDADE: Record<Alerta["gravidade"], string> = {
  info: "Informativo",
  atencao: "Atenção",
  bloqueio: "Bloqueio",
};

export type Filtro =
  | "todas"
  | "liberadas"
  | "revisao_humana"
  | "falhou"
  | "aguardando_verificacao"
  | "duplicada"
  | "com_alerta";

export const FILTROS: { id: Filtro; texto: string; status?: StatusLoja[] }[] = [
  { id: "todas", texto: "Todos" },
  { id: "liberadas", texto: "Liberadas", status: ["liberada", "parcial"] },
  {
    id: "aguardando_verificacao",
    texto: "Aguardando verificação",
    status: ["aguardando_verificacao"],
  },
  { id: "revisao_humana", texto: "Revisão humana", status: ["revisao_humana"] },
  { id: "falhou", texto: "Falharam", status: ["falhou"] },
  { id: "duplicada", texto: "Duplicadas", status: ["duplicada"] },
  { id: "com_alerta", texto: "Com alerta" },
];

export function passaFiltro(l: Loja, f: Filtro): boolean {
  if (f === "todas") return true;
  if (f === "com_alerta") return l.alertas.length > 0;
  return FILTROS.find((x) => x.id === f)?.status?.includes(l.status) ?? true;
}

export function passaBusca(l: Loja, q: string): boolean {
  const t = q.trim().toLowerCase();
  if (!t) return true;
  return [l.id, l.dominio, l.url_bruta, l.url_final].some(
    (v) => v && String(v).toLowerCase().includes(t),
  );
}

/** Gravidade mais alta entre os alertas, para colorir o contador. */
export function gravidadeMax(alertas: Alerta[]): Alerta["gravidade"] | null {
  if (alertas.some((a) => a.gravidade === "bloqueio")) return "bloqueio";
  if (alertas.some((a) => a.gravidade === "atencao")) return "atencao";
  return alertas.length ? "info" : null;
}

export function formatarData(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("pt-BR", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** O critério vem do back como "provisório: ...". Separa o aviso do texto. */
export function lerCriterio(c: string): { provisorio: boolean; texto: string } {
  const m = c.match(/^\s*provis[oó]rio\s*:\s*/i);
  const texto = m ? c.slice(m[0].length) : c;
  return {
    provisorio: !!m,
    texto: texto.charAt(0).toUpperCase() + texto.slice(1),
  };
}

export function encurtar(s: string, max = 220): string {
  const t = s.replace(/\s+/g, " ").trim();
  return t.length > max ? `${t.slice(0, max - 1)}…` : t;
}
