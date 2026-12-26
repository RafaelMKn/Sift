// As empresas escolhidas de uma prospecção, lidas da prévia: é ela que traz o site sugerido e,
// sempre, a `identidade` que o pedido leva.
import { ErroFonte, type FonteDeProspeccao } from "../fonte";
import { type Candidato, LIMITES } from "../tipos";
import type { ItemDaPrevia, Prospeccao } from "../tiposApi";
import { limparDominio } from "./dominio";
import { ErroDaInvestigacao } from "./erros";

export interface SiteSugerido {
  dominio: string;
  /** A sugestão veio do OpenStreetMap (#354); nas outras fontes a origem não é informada. */
  doOpenStreetMap: boolean;
}

export interface EmpresaEscolhida {
  identidade: string;
  investigation_run_id: string | null;
  nome: string | null;
  municipio: string | null;
  uf: string | null;
  sugestao: SiteSugerido | null;
}

/** Sem a identidade não há como pedir nada; o resto que faltar tem texto próprio na tela. */
function lerEmpresa(item: ItemDaPrevia): EmpresaEscolhida {
  if (typeof item.identidade !== "string" || !item.identidade)
    throw new ErroDaInvestigacao("resposta_inesperada");
  const candidato: Partial<Candidato> = item.candidato ?? {};
  return {
    identidade: item.identidade,
    investigation_run_id: item.investigation_run_id ?? null,
    nome: candidato.nome ?? null,
    municipio: candidato.municipio_nome ?? null,
    uf: candidato.uf ?? null,
    sugestao: candidato.dominio
      ? {
          dominio: limparDominio(candidato.dominio),
          doOpenStreetMap:
            candidato.fonte === "osm" ||
            (candidato.origens ?? []).some((o) => o.fonte === "osm"),
        }
      : null,
  };
}

/**
 * Lê a prévia inteira e fica com as escolhidas. Lista incompleta é erro, não uma lista menor:
 * a confirmação vale para todas as escolhidas.
 */
async function lerEscolhidas(
  fonte: FonteDeProspeccao,
  prospeccao: Prospeccao,
): Promise<EmpresaEscolhida[]> {
  const escolhidas = new Map<string, EmpresaEscolhida>();
  const vistos = new Set<string>();
  let apos: string | null = null;
  do {
    const pagina = await fonte.lerPrevia(prospeccao.prospecting_run_id, {
      tamanho: LIMITES.pagina,
      apos,
    });
    for (const item of pagina.itens)
      if (item.selecionado) escolhidas.set(item.identidade, lerEmpresa(item));
    apos = pagina.proximo;
    if (apos !== null && vistos.has(apos))
      throw new ErroDaInvestigacao("resposta_inesperada");
    if (apos !== null) vistos.add(apos);
  } while (apos !== null);
  if (
    prospeccao.total_selecionados !== null &&
    escolhidas.size !== prospeccao.total_selecionados
  )
    throw new ErroDaInvestigacao("resposta_inesperada");
  return [...escolhidas.values()];
}

export interface BaseDaInvestigacao {
  prospeccao: Prospeccao;
  /** Vazia enquanto a prospecção não tem seleção. */
  empresas: EmpresaEscolhida[];
}

export async function lerBase(
  fonte: FonteDeProspeccao,
  id: string,
): Promise<BaseDaInvestigacao> {
  try {
    const prospeccao = await fonte.ler(id);
    return {
      prospeccao,
      empresas:
        prospeccao.estado === "selecionada"
          ? await lerEscolhidas(fonte, prospeccao)
          : [],
    };
  } catch (e) {
    // Um erro de leitura sem código próprio não mostra o texto do navegador.
    throw e instanceof ErroFonte || e instanceof ErroDaInvestigacao
      ? e
      : new ErroDaInvestigacao("resposta_inesperada");
  }
}
