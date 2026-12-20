// Serialização canônica e hash do plano, iguais a `QueryPlan.canonico()` e
// `QueryPlan.sha256` (src/raio_x/discovery/plano.py): chaves em ordem, sem
// espaços, ASCII, com `versao_plano` 1. O SHA-256 é feito aqui, sem crypto.subtle,
// que só existe em contexto seguro; o teste fixa hashes produzidos pelo Python.

import { CAMPOS_DO_PLANO, type QueryPlan } from "./tipos";

export const VERSAO_PLANO = 1;

/** JSON só com ASCII: o que não é ASCII vira `\uXXXX`, como `ensure_ascii` do Python. */
export function jsonAscii(valor: unknown): string {
  return JSON.stringify(valor).replace(
    /[\u0080-\uffff]/g,
    (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, "0")}`,
  );
}

export function canonico(plano: QueryPlan): string {
  const dados: Record<string, unknown> = { versao_plano: VERSAO_PLANO };
  for (const campo of CAMPOS_DO_PLANO) dados[campo] = plano[campo];
  const ordenado = Object.fromEntries(
    Object.entries(dados).sort(([a], [b]) => (a < b ? -1 : 1)),
  );
  return jsonAscii(ordenado);
}

const K = Uint32Array.from(
  "428a2f98 71374491 b5c0fbcf e9b5dba5 3956c25b 59f111f1 923f82a4 ab1c5ed5 d807aa98 12835b01 243185be 550c7dc3 72be5d74 80deb1fe 9bdc06a7 c19bf174 e49b69c1 efbe4786 0fc19dc6 240ca1cc 2de92c6f 4a7484aa 5cb0a9dc 76f988da 983e5152 a831c66d b00327c8 bf597fc7 c6e00bf3 d5a79147 06ca6351 14292967 27b70a85 2e1b2138 4d2c6dfc 53380d13 650a7354 766a0abb 81c2c92e 92722c85 a2bfe8a1 a81a664b c24b8b70 c76c51a3 d192e819 d6990624 f40e3585 106aa070 19a4c116 1e376c08 2748774c 34b0bcb5 391c0cb3 4ed8aa4a 5b9cca4f 682e6ff3 748f82ee 78a5636f 84c87814 8cc70208 90befffa a4506ceb bef9a3f7 c67178f2"
    .split(" ")
    .map((h) => Number.parseInt(h, 16)),
);

const girar = (x: number, n: number) => (x >>> n) | (x << (32 - n));

/** SHA-256 em hexadecimal de um texto ASCII. */
export function sha256Ascii(texto: string): string {
  const bytes = [...texto].map((c) => c.charCodeAt(0));
  if (bytes.some((b) => b > 0x7f)) throw new Error("Só ASCII.");
  const tamanhoBits = bytes.length * 8;
  bytes.push(0x80);
  while (bytes.length % 64 !== 56) bytes.push(0);
  for (let i = 7; i >= 0; i--)
    bytes.push(Math.floor(tamanhoBits / 2 ** (8 * i)) & 0xff);
  const h = Uint32Array.from([
    0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c,
    0x1f83d9ab, 0x5be0cd19,
  ]);
  const w = new Uint32Array(64);
  for (let bloco = 0; bloco < bytes.length; bloco += 64) {
    for (let i = 0; i < 16; i++) {
      const j = bloco + i * 4;
      w[i] =
        (bytes[j] << 24) |
        (bytes[j + 1] << 16) |
        (bytes[j + 2] << 8) |
        bytes[j + 3];
    }
    for (let i = 16; i < 64; i++) {
      const s0 = girar(w[i - 15], 7) ^ girar(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = girar(w[i - 2], 17) ^ girar(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = w[i - 16] + s0 + w[i - 7] + s1;
    }
    let [a, b, c, d, e, f, g, i8] = h;
    for (let i = 0; i < 64; i++) {
      const t1 =
        i8 +
        (girar(e, 6) ^ girar(e, 11) ^ girar(e, 25)) +
        ((e & f) ^ (~e & g)) +
        K[i] +
        w[i];
      const t2 =
        (girar(a, 2) ^ girar(a, 13) ^ girar(a, 22)) +
        ((a & b) ^ (a & c) ^ (b & c));
      i8 = g;
      g = f;
      f = e;
      e = (d + t1) >>> 0;
      d = c;
      c = b;
      b = a;
      a = (t1 + t2) >>> 0;
    }
    h[0] += a;
    h[1] += b;
    h[2] += c;
    h[3] += d;
    h[4] += e;
    h[5] += f;
    h[6] += g;
    h[7] += i8;
  }
  return [...h].map((x) => x.toString(16).padStart(8, "0")).join("");
}

/** O `plano_sha256` do contrato. */
export function sha256DoPlano(plano: QueryPlan): string {
  return sha256Ascii(canonico(plano));
}
