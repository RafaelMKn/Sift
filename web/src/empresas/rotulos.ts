// Textos da base de empresas. Código que a tela não conhece aparece como veio.
import type { Estado } from "./tipos";

export const ROTULO_ESTADO: Record<Estado, { texto: string; classe: string }> =
  {
    presente: { texto: "Presente", classe: "ok" },
    ausente: { texto: "Não informado", classe: "neutral" },
    restrito: { texto: "Restrito", classe: "neutral" },
    conflitante: { texto: "Conflitante", classe: "err" },
    desatualizado: { texto: "Desatualizado", classe: "warn" },
  };

export const TEXTO_BLOQUEADO = "Contato bloqueado";

export const TEXTO_RESTRITO = "A fonte não permite mostrar o valor.";
export const FONTE_NAO_REGISTRADA = "Fonte não registrada";

const FONTES = new Map([
  ["rfb", "Receita Federal"],
  ["osm", "OpenStreetMap"],
  ["site", "Site"],
  ["migracao_beta", "Migração do Beta"],
]);

const ORIGENS_DE_APELIDO = new Map([
  ["razao_social", "Razão social"],
  ["nome_fantasia", "Nome fantasia"],
]);

const CONTATOS = new Map([
  ["telefone", "Telefone"],
  ["email", "E-mail"],
  ["perfil_social", "Perfil social"],
  ["canal_de_atendimento", "Canal de atendimento"],
]);

const RECURSOS = new Map([
  ["dominio", "Domínio"],
  ["url_canonica", "Página"],
  ["perfil_plataforma", "Perfil em plataforma"],
]);

export const rotuloDoContato = (campo: string) => CONTATOS.get(campo) ?? campo;
export const rotuloDoRecurso = (tipo: string) => RECURSOS.get(tipo) ?? tipo;

/** O endereço de uma página, só quando é `http` ou `https`: nada mais vira link. */
export function enderecoWeb(valor: string): URL | null {
  if (!/^https?:\/\//i.test(valor)) return null;
  return URL.canParse(valor) ? new URL(valor) : null;
}

/** Nome da fonte; a página lida aparece como site e caminho, sem a consulta. */
export function rotuloDaFonte(fonte: string | null): string {
  if (fonte === null) return FONTE_NAO_REGISTRADA;
  const pagina = enderecoWeb(fonte);
  if (pagina) return `${pagina.host}${pagina.pathname}`.replace(/\/$/, "");
  return FONTES.get(fonte) ?? fonte;
}

export const rotuloDaOrigemDoApelido = (origem: string) =>
  ORIGENS_DE_APELIDO.get(origem) ?? rotuloDaFonte(origem);

/** Dia em UTC, como o banco grava: a data não muda com o fuso de quem vê. */
export function dia(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("pt-BR", {
    timeZone: "UTC",
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  });
}

export function cnpj(valor: string): string {
  if (/^\d{8}$/.test(valor))
    return valor.replace(/^(\d{2})(\d{3})(\d{3})$/, "$1.$2.$3");
  return valor.replace(
    /^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})$/,
    "$1.$2.$3/$4-$5",
  );
}

export const cnae = (valor: string) =>
  valor.replace(/^(\d{4})(\d)(\d{2})$/, "$1-$2/$3");

/** Sem nome lido, o banco só tem o código do município na fonte. */
export const municipio = (valor: string) =>
  /^\d+$/.test(valor) ? `Código ${valor}` : valor;

export const situacao = (valor: string) =>
  valor.charAt(0).toLocaleUpperCase("pt-BR") + valor.slice(1);

export const quantas = (n: number, uma: string, varias: string) =>
  `${n.toLocaleString("pt-BR")} ${n === 1 ? uma : varias}`;
