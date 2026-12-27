import type { ReactNode } from "react";

function Icon({ children }: { children: ReactNode }) {
  return (
    <svg
      className="ds-icon"
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.65"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {children}
    </svg>
  );
}

export function FilaIcon() {
  return (
    <Icon>
      <rect x="3.5" y="4" width="17" height="16" rx="2" />
      <path d="M4 9h16M9 9v11" />
    </Icon>
  );
}

export function EmpresasIcon() {
  return (
    <Icon>
      <path d="M4 20V5a1 1 0 0 1 1-1h8a1 1 0 0 1 1 1v15M14 9h5a1 1 0 0 1 1 1v10M2.5 20h19M8 8h2m-2 4h2m-2 4h2m7-3v.01M17 16v.01" />
    </Icon>
  );
}

export function ListasIcon() {
  return (
    <Icon>
      <path d="M9 6h11M9 12h11M9 18h11M4 6h.01M4 12h.01M4 18h.01" />
    </Icon>
  );
}

export function EstrategiaIcon() {
  return (
    <Icon>
      <circle cx="12" cy="12" r="8.5" />
      <circle cx="12" cy="12" r="4" />
      <path d="M12 3.5v3M12 17.5v3M3.5 12h3M17.5 12h3" />
    </Icon>
  );
}

export function FitIcon() {
  return (
    <Icon>
      <rect x="3" y="7" width="18" height="13" rx="2" />
      <path d="M8 7V5a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2M3 12a21 21 0 0 0 18 0m-9 1v2" />
    </Icon>
  );
}

export function ProspectarIcon() {
  return (
    <Icon>
      <circle cx="12" cy="12" r="8" />
      <circle cx="12" cy="12" r="3.5" />
      <path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3" />
    </Icon>
  );
}

export function ProvedorIcon() {
  return (
    <Icon>
      <circle cx="12" cy="12" r="3" />
      <path d="m10 3-.6 2.3-1.8 1-2.3-.7-2 3.5L5 10.8v2.4l-1.7 1.7 2 3.5 2.3-.7 1.8 1L10 21h4l.6-2.3 1.8-1 2.3.7 2-3.5-1.7-1.7v-2.4l1.7-1.7-2-3.5-2.3.7-1.8-1L14 3z" />
    </Icon>
  );
}

export function MoonIcon() {
  return (
    <Icon>
      <path d="M20.9 13.1A9 9 0 0 1 10.9 3.1a9 9 0 1 0 10 10Z" />
    </Icon>
  );
}

export function SunIcon() {
  return (
    <Icon>
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2m0 16v2M2 12h2m16 0h2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4m0-14.2-1.4 1.4M6.3 17.7l-1.4 1.4" />
    </Icon>
  );
}

export function BuscaIcon() {
  return (
    <Icon>
      <circle cx="11" cy="11" r="6.5" />
      <path d="m16 16 4 4" />
    </Icon>
  );
}

export function ConsultaIcon() {
  return (
    <Icon>
      <path d="M7 3h7l4 4v14H6V3zM14 3v5h4M9 12h6m-6 4h6" />
    </Icon>
  );
}

export function MenuIcon() {
  return (
    <Icon>
      <path d="M4 6h16M4 12h16M4 18h16" />
    </Icon>
  );
}

export function CloseIcon() {
  return (
    <Icon>
      <path d="M6 6l12 12M18 6L6 18" />
    </Icon>
  );
}
