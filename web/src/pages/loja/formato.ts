// Formatação compartilhada pelas telas de consulta e raio-x da loja.

export function dataHora(iso: string | null | undefined): string {
  if (!iso) return "data desconhecida";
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

export function hora(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? iso
    : d.toLocaleTimeString("pt-BR", {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      });
}

export function duracao(seg: number): string {
  const s = Math.max(0, Math.round(seg));
  if (s < 60) return `${s} s`;
  return `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s`;
}

/** Remove esquema e barra final para mostrar URLs de forma compacta. */
export function urlCurta(url: string): string {
  return url.replace(/^https?:\/\//, "").replace(/\/$/, "");
}
