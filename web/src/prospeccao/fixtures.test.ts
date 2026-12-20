import { describe, expect, it } from "vitest";
import {
  CATALOGO_PADRAO,
  cnpjSintetico,
  criarFonteDeFixtures,
  LOTE_DA_FIXTURE,
} from "./fixtures";
import { ErroFonte } from "./fonte";
import { identidadeDe, type QueryPlan } from "./tipos";
import type { PaginaDaPrevia, PedidoDeSelecao } from "./tiposApi";

const PLANO: QueryPlan = {
  texto: "",
  ufs: ["RJ"],
  municipios: [],
  cnaes: [],
  tipos_negocio: [],
  icp: null,
  oferta: null,
  meta: 8,
  orcamento: 100,
  escopo: "ambas",
  exclusoes: [],
};
const com = (extra: Partial<QueryPlan>): QueryPlan => ({ ...PLANO, ...extra });

/** A confirmação certa do orçamento, igual à `meta` e ao `orcamento` do plano. */
const confirmacaoDe = (plano: QueryPlan) => ({
  meta: plano.meta,
  orcamento: plano.orcamento,
});

async function criar(plano: QueryPlan, fonte = criarFonteDeFixtures()) {
  const criada = await fonte.criar(plano, confirmacaoDe(plano));
  return {
    fonte,
    id: criada.prospecting_run_id,
    sha: criada.plano_sha256,
    criada,
  };
}

async function todasAsPaginas(
  fonte: ReturnType<typeof criarFonteDeFixtures>,
  id: string,
  tamanho: number,
): Promise<PaginaDaPrevia[]> {
  const paginas: PaginaDaPrevia[] = [];
  let apos: string | null = null;
  do {
    const p: PaginaDaPrevia = await fonte.lerPrevia(id, { tamanho, apos });
    paginas.push(p);
    apos = p.proximo;
  } while (apos);
  return paginas;
}

async function recusa(promessa: Promise<unknown>): Promise<ErroFonte> {
  try {
    await promessa;
  } catch (e) {
    if (e instanceof ErroFonte) return e;
    throw e;
  }
  throw new Error("deveria ter recusado");
}

describe("dados sintéticos", () => {
  it("só domínios reservados e CNPJs na faixa sintética 9000xxxx, sem nome de empresa real", () => {
    for (const { candidato } of CATALOGO_PADRAO) {
      if (candidato.dominio)
        expect(candidato.dominio).toMatch(/\.example\.com$/);
      if (candidato.cnpj) expect(candidato.cnpj).toMatch(/^9000\d{4}0001\d\d$/);
      expect(candidato.nome).toMatch(/^(Empresa|Ponto) Exemplo \d+$/);
      expect(candidato.municipio_nome).toMatch(/^Município Sintético /);
    }
  });

  it("os dígitos verificadores seguem o cnpj_sintetico do Python", () => {
    // Valores de tests/catalogo_sintetico.py::cnpj_sintetico(1), (2) e (16), rodado em Python.
    expect(cnpjSintetico(1)).toBe("90000001000129");
    expect(cnpjSintetico(2)).toBe("90000002000173");
    expect(cnpjSintetico(16)).toBe("90000016000197");
  });
});

describe("regras da descoberta na fonte de fixtures", () => {
  it("o mesmo plano dá o mesmo plano_sha256 e a mesma prévia, também em outra fonte", async () => {
    const a = await criar(PLANO);
    const b = await criar(com({ ufs: ["RJ", "RJ"] }));
    expect(a.sha).toBe(b.sha);
    // O mesmo resultado, salvo o id da prospecção e o cursor, que são dela.
    const sem = (p: PaginaDaPrevia) => ({
      ...p,
      prospecting_run_id: "",
      proximo: null,
    });
    expect(sem(await a.fonte.lerPrevia(a.id, { tamanho: 100 }))).toEqual(
      sem(await b.fonte.lerPrevia(b.id, { tamanho: 100 })),
    );
  });

  it("para ao chegar na meta e a meta não é promessa: sem registros de sobra, a prévia fica abaixo dela", async () => {
    const { fonte, id } = await criar(com({ meta: 8 }));
    const cheia = await fonte.lerPrevia(id, { tamanho: 100 });
    expect(cheia.total).toBe(8);
    expect(cheia.contagens.lidos).toBe(10);
    const outra = await criar(com({ meta: 10_000, orcamento: 1_000_000 }));
    const parcial = await outra.fonte.lerPrevia(outra.id, { tamanho: 100 });
    expect(parcial.total).toBeLessThan(10_000);
    expect(parcial.orcamento_esgotado).toBe(false);
  });

  it("o orçamento limita o que é lido e sinaliza que parou nele antes da meta", async () => {
    const { fonte, id } = await criar(com({ meta: 8, orcamento: 8 }));
    const p = await fonte.lerPrevia(id, { tamanho: 100 });
    expect(p.contagens.lidos).toBe(8);
    expect(p.orcamento_esgotado).toBe(true);
    expect(p.total).toBeLessThan(8);
  });

  it("orçamento gasto exatamente quando a meta chega não conta como esgotado", async () => {
    const { fonte, id } = await criar(com({ meta: 8, orcamento: 10 }));
    const p = await fonte.lerPrevia(id, { tamanho: 100 });
    expect(p.total).toBe(8);
    expect(p.orcamento_esgotado).toBe(false);
  });

  it("ambíguos vão à parte e nunca entram nos candidatos, em nenhum escopo", async () => {
    for (const escopo of ["novas", "conhecidas", "ambas"] as const) {
      const { fonte, id } = await criar(
        com({ escopo, meta: 100, orcamento: 100 }),
      );
      const p = await fonte.lerPrevia(id, { tamanho: 100 });
      expect(p.ambiguos.length).toBe(3);
      expect(p.ambiguos.every((c) => c.resolucao.situacao === "ambigua")).toBe(
        true,
      );
      expect(p.itens.every((c) => c.resolucao.situacao !== "ambigua")).toBe(
        true,
      );
    }
  });

  it("o escopo promove só as situações pedidas e conta o resto como fora do escopo", async () => {
    const quais = async (escopo: QueryPlan["escopo"]) => {
      const { fonte, id } = await criar(
        com({ escopo, meta: 100, orcamento: 100 }),
      );
      const p = await fonte.lerPrevia(id, { tamanho: 100 });
      return {
        situacoes: new Set(p.itens.map((i) => i.resolucao.situacao)),
        p,
      };
    };
    const novas = await quais("novas");
    expect([...novas.situacoes]).toEqual(["nova"]);
    expect(novas.p.contagens.fora_do_escopo).toBe(3);
    const conhecidas = await quais("conhecidas");
    expect([...conhecidas.situacoes]).toEqual(["conhecida"]);
    expect(conhecidas.p.total).toBe(3);
  });

  it("filtros valem como OU dentro da lista e como E entre filtros", async () => {
    const total = async (extra: Partial<QueryPlan>) => {
      const { fonte, id } = await criar(
        com({ meta: 100, orcamento: 100, ...extra }),
      );
      const p = await fonte.lerPrevia(id, { tamanho: 100 });
      return p.total + p.ambiguos.length + p.contagens.fora_do_escopo;
    };
    const alfa = await total({ municipios: ["9001"] });
    const beta = await total({ municipios: ["9002"] });
    expect(await total({ municipios: ["9001", "9002"] })).toBe(alfa + beta);
    expect(
      await total({ municipios: ["9001"], tipos_negocio: ["saas"] }),
    ).toBeLessThan(alfa);
    expect(await total({ ufs: ["SP"] })).toBe(0);
  });

  it("exclusões tiram o candidato da prévia e entram na contagem", async () => {
    const { fonte, id } = await criar(
      com({ exclusoes: [`cnpj:${cnpjSintetico(1)}`, "osm:node:1001"] }),
    );
    const p = await fonte.lerPrevia(id, { tamanho: 100 });
    expect(p.contagens.excluidos).toBe(1);
    expect(p.itens.map((i) => identidadeDe(i.candidato))).not.toContain(
      `cnpj:${cnpjSintetico(1)}`,
    );
  });

  it("com CNAE o OSM não é consultado e o aviso diz isso; o texto gera aviso de filtro não aplicado", async () => {
    const { fonte, id } = await criar(
      com({
        ufs: [],
        cnaes: ["4781400"],
        texto: "loja",
        meta: 100,
        orcamento: 100,
      }),
    );
    const p = await fonte.lerPrevia(id, { tamanho: 100 });
    expect(p.avisos).toEqual([
      "catalogo:filtro_nao_aplicado:texto",
      "catalogo:osm_nao_consultado_com_cnae",
    ]);
    expect(p.itens.every((i) => i.candidato.fonte === "rfb")).toBe(true);
  });

  it("um lote conta inteiro em lidos, mesmo que a meta feche no primeiro item dele", async () => {
    // Mesmos números do teste do descobridor em Python (L-058): lote de 2, meta 1, orçamento acima de 2.
    expect(LOTE_DA_FIXTURE).toBe(2);
    const { fonte, id } = await criar(
      com({ meta: 1, orcamento: 10 }),
      criarFonteDeFixtures(CATALOGO_PADRAO, 2),
    );
    const p = await fonte.lerPrevia(id, { tamanho: 100 });
    expect(p.total).toBe(1);
    expect(p.contagens.lidos).toBe(2);
    // O segundo item do lote foi lido, mas não é processado depois da meta.
    expect(p.contagens.unicos).toBe(1);
    expect(p.orcamento_esgotado).toBe(false);
    const umPorVez = await criar(
      com({ meta: 1, orcamento: 10 }),
      criarFonteDeFixtures(CATALOGO_PADRAO, 1),
    );
    const unico = await umPorVez.fonte.lerPrevia(umPorVez.id, {
      tamanho: 100,
    });
    expect(unico.contagens.lidos).toBe(1);
  });

  it("o último lote é cortado pelo saldo do orçamento e o lote da meta não passa dele", async () => {
    const lote3 = criarFonteDeFixtures(CATALOGO_PADRAO, 3);
    const { id } = await criar(com({ meta: 8, orcamento: 8 }), lote3);
    const p = await lote3.lerPrevia(id, { tamanho: 100 });
    // Lotes de 3, 3 e 2: o último é só o saldo.
    expect(p.contagens.lidos).toBe(8);
    expect(p.orcamento_esgotado).toBe(true);
    const meta = await criar(com({ meta: 1, orcamento: 1 }), lote3);
    const m = await lote3.lerPrevia(meta.id, { tamanho: 100 });
    expect(m.contagens.lidos).toBe(1);
    expect(m.orcamento_esgotado).toBe(false);
  });

  it("registro recusado pela fonte conta em lidos e em recusados, com o código", async () => {
    const { fonte, id } = await criar(com({ meta: 100, orcamento: 100 }));
    const p = await fonte.lerPrevia(id, { tamanho: 100 });
    expect(p.recusas).toEqual([
      { adaptador: "catalogo", codigo: "cnpj_invalido" },
    ]);
    expect(p.contagens.recusados).toBe(1);
  });

  it("invariantes da contagem: lidos >= únicos + duplicados + excluídos + recusados (= sem corte da meta), e únicos = promovidos + ambíguos + fora do escopo", async () => {
    for (const extra of [
      { meta: 100, orcamento: 100 },
      { meta: 4, orcamento: 100, escopo: "novas" as const },
      { meta: 5, orcamento: 7 },
      { meta: 100, orcamento: 100, exclusoes: [`cnpj:${cnpjSintetico(2)}`] },
    ]) {
      const { fonte, id } = await criar(com(extra));
      const {
        contagens: c,
        total,
        ambiguos,
      } = await fonte.lerPrevia(id, { tamanho: 100 });
      // Igual, salvo quando a meta fecha no meio do último lote: o resto dele só é lido.
      expect(c.lidos).toBeGreaterThanOrEqual(
        c.unicos + c.duplicados + c.excluidos + c.recusados,
      );
      if (total + ambiguos.length < extra.meta)
        expect(c.lidos).toBe(
          c.unicos + c.duplicados + c.excluidos + c.recusados,
        );
      expect(c.unicos).toBe(total + ambiguos.length + c.fora_do_escopo);
      expect(c.lidos).toBeLessThanOrEqual(extra.orcamento);
    }
  });
});

describe("prévia paginada por cursor", () => {
  it.each([1, 2, 3, 5, 100])(
    "tamanho %i: nenhuma página repete item e juntas dão o total",
    async (tamanho) => {
      const { fonte, id } = await criar(PLANO);
      const paginas = await todasAsPaginas(fonte, id, tamanho);
      const ids = paginas.flatMap((p) =>
        p.itens.map((i) => identidadeDe(i.candidato)),
      );
      expect(new Set(ids).size).toBe(ids.length);
      expect(ids).toHaveLength(paginas[0].total);
      for (const p of paginas.slice(0, -1))
        expect(p.itens).toHaveLength(tamanho);
      expect(paginas.at(-1)?.proximo).toBeNull();
    },
  );

  it("recusa cursor de outro plano, malformado, além do fim e tamanho fora da faixa", async () => {
    const a = await criar(PLANO);
    const b = await criar(com({ meta: 3 }));
    const { proximo } = await a.fonte.lerPrevia(a.id, { tamanho: 2 });
    expect(proximo).not.toBeNull();
    const e1 = await recusa(
      b.fonte.lerPrevia(b.id, { tamanho: 2, apos: proximo }),
    );
    expect(e1.codigo).toBe("cursor_invalido");
    for (const apos of [
      "lixo",
      "0123456789abcdef.x",
      `${proximo?.split(".")[0]}.999`,
    ]) {
      expect(
        (await recusa(a.fonte.lerPrevia(a.id, { tamanho: 2, apos }))).codigo,
      ).toBe("cursor_invalido");
    }
    for (const tamanho of [0, 1001, 1.5, Number.NaN])
      expect((await recusa(a.fonte.lerPrevia(a.id, { tamanho }))).codigo).toBe(
        "cursor_invalido",
      );
  });

  it("o cursor vale para o mesmo resultado e é recusado quando só as Companies ou a Establishment mudam", async () => {
    const outroEstado = CATALOGO_PADRAO.map((r) =>
      r.resolucao.situacao === "conhecida"
        ? {
            ...r,
            resolucao: {
              ...r.resolucao,
              company_ids: ["co-outra"],
              establishment_id: "es-outra",
            },
          }
        : r,
    );
    const a = await criar(PLANO);
    const b = await criar(PLANO, criarFonteDeFixtures(outroEstado));
    expect(a.sha).toBe(b.sha);
    const { proximo } = await a.fonte.lerPrevia(a.id, { tamanho: 2 });
    expect(proximo).not.toBeNull();
    await a.fonte.lerPrevia(a.id, { tamanho: 2, apos: proximo });
    const recusado = await recusa(
      b.fonte.lerPrevia(b.id, { tamanho: 2, apos: proximo }),
    );
    expect(recusado.codigo).toBe("cursor_invalido");
  });

  it("o aviso que vem do plano sai mesmo quando a leitura para na primeira página, por meta ou por orçamento", async () => {
    for (const parada of [
      { meta: 1, orcamento: 100 },
      { meta: 1, orcamento: 1 },
    ]) {
      const { fonte, id } = await criar(
        com({ ufs: [], cnaes: ["4781400"], texto: "loja", ...parada }),
      );
      const p = await fonte.lerPrevia(id, { tamanho: 1 });
      expect(p.avisos).toContain("catalogo:osm_nao_consultado_com_cnae");
      expect(p.avisos).toContain("catalogo:filtro_nao_aplicado:texto");
    }
  });

  it("o cursor de uma prospecção não vale em outra do mesmo plano (é amarrado ao id)", async () => {
    const a = await criar(PLANO);
    const copia = await a.fonte.duplicar(a.id, confirmacaoDe(PLANO));
    const { proximo } = await a.fonte.lerPrevia(a.id, { tamanho: 2 });
    const erro = await recusa(
      a.fonte.lerPrevia(copia.prospecting_run_id, {
        tamanho: 2,
        apos: proximo,
      }),
    );
    expect(erro.codigo).toBe("cursor_invalido");
  });
});

describe("criar, ler e duplicar", () => {
  it("prospecção desconhecida é recusada em todas as operações, sem repetir o id", async () => {
    const fonte = criarFonteDeFixtures();
    const id = "id-que-nao-existe-123";
    const erros = [
      await recusa(fonte.ler(id)),
      await recusa(fonte.lerPrevia(id, { tamanho: 5 })),
      await recusa(fonte.selecionar(id, { modo: "automatica" })),
      await recusa(fonte.duplicar(id, confirmacaoDe(PLANO))),
    ];
    for (const e of erros) {
      expect(e.codigo).toBe("prospeccao_inexistente");
      expect(e.message).not.toContain(id);
    }
  });

  it("criar recusa o que o contrato recusa, sem repetir o plano", async () => {
    const fonte = criarFonteDeFixtures();
    const ruim = com({ meta: 0, texto: "texto-do-plano-ruim" });
    const erro = await recusa(fonte.criar(ruim, confirmacaoDe(ruim)));
    expect(erro.codigo).toBe("plano_invalido");
    expect(erro.message).not.toContain("texto-do-plano-ruim");
    expect(
      (
        await recusa(
          fonte.criar(com({ ufs: [], texto: "" }), confirmacaoDe(PLANO)),
        )
      ).codigo,
    ).toBe("plano_invalido");
    expect(fonte.leiturasDaFonte()).toBe(0);
  });

  it("sem a confirmação certa do orçamento a fonte não é lida e nada é criado", async () => {
    const fonte = criarFonteDeFixtures();
    for (const confirmacao of [
      undefined,
      { meta: 8, orcamento: 99 },
      { meta: 9, orcamento: 100 },
    ]) {
      const erro = await recusa(
        fonte.criar(
          PLANO,
          confirmacao as unknown as ReturnType<typeof confirmacaoDe>,
        ),
      );
      expect(erro.codigo).toBe("orcamento_nao_confirmado");
    }
    expect(fonte.leiturasDaFonte()).toBe(0);
    expect((await recusa(fonte.ler("pr-01"))).codigo).toBe(
      "prospeccao_inexistente",
    );
  });

  it("a criada vem em previa_pronta e ler devolve o mesmo, com o plano normalizado e versao_plano", async () => {
    const { fonte, id, criada } = await criar(PLANO);
    expect(criada).toMatchObject({
      estado: "previa_pronta",
      duplicada_de: null,
      modo_selecao: null,
      total_selecionados: null,
      selecionada_em: null,
      total: 8,
      total_ambiguos: 2,
    });
    expect(criada.plano).toEqual({ ...PLANO, versao_plano: 1 });
    expect(await fonte.ler(id)).toEqual(criada);
  });

  it("duplicar exige a confirmação contra o plano congelado, lê a fonte de novo e liga à original", async () => {
    const { fonte, id, sha } = await criar(PLANO);
    expect(fonte.leiturasDaFonte()).toBe(1);
    for (const confirmacao of [
      { meta: 8, orcamento: 99 },
      { meta: 7, orcamento: 100 },
    ])
      expect((await recusa(fonte.duplicar(id, confirmacao))).codigo).toBe(
        "orcamento_nao_confirmado",
      );
    expect(fonte.leiturasDaFonte()).toBe(1);
    const copia = await fonte.duplicar(id, confirmacaoDe(PLANO));
    expect(fonte.leiturasDaFonte()).toBe(2);
    expect(copia.prospecting_run_id).not.toBe(id);
    expect(copia).toMatchObject({
      duplicada_de: id,
      plano_sha256: sha,
      estado: "previa_pronta",
    });
    expect((await fonte.ler(id)).duplicada_de).toBeNull();
  });
});

describe("seleção", () => {
  async function pronto() {
    const base = await criar(PLANO);
    const previa = await base.fonte.lerPrevia(base.id, { tamanho: 100 });
    const ids = previa.itens.map((i) => i.identidade);
    return { ...base, ids, ambiguo: previa.ambiguos[0].identidade };
  }

  it("manual: só candidatos da prévia; ambíguo, desconhecido, repetido e vazio são recusados sem repetir a identidade", async () => {
    const { fonte, id, ids, ambiguo } = await pronto();
    for (const ruim of [
      [ambiguo],
      ["cnpj:00000000000000"],
      [ids[0], ids[0]],
      [],
    ]) {
      const erro = await recusa(
        fonte.selecionar(id, { modo: "manual", identidades: ruim }),
      );
      expect(erro.codigo).toBe("selecao_invalida");
      for (const identidade of ruim)
        expect(erro.message).not.toContain(identidade);
    }
    expect((await fonte.ler(id)).estado).toBe("previa_pronta");
    expect(fonte.execucoesCriadas()).toEqual([]);
  });

  it("automática não leva identidades e modo desconhecido é recusado", async () => {
    const { fonte, id, ids } = await pronto();
    const solto = { modo: "automatica", identidades: ids } as never;
    expect((await recusa(fonte.selecionar(id, solto))).codigo).toBe(
      "selecao_invalida",
    );
    const outro = { modo: "sorteio" } as never;
    expect((await recusa(fonte.selecionar(id, outro))).codigo).toBe(
      "selecao_invalida",
    );
  });

  it("manual e automática passam pela mesma operação e criam uma execução na fila por escolhido", async () => {
    const { fonte, id, ids } = await pronto();
    const manual = await fonte.selecionar(id, {
      modo: "manual",
      identidades: ids.slice(0, 2),
    });
    expect(manual).toMatchObject({
      prospecting_run_id: id,
      modo: "manual",
      identidades: ids.slice(0, 2),
      criada: true,
    });
    expect(manual.execucoes.map((e) => e.identidade)).toEqual(ids.slice(0, 2));
    const outra = await criar(PLANO);
    const automatica = await outra.fonte.selecionar(outra.id, {
      modo: "automatica",
    });
    expect(automatica).toMatchObject({ modo: "automatica", criada: true });
    expect(automatica.identidades).toHaveLength(8);
    expect(automatica.execucoes).toHaveLength(8);
  });

  it("depois da seleção o estado é selecionada, com modo, total e data, e a prévia marca os escolhidos (L-072)", async () => {
    const { fonte, id, ids } = await pronto();
    const antes = await fonte.lerPrevia(id, { tamanho: 100 });
    const feita = await fonte.selecionar(id, {
      modo: "manual",
      identidades: ids.slice(0, 3),
    });
    const lida = await fonte.ler(id);
    expect(lida).toMatchObject({
      estado: "selecionada",
      modo_selecao: "manual",
      total_selecionados: 3,
    });
    expect(lida.selecionada_em).not.toBeNull();
    const depois = await fonte.lerPrevia(id, { tamanho: 100 });
    expect(depois.estado).toBe("selecionada");
    expect(
      depois.itens.filter((i) => i.selecionado).map((i) => i.identidade),
    ).toEqual(ids.slice(0, 3));
    for (const i of depois.itens)
      expect(i.investigation_run_id).toBe(
        feita.execucoes.find((e) => e.identidade === i.identidade)
          ?.investigation_run_id ?? null,
      );
    // O resto da prévia (total, contagens, ambíguos) não muda com a seleção.
    expect({ ...depois, estado: "", itens: [] }).toEqual({
      ...antes,
      estado: "",
      itens: [],
    });
    expect(depois.ambiguos.some((i) => i.selecionado)).toBe(false);
  });

  it("repetir a mesma seleção devolve a mesma resposta com criada: false e não cria nada", async () => {
    const { fonte, id, ids } = await pronto();
    const pedido = { modo: "manual", identidades: ids.slice(0, 2) } as const;
    const primeira = await fonte.selecionar(id, pedido);
    const execucoes = fonte.execucoesCriadas();
    const outra = await fonte.selecionar(id, {
      modo: "manual",
      identidades: [...pedido.identidades].reverse(),
    });
    expect(outra).toEqual({ ...primeira, criada: false });
    expect(fonte.execucoesCriadas()).toEqual(execucoes);
  });

  it("uma seleção diferente da feita é selecao_ja_feita e não muda nada", async () => {
    const { fonte, id, ids } = await pronto();
    await fonte.selecionar(id, {
      modo: "manual",
      identidades: ids.slice(0, 2),
    });
    const execucoes = fonte.execucoesCriadas();
    const diferentes: PedidoDeSelecao[] = [
      { modo: "manual", identidades: ids.slice(0, 3) },
      { modo: "manual", identidades: [ids[2]] },
      { modo: "automatica" },
    ];
    for (const outro of diferentes)
      expect((await recusa(fonte.selecionar(id, outro))).codigo).toBe(
        "selecao_ja_feita",
      );
    expect(fonte.execucoesCriadas()).toEqual(execucoes);
    expect((await fonte.ler(id)).total_selecionados).toBe(2);
  });

  it("a seleção de uma prospecção não toca a cópia dela", async () => {
    const { fonte, id } = await pronto();
    const copia = await fonte.duplicar(id, confirmacaoDe(PLANO));
    await fonte.selecionar(id, { modo: "automatica" });
    expect((await fonte.ler(copia.prospecting_run_id)).estado).toBe(
      "previa_pronta",
    );
  });

  it("o que a fonte devolve é cópia: alterar a resposta não muda a fonte", async () => {
    const { fonte, id } = await criar(PLANO);
    const p = await fonte.lerPrevia(id, { tamanho: 100 });
    p.itens.length = 0;
    p.avisos.push("x");
    expect((await fonte.lerPrevia(id, { tamanho: 100 })).itens).toHaveLength(8);
  });
});
