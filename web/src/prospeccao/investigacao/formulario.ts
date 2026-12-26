// As contas do formulário de confirmação, sem React: o que a pessoa digitou vira o pedido do
// contrato, ou uma frase por campo.
import { conferirDominio, limparDominio } from "./dominio";
import type { EmpresaEscolhida } from "./empresas";
import type { LimitesDaInvestigacao, SiteInformado } from "./tipos";

/** 1 MB nesta tela: 1.048.576 bytes, para o limite do servidor virar um número redondo. */
export const BYTES_POR_MB = 1024 * 1024;

/** O que está nos campos de site de cada empresa, pela `identidade`. */
export type SitesDigitados = ReadonlyMap<string, readonly string[]>;

/** Um campo por empresa, com a sugestão quando ela existe. */
export function sitesIniciais(
  empresas: readonly EmpresaEscolhida[],
): SitesDigitados {
  return new Map(
    empresas.map((e) => [e.identidade, [e.sugestao?.dominio ?? ""]]),
  );
}

/** A sugestão continua num dos campos, sem mudança. */
export const usaSugestao = (
  { sugestao }: EmpresaEscolhida,
  valores: readonly string[],
): boolean =>
  sugestao !== null &&
  valores.some((v) => limparDominio(v) === sugestao.dominio);

export interface SiteConferido {
  /** Uma frase por campo; nulo no campo certo ou vazio. */
  erros: (string | null)[];
  /** Os domínios certos, sem repetir. */
  dominios: string[];
}

/** Confere os campos de uma empresa. Campo vazio não é erro: ela fica aguardando o site. */
export function conferirSites(valores: readonly string[]): SiteConferido {
  const lidos = valores.map((v) => (v.trim() ? conferirDominio(v) : null));
  return {
    erros: lidos.map((l) => (l && !l.ok ? l.erro : null)),
    dominios: [...new Set(lidos.flatMap((l) => (l?.ok ? [l.dominio] : [])))],
  };
}

export interface SitesConferidos {
  /** Só as empresas com erro, na ordem da lista. */
  erros: ReadonlyMap<string, (string | null)[]>;
  /** Só as empresas com site. */
  sites: SiteInformado[];
  /** Quantas ficam aguardando o site. */
  semSite: number;
  /** Quantas mantêm um site sugerido. */
  sugeridos: number;
}

export function conferirTodosOsSites(
  empresas: readonly EmpresaEscolhida[],
  digitados: SitesDigitados,
): SitesConferidos {
  const erros = new Map<string, (string | null)[]>();
  const sites: SiteInformado[] = [];
  let sugeridos = 0;
  for (const empresa of empresas) {
    const valores = digitados.get(empresa.identidade) ?? [];
    const conferido = conferirSites(valores);
    if (conferido.erros.some((e) => e !== null))
      erros.set(empresa.identidade, conferido.erros);
    if (conferido.dominios.length > 0)
      sites.push({
        identidade: empresa.identidade,
        dominios: conferido.dominios,
      });
    if (usaSugestao(empresa, valores)) sugeridos += 1;
  }
  return { erros, sites, semSite: empresas.length - sites.length, sugeridos };
}

/** Os campos de limite, como a pessoa os vê: dados em MB. */
export const CAMPOS_DE_LIMITE = ["acoes", "dados", "tokens"] as const;
export type CampoDeLimite = (typeof CAMPOS_DE_LIMITE)[number];
export type LimitesDigitados = Record<CampoDeLimite, string>;

export const megas = (bytes: number): number =>
  Math.max(1, Math.floor(bytes / BYTES_POR_MB));

export const limitesIniciais = (
  sugestao: LimitesDaInvestigacao,
): LimitesDigitados => ({
  acoes: String(sugestao.acoes),
  dados: String(megas(sugestao.bytes)),
  tokens: String(sugestao.tokens),
});

/** A sugestão que a pessoa confirma ou reduz, com as empresas que ela conta. */
export interface PropostaDeLimite {
  candidatos: number;
  sugestao: LimitesDaInvestigacao;
  ia_com_limite: boolean | null;
}

export type LimitesConferidos =
  | { ok: true; limites: LimitesDaInvestigacao }
  | { ok: false; erros: Partial<Record<CampoDeLimite, string>> };

const inteiro = (n: number) => n.toLocaleString("pt-BR");
/** Só dígitos, ou dígitos com ponto de milhar no lugar certo. */
const NUMERO = /^(?:[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+)$/;

function conferirNumero(
  valor: string,
  minimo: number,
  maximo: number,
): { numero: number } | { erro: string } {
  const texto = valor.trim();
  const numero = NUMERO.test(texto)
    ? Number(texto.replaceAll(".", ""))
    : Number.NaN;
  if (numero > maximo)
    return {
      erro: `O máximo é ${inteiro(maximo)}. Você pode reduzir, não aumentar.`,
    };
  return numero >= minimo
    ? { numero }
    : {
        erro: `Escreva um número inteiro de ${inteiro(minimo)} a ${inteiro(maximo)}.`,
      };
}

/** Confere os limites contra a sugestão, que é o máximo: a pessoa confirma ou reduz. */
export function conferirLimites(
  digitados: LimitesDigitados,
  sugestao: LimitesDaInvestigacao,
): LimitesConferidos {
  const maximoDeDados = megas(sugestao.bytes);
  const lidos = {
    acoes: conferirNumero(digitados.acoes, 1, sugestao.acoes),
    dados: conferirNumero(digitados.dados, 1, maximoDeDados),
    tokens: conferirNumero(digitados.tokens, 0, sugestao.tokens),
  };
  const { acoes, dados, tokens } = lidos;
  if ("numero" in acoes && "numero" in dados && "numero" in tokens)
    return {
      ok: true,
      limites: {
        acoes: acoes.numero,
        // O máximo mostrado em MB vale a sugestão exata, sem perder os bytes do arredondamento.
        bytes:
          dados.numero === maximoDeDados
            ? sugestao.bytes
            : dados.numero * BYTES_POR_MB,
        tokens: tokens.numero,
      },
    };
  return {
    ok: false,
    erros: Object.fromEntries(
      CAMPOS_DE_LIMITE.flatMap((c) => {
        const lido = lidos[c];
        return "erro" in lido ? [[c, lido.erro]] : [];
      }),
    ),
  };
}
