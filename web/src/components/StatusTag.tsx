import { ROTULO_STATUS, type StatusLoja } from "../api";

export function StatusTag({ status }: { status: StatusLoja }) {
  const r = ROTULO_STATUS[status];
  return <span className={`tag dot ${r.classe}`}>{r.texto}</span>;
}
