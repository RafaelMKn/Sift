// Dados 100% sintéticos: domínios reservados (example.com), CNPJs gerados por
// contador na faixa 9000xxxx (como `cnpj_sintetico` dos testes do Python), nomes
// e municípios inventados. A implementação não relê o relógio nem sorteia: o
// mesmo plano produz sempre a mesma prévia. Ela segue as regras do documento
// `docs/engenharia/discovery.md` (filtros, exclusões, escopo, ambíguos, meta e
// orçamento), lendo o catálogo registro a registro.
import { jsonAscii, sha256Ascii, sha256DoPlano } from "./canonico";
import { ErroFonte, type FonteDeProspeccao } from "./fonte";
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
import type {
  ConfirmacaoDeOrcamento,
  ExecucaoCriada,
  ItemDaPrevia,
  ModoDeSelecao,
  PedidoDeSelecao,
  Prospeccao,
  ResultadoDaSelecao,
} from "./tiposApi";
import { LIMITE_DA_SELECAO } from "./tiposApi";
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

/** A prévia devolve até 200 ambíguos e informa o total (docs/engenharia/prospeccao.md). */
const LIMITE_DE_AMBIGUOS = 200;

/** O que a fixture guarda de cada prospecção; só o estado muda, e só na seleção. */
interface Registro {
  id: string;
  descoberta: Descoberta;
  sha: string;
  duplicada_de: string | null;
  criada_em: string;
  estado: Prospeccao["estado"];
  selecao: ResultadoDaSelecao | null;
  selecionada_em: string | null;
}

const INSTANTE = Date.UTC(2026, 11, 1, 12, 0, 0);
const instante = (n: number) =>
  new Date(INSTANTE + n * 1000).toISOString().replace("Z", "+00:00");

function copiar<T>(valor: T): T {
  return structuredClone(valor);
}

/** A fonte de fixtures, com o que só os testes precisam ver. */
export interface FonteDeFixtures extends FonteDeProspeccao {
  /** Execuções criadas pelas seleções até agora, na ordem. */
  execucoesCriadas(): ExecucaoCriada[];
  /** Quantas chamadas a `criar` e a `duplicar` chegaram a ler a fonte. */
  leiturasDaFonte(): number;
}

/** Fonte em memória sobre o catálogo sintético; cada chamada começa do zero. */
export function criarFonteDeFixtures(
  catalogo: readonly RegistroDoCatalogo[] = CATALOGO_PADRAO,
  lote: number = LOTE_DA_FIXTURE,
): FonteDeFixtures {
  const registros = new Map<string, Registro>();
  const execucoes: ExecucaoCriada[] = [];
  let leituras = 0;

  function achar(id: string): Registro {
    const registro = registros.get(id);
    if (!registro) throw new ErroFonte("prospeccao_inexistente");
    return registro;
  }

  /** Orçamento confirmado: `{meta, orcamento}` iguais aos do plano, antes de ler a fonte. */
  function conferirConfirmacao(
    plano: QueryPlan,
    confirmacao: ConfirmacaoDeOrcamento | undefined,
  ) {
    if (
      !confirmacao ||
      confirmacao.meta !== plano.meta ||
      confirmacao.orcamento !== plano.orcamento
    )
      throw new ErroFonte("orcamento_nao_confirmado");
  }

  function gravar(plano: QueryPlan, duplicadaDe: string | null): Prospeccao {
    leituras += 1;
    const numero = registros.size + 1;
    const registro: Registro = {
      id: `pr-${String(numero).padStart(2, "0")}`,
      descoberta: descobrir(plano, catalogo, lote),
      sha: sha256DoPlano(plano),
      duplicada_de: duplicadaDe,
      criada_em: instante(numero),
      estado: "previa_pronta",
      selecao: null,
      selecionada_em: null,
    };
    registros.set(registro.id, registro);
    return visao(registro);
  }

  function visao(r: Registro): Prospeccao {
    const d = r.descoberta;
    return copiar({
      prospecting_run_id: r.id,
      estado: r.estado,
      plano_sha256: r.sha,
      plano: { ...d.plano, versao_plano: 1 },
      duplicada_de: r.duplicada_de,
      versoes: [{ adaptador: "catalogo", versao: "000001-fixture" }],
      contagens: d.contagens,
      recusas: d.recusas,
      avisos: d.avisos,
      orcamento_esgotado: d.orcamento_esgotado,
      total: d.candidatos.length,
      total_ambiguos: d.ambiguos.length,
      modo_selecao: r.selecao?.modo ?? null,
      total_selecionados: r.selecao?.identidades.length ?? null,
      criada_em: r.criada_em,
      selecionada_em: r.selecionada_em,
    });
  }

  /** O cursor é opaco e amarrado à prospecção (id e hash do plano) e ao resultado. */
  function impressao(r: Registro): string {
    return sha256Ascii(jsonAscii([r.id, r.sha, r.descoberta.candidatos])).slice(
      0,
      16,
    );
  }

  function posicaoDoCursor(r: Registro, apos: string | null | undefined) {
    if (apos === null || apos === undefined) return 0;
    const achado = CURSOR.exec(apos);
    if (!achado || achado[1] !== impressao(r))
      throw new ErroFonte("cursor_invalido");
    const posicao = Number(achado[2]);
    if (posicao > r.descoberta.candidatos.length)
      throw new ErroFonte("cursor_invalido");
    return posicao;
  }

  function item(r: Registro, c: CandidatoResolvido): ItemDaPrevia {
    const identidade = identidadeDe(c.candidato);
    const execucao = r.selecao?.execucoes.find(
      (e) => e.identidade === identidade,
    );
    return {
      identidade,
      candidato: c.candidato,
      resolucao: c.resolucao,
      selecionado: execucao !== undefined,
      investigation_run_id: execucao?.investigation_run_id ?? null,
    };
  }

  /** As identidades que o pedido escolhe, ou a recusa `selecao_invalida`. */
  function escolhidas(r: Registro, pedido: PedidoDeSelecao): string[] {
    const { candidatos, ambiguos } = r.descoberta;
    const promovidos = candidatos.map((c) => identidadeDe(c.candidato));
    if (pedido.modo === "automatica")
      return "identidades" in pedido ? invalida() : promovidos;
    if (pedido.modo !== "manual") return invalida();
    const { identidades } = pedido;
    const livres = new Set(promovidos);
    const duvidosos = new Set(ambiguos.map((c) => identidadeDe(c.candidato)));
    if (
      !Array.isArray(identidades) ||
      identidades.length < 1 ||
      identidades.length > LIMITE_DA_SELECAO ||
      new Set(identidades).size !== identidades.length ||
      identidades.some((i) => duvidosos.has(i) || !livres.has(i))
    )
      return invalida();
    return [...identidades];
  }
  const invalida = (): never => {
    throw new ErroFonte("selecao_invalida");
  };

  const mesmaSelecao = (
    feita: ResultadoDaSelecao,
    modo: ModoDeSelecao,
    identidades: string[],
  ) =>
    feita.modo === modo &&
    feita.identidades.length === identidades.length &&
    feita.identidades.every((i) => identidades.includes(i));

  return {
    async criar(plano, confirmacao) {
      const validado = validarPlano(plano);
      if (!validado.ok) throw new ErroFonte("plano_invalido");
      conferirConfirmacao(validado.plano, confirmacao);
      return gravar(validado.plano, null);
    },
    async ler(id) {
      return visao(achar(id));
    },
    async lerPrevia(id, { tamanho, apos }) {
      const r = achar(id);
      if (!Number.isInteger(tamanho) || tamanho < 1 || tamanho > LIMITES.pagina)
        throw new ErroFonte("cursor_invalido");
      const d = r.descoberta;
      const inicio = posicaoDoCursor(r, apos);
      const fim = inicio + tamanho;
      return copiar({
        prospecting_run_id: r.id,
        plano_sha256: r.sha,
        estado: r.estado,
        itens: d.candidatos.slice(inicio, fim).map((c) => item(r, c)),
        proximo: fim < d.candidatos.length ? `${impressao(r)}.${fim}` : null,
        total: d.candidatos.length,
        ambiguos: d.ambiguos
          .slice(0, LIMITE_DE_AMBIGUOS)
          .map((c) => item(r, c)),
        total_ambiguos: d.ambiguos.length,
        contagens: d.contagens,
        recusas: d.recusas,
        avisos: d.avisos,
        orcamento_esgotado: d.orcamento_esgotado,
        versoes: [{ adaptador: "catalogo", versao: "000001-fixture" }],
      });
    },
    async selecionar(id, pedido) {
      const r = achar(id);
      const identidades = escolhidas(r, pedido);
      if (r.selecao) {
        if (!mesmaSelecao(r.selecao, pedido.modo, identidades))
          throw new ErroFonte("selecao_ja_feita");
        return { ...copiar(r.selecao), criada: false };
      }
      const feitas = identidades.map((identidade) => ({
        identidade,
        investigation_run_id: `ir-${String(execucoes.length + 1).padStart(3, "0")}`,
      }));
      execucoes.push(...feitas);
      r.selecao = {
        prospecting_run_id: r.id,
        plano_sha256: r.sha,
        modo: pedido.modo,
        identidades,
        execucoes: feitas,
        criada: true,
      };
      r.estado = "selecionada";
      r.selecionada_em = instante(registros.size + execucoes.length);
      return copiar(r.selecao);
    },
    async duplicar(id, confirmacao) {
      const r = achar(id);
      conferirConfirmacao(r.descoberta.plano, confirmacao);
      return gravar(r.descoberta.plano, r.id);
    },
    execucoesCriadas: () => copiar(execucoes),
    leiturasDaFonte: () => leituras,
  };
}
