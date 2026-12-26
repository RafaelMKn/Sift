import sufixos from "./sufixos.txt?raw";

// Mesma lista pública do servidor, com nomes em ASCII, curingas e exceções.
// A validação definitiva (inclusive de finais desconhecidos) continua no servidor.
const regras = new Set(sufixos.split(/\r?\n/));

function somenteSufixo(host: string): boolean {
  if (regras.has(`!${host}`)) return false;
  return (
    regras.has(host) ||
    regras.has(`*.${host}`) ||
    regras.has(`*${host.slice(host.indexOf("."))}`)
  );
}

export type DominioConferido =
  | { ok: true; dominio: string }
  | { ok: false; erro: string };

export const FRASES_DO_SITE = {
  espaco: "Escreva um site só, sem espaços.",
  email: "Isto parece um e-mail. Escreva só o endereço do site.",
  endereco:
    "Escreva só o endereço do site, sem https:// e sem nada depois da barra.",
  ip: "Um número de IP não serve. Escreva o nome do site.",
  sufixo: "Falta o nome do site antes do final do endereço.",
  final: "Falta o final do endereço, como .com ou .com.br.",
  invalido:
    "Este endereço não é válido. Confira se não falta nem sobra nenhum caractere.",
} as const;

const CARACTERES = /^[\p{L}\p{M}\p{N}.-]+$/u;
const ROTULO = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/;
const IPV4 = /^\d+(?:\.\d+){3}$/;

const recusa = (motivo: keyof typeof FRASES_DO_SITE): DominioConferido => ({
  ok: false,
  erro: FRASES_DO_SITE[motivo],
});

/** O host em ASCII, como o navegador o leria, ou nada se ele não é um host. */
function hostAscii(texto: string): string | null {
  try {
    return new URL(`http://${texto}/`).hostname;
  } catch {
    return null;
  }
}

/** O valor sem espaços nas pontas, em minúsculas e sem ponto no fim, como o servidor o lê. */
export const limparDominio = (valor: string): string =>
  valor.trim().toLowerCase().replace(/\.+$/, "");

export function conferirDominio(valor: string): DominioConferido {
  const texto = limparDominio(valor);
  if (/\s/.test(texto)) return recusa("espaco");
  if (/[/\\?#:]/.test(texto)) return recusa("endereco");
  if (texto.includes("@")) return recusa("email");
  if (!CARACTERES.test(texto)) return recusa("invalido");
  const host = hostAscii(texto);
  if (host !== null && IPV4.test(host)) return recusa("ip");
  if (!texto.includes(".")) return recusa("final");
  if (host === null || host.length > 253) return recusa("invalido");
  if (somenteSufixo(host)) return recusa("sufixo");
  return host.split(".").every((r) => ROTULO.test(r))
    ? { ok: true, dominio: host }
    : recusa("invalido");
}
