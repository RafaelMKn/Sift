// Dados 100% sintéticos: domínios reservados (example.com), CNPJs gerados por
// contador na faixa 9000xxxx (como `cnpj_sintetico` dos testes do Python), nomes
// e municípios inventados. A implementação não relê o relógio nem sorteia: o
// mesmo plano produz sempre a mesma prévia. Ela segue as regras do documento
// `docs/engenharia/discovery.md` (filtros, exclusões, escopo, ambíguos, meta e
// orçamento), lendo o catálogo registro a registro.
import { jsonAscii, sha256Ascii, sha256DoPlano } from "./canonico";
import {
  ErroFonte,
  type FonteDeProspeccao,
  type ProspeccaoIniciada,
} from "./fonte";
import {
  type Candidato,
  type CandidatoResolvido,
  type Contagens,
  FILTROS,
  identidadeDe,
  LIMITES,
  type QueryPlan,
  type Recusa,
  type Resolucao,
  type Situacao,
} from "./tipos";
import { validarPlano } from "./validacao";

/** Um registro do catálogo sintético, na ordem em que as fontes o entregam. */
export interface RegistroDoCatalogo {
  candidato: Candidato;
  resolucao: Resolucao;
  /** Registro que a fonte entrega mas não vira candidato (`cnpj_invalido`, p. ex.). */
  recusa?: "cnpj_invalido" | "registro_nao_normalizado";
}

function digito(corpo: string): string {
  const pesos = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2].slice(-corpo.length);
  const soma = [...corpo].reduce((s, d, i) => s + Number(d) * pesos[i], 0);
  const resto = soma % 11;
  return String(resto < 2 ? 0 : 11 - resto);
}

export function cnpjSintetico(n: number): string {
  let corpo = `${String(90_000_000 + n).padStart(8, "0")}0001`;
  corpo += digito(corpo);
  return corpo + digito(corpo);
}

const MUNICIPIOS = [
  ["9001", "Município Sintético Alfa"],
  ["9002", "Município Sintético Beta"],
  ["9003", "Município Sintético Gama"],
] as const;
const CNAES = [
  ["4781400", "ecommerce"],
  ["6201501", "saas"],
  ["8630504", "clinica"],
  ["7020400", "b2b_servicos"],
  ["4789099", "outro"],
] as const;

const nova = (criterio: string): Resolucao => ({
  situacao: "nova",
  criterio,
  company_ids: [],
  establishment_id: null,
});
const conhecida = (n: number): Resolucao => ({
  situacao: "conhecida",
  criterio: "cnpj_completo",
  company_ids: [`co-${n}`],
  establishment_id: `es-${n}`,
});
const ambigua = (n: number): Resolucao => ({
  situacao: "ambigua",
  criterio: "cnpj_raiz",
  company_ids: [`co-${n}a`, `co-${n}b`],
  establishment_id: null,
});

const CONHECIDAS = new Set([3, 7, 11]);
const AMBIGUAS = new Set([5, 9, 14]);
const RECUSADA = 13;

function rfb(n: number): RegistroDoCatalogo {
  const [codigo, nomeMunicipio] = MUNICIPIOS[n % MUNICIPIOS.length];
  const [cnae, tipo] = CNAES[n % CNAES.length];
  const cnpj = cnpjSintetico(n);
  const rotulo = String(n).padStart(2, "0");
  return {
    candidato: {
      fonte: "rfb",
      chave: cnpj,
      nome: `Empresa Exemplo ${rotulo}`,
      cnpj,
      dominio: n % 2 ? `empresa-${rotulo}.example.com` : null,
      uf: "RJ",
      municipio_codigo: codigo,
      municipio_nome: nomeMunicipio,
      cnae_principal: cnae,
      tipo_negocio: tipo,
      latitude: null,
      longitude: null,
      origens: [{ fonte: "rfb", chave: cnpj }],
    },
    resolucao: CONHECIDAS.has(n)
      ? conhecida(n)
      : AMBIGUAS.has(n)
        ? ambigua(n)
        : nova("sem_correspondencia"),
    ...(n === RECUSADA && { recusa: "cnpj_invalido" as const }),
  };
}

function osm(n: number): RegistroDoCatalogo {
  const [codigo, nomeMunicipio] = MUNICIPIOS[n % MUNICIPIOS.length];
  const [, tipo] = CNAES[n % CNAES.length];
  const chave = `node:${1000 + n}`;
  return {
    candidato: {
      fonte: "osm",
      chave,
      nome: `Ponto Exemplo ${1000 + n}`,
      cnpj: null,
      dominio: null,
      uf: "RJ",
      municipio_codigo: codigo,
      municipio_nome: nomeMunicipio,
      cnae_principal: null,
      tipo_negocio: tipo,
      latitude: null,
      longitude: null,
      origens: [{ fonte: "osm", chave }],
    },
    resolucao: nova("sem_cnpj"),
  };
}

/** 16 estabelecimentos da RFB (1 recusado, 3 conhecidos, 3 ambíguos) e 4 pontos do OSM. */
export const CATALOGO_PADRAO: readonly RegistroDoCatalogo[] = [
  ...Array.from({ length: 16 }, (_, i) => rfb(i + 1)),
  ...Array.from({ length: 4 }, (_, i) => osm(i + 1)),
];

const AVISO_TEXTO = "catalogo:filtro_nao_aplicado:texto";
const AVISO_OSM_CNAE = "catalogo:osm_nao_consultado_com_cnae";

interface Descoberta {
  plano: QueryPlan;
  candidatos: CandidatoResolvido[];
  ambiguos: CandidatoResolvido[];
  contagens: Contagens;
  recusas: Recusa[];
  avisos: string[];
  orcamento_esgotado: boolean;
  impressao: string;
}

function casa(plano: QueryPlan, c: Candidato): boolean {
  const regras: Record<(typeof FILTROS)[number], string | null> = {
    ufs: c.uf,
    municipios: c.municipio_codigo,
    cnaes: c.cnae_principal,
    tipos_negocio: c.tipo_negocio,
  };
  return FILTROS.every(
    (f) =>
      plano[f].length === 0 || (plano[f] as string[]).includes(regras[f] ?? ""),
  );
}

interface Leitura {
  candidatos: CandidatoResolvido[];
  ambiguos: CandidatoResolvido[];
  recusas: Recusa[];
  contagens: Contagens;
}

/** Entra no escopo do plano? A ambígua nunca chega aqui. */
const noEscopo = (plano: QueryPlan, situacao: Situacao) =>
  plano.escopo === "ambas" ||
  (plano.escopo === "novas") === (situacao === "nova");

/** Processa um registro já lido: recusa, exclusão, ambíguos, candidatos ou fora do escopo. */
function ler(plano: QueryPlan, registro: RegistroDoCatalogo, leitura: Leitura) {
  const { contagens } = leitura;
  if (registro.recusa) {
    contagens.recusados += 1;
    leitura.recusas.push({ adaptador: "catalogo", codigo: registro.recusa });
  } else if (plano.exclusoes.includes(identidadeDe(registro.candidato))) {
    contagens.excluidos += 1;
  } else {
    contagens.unicos += 1;
    const { situacao } = registro.resolucao;
    if (situacao === "ambigua") leitura.ambiguos.push(registro);
    else if (noEscopo(plano, situacao)) leitura.candidatos.push(registro);
    else contagens.fora_do_escopo += 1;
  }
}

/**
 * Registros por lote da fixture. O adaptador real entrega até 200 por consulta
 * (`TAMANHO_LOTE` em descoberta.py); com o catálogo de exemplo isso caberia em um
 * lote só e a prévia nunca mostraria a leitura parcial. Dois deixa o contrato à vista.
 */
export const LOTE_DA_FIXTURE = 2;

/**
 * Lê em lotes, como o descobridor: cada lote é o menor entre `lote` e o saldo do
 * orçamento, e conta inteiro em `lidos`, mesmo que a meta feche no meio dele (os
 * itens depois da meta não são processados). Devolve se o orçamento acabou antes
 * da meta com registro ainda por ler: o único caso de `orcamento_esgotado`.
 */
function lerEmLotes(
  plano: QueryPlan,
  aLer: readonly RegistroDoCatalogo[],
  lote: number,
  leitura: Leitura,
): boolean {
  const { contagens, candidatos } = leitura;
  let posicao = 0;
  while (posicao < aLer.length && candidatos.length < plano.meta) {
    const saldo = plano.orcamento - contagens.lidos;
    if (saldo <= 0) return true;
    const pagina = aLer.slice(posicao, posicao + Math.min(lote, saldo));
    posicao += pagina.length;
    contagens.lidos += pagina.length;
    for (const registro of pagina) {
      if (candidatos.length >= plano.meta) break;
      ler(plano, registro, leitura);
    }
  }
  return false;
}

function descobrir(
  plano: QueryPlan,
  catalogo: readonly RegistroDoCatalogo[],
  lote: number,
): Descoberta {
  const aLer = catalogo.filter(
    (r) =>
      !(plano.cnaes.length && r.candidato.fonte === "osm") &&
      casa(plano, r.candidato),
  );
  const leitura: Leitura = {
    candidatos: [],
    ambiguos: [],
    recusas: [],
    contagens: {
      lidos: 0,
      unicos: 0,
      duplicados: 0,
      excluidos: 0,
      fora_do_escopo: 0,
      recusados: 0,
    },
  };
  const orcamentoEsgotado = lerEmLotes(plano, aLer, lote, leitura);
  const { candidatos, ambiguos, recusas, contagens } = leitura;
  const avisos = [
    ...(plano.texto ? [AVISO_TEXTO] : []),
    ...(plano.cnaes.length ? [AVISO_OSM_CNAE] : []),
  ].sort();
  // A impressão cobre tudo o que a lista devolve de cada item (candidato, situação,
  // critério, Companies e Establishment): outro estado do Workspace muda o cursor.
  const impressao = sha256Ascii(
    jsonAscii([sha256DoPlano(plano), candidatos]),
  ).slice(0, 16);
  return {
    plano,
    candidatos,
    ambiguos,
    contagens,
    recusas,
    avisos,
    orcamento_esgotado: orcamentoEsgotado,
    impressao,
  };
}

const CURSOR = /^([0-9a-f]{16})\.(\d{1,9})$/;

function posicaoDoCursor(
  d: Descoberta,
  apos: string | null | undefined,
): number {
  if (apos === null || apos === undefined) return 0;
  const achado = CURSOR.exec(apos);
  if (!achado)
    throw new ErroFonte("cursor_invalido", "O cursor está malformado.");
  if (achado[1] !== d.impressao)
    throw new ErroFonte(
      "cursor_invalido",
      "O cursor é de outro plano ou de outro estado do catálogo; recomece a prévia.",
    );
  const posicao = Number(achado[2]);
  if (posicao > d.candidatos.length)
    throw new ErroFonte(
      "cursor_invalido",
      "O cursor está além do fim do resultado.",
    );
  return posicao;
}

function copiar<T>(valor: T): T {
  return structuredClone(valor);
}

/** A fonte de fixtures, com o que só os testes precisam ver. */
export interface FonteDeFixtures extends FonteDeProspeccao {
  /** Prospecções iniciadas até agora, na ordem. */
  iniciadas(): ProspeccaoIniciada[];
}

/** Fonte em memória sobre o catálogo sintético; cada chamada começa do zero. */
export function criarFonteDeFixtures(
  catalogo: readonly RegistroDoCatalogo[] = CATALOGO_PADRAO,
  lote: number = LOTE_DA_FIXTURE,
): FonteDeFixtures {
  const planos = new Map<string, Descoberta>();
  const confirmados = new Set<string>();
  const iniciadas: ProspeccaoIniciada[] = [];

  function achar(sha: string): Descoberta {
    const d = planos.get(sha);
    if (!d) throw new ErroFonte("plano_desconhecido", "Plano não encontrado.");
    return d;
  }

  function conferirSelecao(d: Descoberta, identidades: string[]): string[] {
    if (identidades.length === 0)
      throw new ErroFonte(
        "selecao_invalida",
        "Selecione ao menos um candidato.",
      );
    if (new Set(identidades).size !== identidades.length)
      throw new ErroFonte("selecao_invalida", "A seleção repete candidatos.");
    const promovidos = new Set(
      d.candidatos.map((c) => identidadeDe(c.candidato)),
    );
    const ambiguos = new Set(d.ambiguos.map((c) => identidadeDe(c.candidato)));
    for (const id of identidades) {
      if (ambiguos.has(id))
        throw new ErroFonte(
          "selecao_invalida",
          "Candidato ambíguo não pode ser selecionado: ele espera a revisão humana.",
        );
      if (!promovidos.has(id))
        throw new ErroFonte("selecao_invalida", "Candidato fora da prévia.");
    }
    return [...identidades];
  }

  return {
    async criarPlano(plano) {
      const validado = validarPlano(plano);
      if (!validado.ok)
        throw new ErroFonte(
          "plano_invalido",
          Object.values(validado.erros).join(" "),
        );
      const sha = sha256DoPlano(validado.plano);
      if (!planos.has(sha))
        planos.set(sha, descobrir(validado.plano, catalogo, lote));
      return { plano_sha256: sha, plano: copiar(validado.plano) };
    },
    async lerPrevia(sha, { tamanho, apos }) {
      const d = achar(sha);
      if (!Number.isInteger(tamanho) || tamanho < 1 || tamanho > LIMITES.pagina)
        throw new ErroFonte(
          "cursor_invalido",
          `\`tamanho\` deve ser um inteiro entre 1 e ${LIMITES.pagina}.`,
        );
      const inicio = posicaoDoCursor(d, apos);
      const fim = inicio + tamanho;
      return copiar({
        plano_sha256: sha,
        itens: d.candidatos.slice(inicio, fim),
        proximo: fim < d.candidatos.length ? `${d.impressao}.${fim}` : null,
        total: d.candidatos.length,
        ambiguos: d.ambiguos,
        contagens: d.contagens,
        recusas: d.recusas,
        avisos: d.avisos,
        orcamento_esgotado: d.orcamento_esgotado,
      });
    },
    async selecionar(sha, identidades) {
      return {
        plano_sha256: sha,
        identidades: conferirSelecao(achar(sha), identidades),
      };
    },
    async confirmarOrcamento(sha, orcamento) {
      const { plano } = achar(sha);
      if (orcamento !== plano.orcamento)
        throw new ErroFonte(
          "orcamento_nao_confirmado",
          "O orçamento confirmado não é o do plano.",
        );
      confirmados.add(sha);
      return {
        plano_sha256: sha,
        meta: plano.meta,
        orcamento: plano.orcamento,
      };
    },
    async iniciar(pedido) {
      const d = achar(pedido.plano_sha256);
      const { confirmacao } = pedido;
      if (
        !confirmados.has(pedido.plano_sha256) ||
        confirmacao?.plano_sha256 !== pedido.plano_sha256 ||
        confirmacao.orcamento !== d.plano.orcamento ||
        confirmacao.meta !== d.plano.meta
      )
        throw new ErroFonte(
          "orcamento_nao_confirmado",
          "Confirme o orçamento do plano antes de iniciar.",
        );
      if (pedido.selecao.modo === "manual")
        conferirSelecao(d, pedido.selecao.identidades);
      const iniciada = {
        prospecting_run_id: `pr-${String(iniciadas.length + 1).padStart(2, "0")}`,
        plano_sha256: pedido.plano_sha256,
      };
      iniciadas.push(iniciada);
      return { ...iniciada };
    },
    iniciadas: () => copiar(iniciadas),
  };
}
