/** Ícones da Fila (traçados da variante A). Decorativos: sempre aria-hidden. */
const TRACADOS = {
  file: "M7 3h7l4 4v14H6V3zM14 3v5h4M9 12h6m-6 4h6",
  check:
    "M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17zm-3.5 8.5 2.4 2.4 4.6-5",
  error: "M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17zM9 9l6 6m0-6-6 6",
  person:
    "M12 4.8a3.2 3.2 0 1 0 0 6.4 3.2 3.2 0 0 0 0-6.4zM5 20v-2a5 5 0 0 1 5-5h4a5 5 0 0 1 5 5v2",
  alert:
    "M10.5 4.5a1.7 1.7 0 0 1 3 0l7 13a1.7 1.7 0 0 1-1.5 2.5H5a1.7 1.7 0 0 1-1.5-2.5zM12 9v4m0 3h.01",
  search: "M11 4.5a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13zm5 11.5 4 4",
  download: "M12 4v11m-4-4 4 4 4-4M5 16v3a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-3",
  panel:
    "M5.5 4h13a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zM14 4v16M7 9h4m-4 4h4",
  arrow: "M4 12h15m-6-6 6 6-6 6",
  refresh: "M20 7v4h-4m4 0a8 8 0 1 0-1.5 6",
} as const;

export function Ico({
  nome,
  className = "fila-ico",
}: {
  nome: keyof typeof TRACADOS;
  className?: string;
}) {
  return (
    <svg
      className={className}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.65"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d={TRACADOS[nome]} />
    </svg>
  );
}
