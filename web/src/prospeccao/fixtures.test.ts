import { describe, expect, it } from "vitest";
import {
  CATALOGO_PADRAO,
  cnpjSintetico,
  criarFonteDeFixtures,
  LOTE_DA_FIXTURE,
} from "./fixtures";
import { ErroFonte, type PreviaDoPlano } from "./fonte";
import { identidadeDe, type QueryPlan } from "./tipos";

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

async function criar(plano: QueryPlan, fonte = criarFonteDeFixtures()) {
  const { plano_sha256 } = await fonte.criarPlano(plano);
  return { fonte, sha: plano_sha256 };
}

async function todasAsPaginas(
  fonte: ReturnType<typeof criarFonteDeFixtures>,
  sha: string,
  tamanho: number,
): Promise<PreviaDoPlano[]> {
  const paginas: PreviaDoPlano[] = [];
  let apos: string | null = null;
  do {
    const p: PreviaDoPlano = await fonte.lerPrevia(sha, { tamanho, apos });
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
    expect(await a.fonte.lerPrevia(a.sha, { tamanho: 100 })).toEqual(
      await b.fonte.lerPrevia(b.sha, { tamanho: 100 }),
    );
  });

  it("para ao chegar na meta e a meta não é promessa: sem registros de sobra, a prévia fica abaixo dela", async () => {
    const { fonte, sha } = await criar(com({ meta: 8 }));
    const cheia = await fonte.lerPrevia(sha, { tamanho: 100 });
    expect(cheia.total).toBe(8);
    expect(cheia.contagens.lidos).toBe(10);
    const outra = await criar(com({ meta: 10_000, orcamento: 1_000_000 }));
    const parcial = await outra.fonte.lerPrevia(outra.sha, { tamanho: 100 });
    expect(parcial.total).toBeLessThan(10_000);
    expect(parcial.orcamento_esgotado).toBe(false);
  });

  it("o orçamento limita o que é lido e sinaliza que parou nele antes da meta", async () => {
    const { fonte, sha } = await criar(com({ meta: 8, orcamento: 8 }));
    const p = await fonte.lerPrevia(sha, { tamanho: 100 });
    expect(p.contagens.lidos).toBe(8);
    expect(p.orcamento_esgotado).toBe(true);
    expect(p.total).toBeLessThan(8);
  });

  it("orçamento gasto exatamente quando a meta chega não conta como esgotado", async () => {
    const { fonte, sha } = await criar(com({ meta: 8, orcamento: 10 }));
    const p = await fonte.lerPrevia(sha, { tamanho: 100 });
    expect(p.total).toBe(8);
    expect(p.orcamento_esgotado).toBe(false);
  });

  it("ambíguos vão à parte e nunca entram nos candidatos, em nenhum escopo", async () => {
    for (const escopo of ["novas", "conhecidas", "ambas"] as const) {
      const { fonte, sha } = await criar(
        com({ escopo, meta: 100, orcamento: 100 }),
      );
      const p = await fonte.lerPrevia(sha, { tamanho: 100 });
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
      const { fonte, sha } = await criar(
        com({ escopo, meta: 100, orcamento: 100 }),
      );
      const p = await fonte.lerPrevia(sha, { tamanho: 100 });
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
      const { fonte, sha } = await criar(
        com({ meta: 100, orcamento: 100, ...extra }),
      );
      const p = await fonte.lerPrevia(sha, { tamanho: 100 });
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
    const { fonte, sha } = await criar(
      com({ exclusoes: [`cnpj:${cnpjSintetico(1)}`, "osm:node:1001"] }),
    );
    const p = await fonte.lerPrevia(sha, { tamanho: 100 });
    expect(p.contagens.excluidos).toBe(1);
    expect(p.itens.map((i) => identidadeDe(i.candidato))).not.toContain(
      `cnpj:${cnpjSintetico(1)}`,
    );
  });

  it("com CNAE o OSM não é consultado e o aviso diz isso; o texto gera aviso de filtro não aplicado", async () => {
    const { fonte, sha } = await criar(
      com({
        ufs: [],
        cnaes: ["4781400"],
        texto: "loja",
        meta: 100,
        orcamento: 100,
      }),
    );
    const p = await fonte.lerPrevia(sha, { tamanho: 100 });
    expect(p.avisos).toEqual([
      "catalogo:filtro_nao_aplicado:texto",
      "catalogo:osm_nao_consultado_com_cnae",
    ]);
    expect(p.itens.every((i) => i.candidato.fonte === "rfb")).toBe(true);
  });

  it("um lote conta inteiro em lidos, mesmo que a meta feche no primeiro item dele", async () => {
    // Mesmos números do teste do descobridor em Python (L-058): lote de 2, meta 1, orçamento acima de 2.
    expect(LOTE_DA_FIXTURE).toBe(2);
    const { fonte, sha } = await criar(
      com({ meta: 1, orcamento: 10 }),
      criarFonteDeFixtures(CATALOGO_PADRAO, 2),
    );
    const p = await fonte.lerPrevia(sha, { tamanho: 100 });
    expect(p.total).toBe(1);
    expect(p.contagens.lidos).toBe(2);
    // O segundo item do lote foi lido, mas não é processado depois da meta.
    expect(p.contagens.unicos).toBe(1);
    expect(p.orcamento_esgotado).toBe(false);
    const umPorVez = await criar(
      com({ meta: 1, orcamento: 10 }),
      criarFonteDeFixtures(CATALOGO_PADRAO, 1),
    );
    const unico = await umPorVez.fonte.lerPrevia(umPorVez.sha, {
      tamanho: 100,
    });
    expect(unico.contagens.lidos).toBe(1);
  });

  it("o último lote é cortado pelo saldo do orçamento e o lote da meta não passa dele", async () => {
    const lote3 = criarFonteDeFixtures(CATALOGO_PADRAO, 3);
    const { sha } = await criar(com({ meta: 8, orcamento: 8 }), lote3);
    const p = await lote3.lerPrevia(sha, { tamanho: 100 });
    // Lotes de 3, 3 e 2: o último é só o saldo.
    expect(p.contagens.lidos).toBe(8);
    expect(p.orcamento_esgotado).toBe(true);
    const meta = await criar(com({ meta: 1, orcamento: 1 }), lote3);
    const m = await lote3.lerPrevia(meta.sha, { tamanho: 100 });
    expect(m.contagens.lidos).toBe(1);
    expect(m.orcamento_esgotado).toBe(false);
  });

  it("registro recusado pela fonte conta em lidos e em recusados, com o código", async () => {
    const { fonte, sha } = await criar(com({ meta: 100, orcamento: 100 }));
    const p = await fonte.lerPrevia(sha, { tamanho: 100 });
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
      const { fonte, sha } = await criar(com(extra));
      const {
        contagens: c,
        total,
        ambiguos,
      } = await fonte.lerPrevia(sha, { tamanho: 100 });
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
      const { fonte, sha } = await criar(PLANO);
      const paginas = await todasAsPaginas(fonte, sha, tamanho);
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
    const { proximo } = await a.fonte.lerPrevia(a.sha, { tamanho: 2 });
    expect(proximo).not.toBeNull();
    const e1 = await recusa(
      b.fonte.lerPrevia(b.sha, { tamanho: 2, apos: proximo }),
    );
    expect(e1.codigo).toBe("cursor_invalido");
    for (const apos of [
      "lixo",
      "0123456789abcdef.x",
      `${proximo?.split(".")[0]}.999`,
    ]) {
      expect(
        (await recusa(a.fonte.lerPrevia(a.sha, { tamanho: 2, apos }))).codigo,
      ).toBe("cursor_invalido");
    }
    for (const tamanho of [0, 1001, 1.5, Number.NaN])
      expect((await recusa(a.fonte.lerPrevia(a.sha, { tamanho }))).codigo).toBe(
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
    const { proximo } = await a.fonte.lerPrevia(a.sha, { tamanho: 2 });
    expect(proximo).not.toBeNull();
    await a.fonte.lerPrevia(a.sha, { tamanho: 2, apos: proximo });
    const recusado = await recusa(
      b.fonte.lerPrevia(b.sha, { tamanho: 2, apos: proximo }),
    );
    expect(recusado.codigo).toBe("cursor_invalido");
  });

  it("o aviso que vem do plano sai mesmo quando a leitura para na primeira página, por meta ou por orçamento", async () => {
    for (const parada of [
      { meta: 1, orcamento: 100 },
      { meta: 1, orcamento: 1 },
    ]) {
      const { fonte, sha } = await criar(
        com({ ufs: [], cnaes: ["4781400"], texto: "loja", ...parada }),
      );
      const p = await fonte.lerPrevia(sha, { tamanho: 1 });
      expect(p.avisos).toContain("catalogo:osm_nao_consultado_com_cnae");
      expect(p.avisos).toContain("catalogo:filtro_nao_aplicado:texto");
    }
  });

  it("plano desconhecido é recusado", async () => {
    const fonte = criarFonteDeFixtures();
    expect((await recusa(fonte.lerPrevia("x", { tamanho: 5 }))).codigo).toBe(
      "plano_desconhecido",
    );
  });

  it("criar plano recusa o que o contrato recusa", async () => {
    const fonte = criarFonteDeFixtures();
    expect((await recusa(fonte.criarPlano(com({ meta: 0 })))).codigo).toBe(
      "plano_invalido",
    );
    expect(
      (await recusa(fonte.criarPlano(com({ ufs: [], texto: "" })))).codigo,
    ).toBe("plano_invalido");
  });
});

describe("selecionar, confirmar e iniciar", () => {
  async function pronto() {
    const { fonte, sha } = await criar(PLANO);
    const previa = await fonte.lerPrevia(sha, { tamanho: 100 });
    const ids = previa.itens.map((i) => identidadeDe(i.candidato));
    const ambiguo = identidadeDe(previa.ambiguos[0].candidato);
    const confirmacao = await fonte.confirmarOrcamento(sha, PLANO.orcamento);
    return { fonte, sha, ids, ambiguo, confirmacao };
  }

  it("seleciona só candidatos da prévia; ambíguo, desconhecido, repetido e vazio são recusados", async () => {
    const { fonte, sha, ids, ambiguo } = await pronto();
    expect((await fonte.selecionar(sha, ids.slice(0, 2))).identidades).toEqual(
      ids.slice(0, 2),
    );
    for (const ruim of [
      [ambiguo],
      ["cnpj:00000000000000"],
      [ids[0], ids[0]],
      [],
    ])
      expect((await recusa(fonte.selecionar(sha, ruim))).codigo).toBe(
        "selecao_invalida",
      );
    expect((await recusa(fonte.selecionar(sha, [ambiguo]))).message).toContain(
      "ambíguo",
    );
  });

  it("confirmar exige o orçamento do plano", async () => {
    const { fonte, sha } = await criar(PLANO);
    expect((await recusa(fonte.confirmarOrcamento(sha, 99))).codigo).toBe(
      "orcamento_nao_confirmado",
    );
    expect(await fonte.confirmarOrcamento(sha, 100)).toEqual({
      plano_sha256: sha,
      meta: 8,
      orcamento: 100,
    });
  });

  it("iniciar sem confirmar, com confirmação de outro plano ou adulterada é recusado e nada começa", async () => {
    const { fonte, sha } = await criar(PLANO);
    const falsa = { plano_sha256: sha, meta: 8, orcamento: 100 };
    const semConfirmar = await recusa(
      fonte.iniciar({
        plano_sha256: sha,
        confirmacao: falsa,
        selecao: { modo: "automatica" },
      }),
    );
    expect(semConfirmar.codigo).toBe("orcamento_nao_confirmado");
    const { confirmacao } = await pronto();
    for (const adulterada of [
      { ...falsa, orcamento: 1_000_000 },
      { ...falsa, plano_sha256: "outro" },
      { ...falsa, meta: 9 },
    ])
      await recusa(
        fonte.iniciar({
          plano_sha256: sha,
          confirmacao: adulterada,
          selecao: { modo: "automatica" },
        }),
      );
    expect(fonte.iniciadas()).toEqual([]);
    expect(confirmacao.orcamento).toBe(100);
  });

  it("iniciar manual valida a seleção de novo e automático não leva seleção", async () => {
    const { fonte, sha, ids, ambiguo, confirmacao } = await pronto();
    const manual = (identidades: string[]) =>
      fonte.iniciar({
        plano_sha256: sha,
        confirmacao,
        selecao: { modo: "manual", identidades },
      });
    expect((await recusa(manual([ambiguo]))).codigo).toBe("selecao_invalida");
    expect(fonte.iniciadas()).toEqual([]);
    const a = await manual(ids.slice(0, 2));
    const b = await fonte.iniciar({
      plano_sha256: sha,
      confirmacao,
      selecao: { modo: "automatica" },
    });
    expect([a.prospecting_run_id, b.prospecting_run_id]).toEqual([
      "pr-01",
      "pr-02",
    ]);
    expect(fonte.iniciadas()).toEqual([a, b]);
  });

  it("depois de iniciar, a prévia continua a mesma (a transição não corrompe a leitura)", async () => {
    const { fonte, sha, confirmacao } = await pronto();
    const antes = await fonte.lerPrevia(sha, { tamanho: 100 });
    await fonte.iniciar({
      plano_sha256: sha,
      confirmacao,
      selecao: { modo: "automatica" },
    });
    const depois = await fonte.lerPrevia(sha, { tamanho: 100 });
    expect(depois).toEqual(antes);
    expect(depois.total).toBe(PLANO.meta);
    expect(depois.contagens.lidos).toBeLessThanOrEqual(PLANO.orcamento);
    expect(depois.itens.some((i) => i.resolucao.situacao === "ambigua")).toBe(
      false,
    );
  });

  it("o que a fonte devolve é cópia: alterar a resposta não muda a fonte", async () => {
    const { fonte, sha } = await criar(PLANO);
    const p = await fonte.lerPrevia(sha, { tamanho: 100 });
    p.itens.length = 0;
    p.avisos.push("x");
    expect((await fonte.lerPrevia(sha, { tamanho: 100 })).itens).toHaveLength(
      8,
    );
  });
});
