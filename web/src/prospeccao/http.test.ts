import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { CODIGOS_DO_SERVIDOR, type CodigoDoServidor, MENSAGENS } from "./erros";
import { ErroFonte } from "./fonte";
import { criarFonteHttp } from "./http";
import type { QueryPlan } from "./tipos";
import {
  CAMPOS_DA_EXECUCAO,
  CAMPOS_DA_PAGINA,
  CAMPOS_DA_PROSPECCAO,
  CAMPOS_DA_SELECAO,
  CAMPOS_DO_ITEM,
  CAMPOS_DO_PEDIDO_DE_CRIACAO,
  CAMPOS_DO_PEDIDO_DE_DUPLICACAO,
  CAMPOS_DO_PEDIDO_DE_SELECAO,
  type PaginaDaPrevia,
  type Prospeccao,
  type ResultadoDaSelecao,
} from "./tiposApi";

const raiz = (...partes: string[]) => resolve("..", ...partes);
interface Operacao {
  parameters?: { in: string; name: string }[];
  requestBody?: { content: Record<string, { schema: unknown }> };
  responses: Record<string, { content?: Record<string, { schema: unknown }> }>;
}
interface Esquema {
  properties?: Record<string, unknown>;
  required?: string[];
}
const openapi = JSON.parse(
  readFileSync(raiz("docs", "api", "openapi.json"), "utf8"),
) as {
  paths: Record<string, Record<string, Operacao>>;
  components: { schemas: Record<string, Esquema> };
};
const esquema = (nome: string) => openapi.components.schemas[nome];
const chaves = (nome: string) => Object.keys(esquema(nome).properties ?? {});
const doc = readFileSync(raiz("docs", "engenharia", "prospeccao.md"), "utf8");

const PLANO: QueryPlan = {
  texto: "",
  ufs: ["RJ"],
  municipios: [],
  cnaes: [],
  tipos_negocio: [],
  icp: null,
  oferta: null,
  meta: 10,
  orcamento: 100,
  escopo: "ambas",
  exclusoes: [],
};
const CONFIRMACAO = { meta: 10, orcamento: 100 };
const ID = "81d8d7a281664511b63999bc3ce68e14";
const ENTRADA = "ENTRADA-QUE-NAO-PODE-VOLTAR-123";

const CONTAGENS = {
  lidos: 6,
  unicos: 6,
  duplicados: 0,
  excluidos: 0,
  fora_do_escopo: 0,
  recusados: 0,
};
const PROSPECCAO: Prospeccao = {
  prospecting_run_id: ID,
  estado: "previa_pronta",
  plano_sha256: "a".repeat(64),
  plano: { ...PLANO, versao_plano: 1 },
  duplicada_de: null,
  versoes: [{ adaptador: "catalogo", versao: "000001-teste" }],
  contagens: CONTAGENS,
  recusas: [],
  avisos: [],
  orcamento_esgotado: false,
  total: 5,
  total_ambiguos: 1,
  modo_selecao: null,
  total_selecionados: null,
  criada_em: "2026-12-20T08:30:23.272+00:00",
  selecionada_em: null,
};
const PAGINA: PaginaDaPrevia = {
  prospecting_run_id: ID,
  plano_sha256: PROSPECCAO.plano_sha256,
  estado: "previa_pronta",
  itens: [],
  proximo: "cursor-opaco",
  total: 5,
  ambiguos: [],
  total_ambiguos: 1,
  contagens: CONTAGENS,
  recusas: [],
  avisos: [],
  orcamento_esgotado: false,
  versoes: PROSPECCAO.versoes,
};
const SELECAO: ResultadoDaSelecao = {
  prospecting_run_id: ID,
  plano_sha256: PROSPECCAO.plano_sha256,
  modo: "automatica",
  identidades: ["cnpj:90000001000129"],
  execucoes: [
    { identidade: "cnpj:90000001000129", investigation_run_id: "ir-1" },
  ],
  criada: true,
};

interface Chamada {
  url: string;
  metodo: string;
  cabecalhos: Record<string, string>;
  corpo: unknown;
}

/** Um `fetch` falso que registra cada chamada e responde o que o teste mandar. */
function servidor(
  respostas: (Response | Error)[] | ((c: Chamada) => Response),
) {
  const chamadas: Chamada[] = [];
  const fila = Array.isArray(respostas) ? [...respostas] : null;
  const buscar = async (url: string, init?: RequestInit) => {
    const chamada: Chamada = {
      url,
      metodo: init?.method ?? "GET",
      cabecalhos: Object.fromEntries(new Headers(init?.headers).entries()),
      corpo:
        typeof init?.body === "string" ? JSON.parse(init.body) : init?.body,
    };
    chamadas.push(chamada);
    if (fila) {
      const proxima = fila.shift();
      if (!proxima) throw new Error("chamada sem resposta combinada");
      if (proxima instanceof Error) throw proxima;
      return proxima;
    }
    return (respostas as (c: Chamada) => Response)(chamada);
  };
  return { fonte: criarFonteHttp(buscar), chamadas };
}
const json = (corpo: unknown, status = 200) =>
  new Response(JSON.stringify(corpo), {
    status,
    headers: { "Content-Type": "application/json" },
  });
const erroDoServidor = (codigo: string, status: number) =>
  json(
    { detail: { codigo, mensagem: `MENSAGEM-DO-SERVIDOR ${ENTRADA}` } },
    status,
  );

async function recusa(promessa: Promise<unknown>): Promise<ErroFonte> {
  try {
    await promessa;
  } catch (e) {
    if (e instanceof ErroFonte) return e;
    throw e;
  }
  throw new Error("deveria ter recusado");
}

/** `/api/listas/de-prospeccao` é rota das listas: o corpo de erro dela é o das listas. */
const rotaDeProspeccao = (caminho: string): boolean =>
  caminho.includes("prospec") && !caminho.startsWith("/api/listas/");

describe("os tipos conferem com docs/api/openapi.json", () => {
  const respostas: [string, string[]][] = [
    ["ProspeccaoResposta", CAMPOS_DA_PROSPECCAO],
    ["ItemDaPreviaResposta", CAMPOS_DO_ITEM],
    ["PaginaDaPreviaResposta", CAMPOS_DA_PAGINA],
    ["ExecucaoCriada", CAMPOS_DA_EXECUCAO],
    ["SelecaoResposta", CAMPOS_DA_SELECAO],
  ];
  it.each(respostas)(
    "%s: os campos do tipo são os do esquema, todos obrigatórios",
    (nome, campos) => {
      expect([...campos].sort()).toEqual([...chaves(nome)].sort());
      expect([...(esquema(nome).required ?? [])].sort()).toEqual(
        [...campos].sort(),
      );
    },
  );

  const pedidos: [string, string[]][] = [
    ["PedidoDeCriacao", CAMPOS_DO_PEDIDO_DE_CRIACAO],
    ["PedidoDeSelecao", CAMPOS_DO_PEDIDO_DE_SELECAO],
    ["PedidoDeDuplicacao", CAMPOS_DO_PEDIDO_DE_DUPLICACAO],
  ];
  it.each(pedidos)(
    "%s: os campos do pedido são os do esquema",
    (nome, campos) => {
      expect([...campos].sort()).toEqual([...chaves(nome)].sort());
    },
  );

  it("os valores de exemplo do teste têm exatamente os campos dos esquemas", () => {
    expect(Object.keys(PROSPECCAO).sort()).toEqual(
      [...chaves("ProspeccaoResposta")].sort(),
    );
    expect(Object.keys(PAGINA).sort()).toEqual(
      [...chaves("PaginaDaPreviaResposta")].sort(),
    );
    expect(Object.keys(SELECAO).sort()).toEqual(
      [...chaves("SelecaoResposta")].sort(),
    );
  });

  it("cada rota que a fonte chama existe, com o método, os parâmetros e os códigos esperados", () => {
    const rotas: [string, string, string[], string[]][] = [
      ["/api/prospeccoes", "post", ["201"], []],
      ["/api/prospeccoes/{prospecting_run_id}", "get", ["200"], []],
      [
        "/api/prospeccoes/{prospecting_run_id}/previa",
        "get",
        ["200"],
        ["tamanho", "apos"],
      ],
      [
        "/api/prospeccoes/{prospecting_run_id}/selecao",
        "post",
        ["200", "201"],
        [],
      ],
      ["/api/prospeccoes/{prospecting_run_id}/duplicar", "post", ["201"], []],
      [
        "/api/prospeccoes/{prospecting_run_id}/investigacao",
        "get",
        ["200"],
        [],
      ],
      [
        "/api/prospeccoes/{prospecting_run_id}/investigacao",
        "post",
        ["200", "201"],
        [],
      ],
      [
        "/api/prospeccoes/{prospecting_run_id}/atualizacao",
        "post",
        ["200", "201"],
        [],
      ],
      [
        "/api/prospeccoes/{prospecting_run_id}/investigacoes",
        "get",
        ["200"],
        ["depois", "limite"],
      ],
      [
        "/api/prospeccoes/{prospecting_run_id}/reanalise",
        "post",
        ["200", "201"],
        [],
      ],
    ];
    const caminhos = Object.keys(openapi.paths).filter(rotaDeProspeccao);
    expect(new Set(caminhos)).toEqual(
      new Set(rotas.map(([caminho]) => caminho)),
    );
    const pares = caminhos.flatMap((caminho) =>
      Object.keys(openapi.paths[caminho]).map(
        (metodo) => `${metodo} ${caminho}`,
      ),
    );
    expect(pares.sort()).toEqual(
      rotas.map(([caminho, metodo]) => `${metodo} ${caminho}`).sort(),
    );
    for (const [caminho, metodo, sucessos, consulta] of rotas) {
      const operacao = openapi.paths[caminho]?.[metodo];
      expect(operacao, `${metodo} ${caminho}`).toBeDefined();
      const codigos = Object.keys(operacao.responses).filter((s) =>
        s.startsWith("2"),
      );
      expect(codigos.sort(), `${metodo} ${caminho}`).toEqual(sucessos);
      const noQuery = (operacao.parameters ?? [])
        .filter((p) => p.in === "query")
        .map((p) => p.name);
      expect(noQuery).toEqual(consulta);
    }
  });

  /** Os status de erro (4xx e 5xx) declarados nas rotas de prospecção, com o que cada um devolve. */
  function errosDeclarados(): [string, string][] {
    return Object.entries(openapi.paths)
      .filter(([caminho]) => rotaDeProspeccao(caminho))
      .flatMap(([, operacoes]) => Object.values(operacoes))
      .flatMap((operacao) => Object.entries(operacao.responses))
      .filter(([status]) => Number(status) >= 400)
      .map(([status, resposta]) => [status, JSON.stringify(resposta.content)]);
  }

  it("todo status de erro das rotas devolve o corpo ErroDeProspeccao e cobre os códigos do contrato", () => {
    const declarados = errosDeclarados();
    for (const [, corpo] of declarados)
      expect(corpo).toContain("#/components/schemas/ErroDeProspeccao");
    const status = new Set(declarados.map(([s]) => s));
    for (const doCodigo of Object.values(CODIGOS_DO_SERVIDOR))
      expect(status).toContain(String(doCodigo));
  });

  it("os códigos e os status da tabela de erros do documento são os da fonte", () => {
    const linhas = doc
      .split("### Erros")[1]
      .split("### ")[0]
      .split("\n")
      .map((l) => /^\| `([^`]+)` \| (\d+) \|/.exec(l))
      .flatMap((m) => (m ? [[m[1], Number(m[2])]] : []));
    expect(Object.fromEntries(linhas)).toEqual(CODIGOS_DO_SERVIDOR);
  });
});

describe("cada rota é chamada com o método, o caminho e o corpo do contrato", () => {
  it("criar: POST /api/prospeccoes com o plano e a confirmação do orçamento, e nada mais", async () => {
    const { fonte, chamadas } = servidor([json(PROSPECCAO, 201)]);
    expect(await fonte.criar(PLANO, CONFIRMACAO)).toEqual(PROSPECCAO);
    expect(chamadas).toEqual([
      {
        url: "/api/prospeccoes",
        metodo: "POST",
        cabecalhos: { "content-type": "application/json" },
        corpo: { plano: PLANO, confirmacao_orcamento: CONFIRMACAO },
      },
    ]);
    expect(Object.keys(chamadas[0].corpo as object).sort()).toEqual(
      [...chaves("PedidoDeCriacao")].sort(),
    );
  });

  it("ler: GET /api/prospeccoes/{id}, sem corpo", async () => {
    const { fonte, chamadas } = servidor([json(PROSPECCAO)]);
    expect(await fonte.ler(ID)).toEqual(PROSPECCAO);
    expect(chamadas).toEqual([
      {
        url: `/api/prospeccoes/${ID}`,
        metodo: "GET",
        cabecalhos: {},
        corpo: undefined,
      },
    ]);
  });

  it("o id vai codificado no caminho", async () => {
    const { fonte, chamadas } = servidor([json(PROSPECCAO)]);
    await fonte.ler("a/b?c#d");
    expect(chamadas[0].url).toBe("/api/prospeccoes/a%2Fb%3Fc%23d");
  });

  it("prévia: GET com tamanho e, só depois da primeira página, o cursor opaco como veio", async () => {
    const { fonte, chamadas } = servidor([json(PAGINA), json(PAGINA)]);
    await fonte.lerPrevia(ID, { tamanho: 5 });
    await fonte.lerPrevia(ID, { tamanho: 5, apos: "4c93+e4/b9=.2" });
    expect(chamadas.map((c) => [c.metodo, c.url, c.corpo])).toEqual([
      ["GET", `/api/prospeccoes/${ID}/previa?tamanho=5`, undefined],
      [
        "GET",
        `/api/prospeccoes/${ID}/previa?tamanho=5&apos=4c93%2Be4%2Fb9%3D.2`,
        undefined,
      ],
    ]);
    const apos = new URL(chamadas[1].url, "http://x").searchParams.get("apos");
    expect(apos).toBe("4c93+e4/b9=.2");
  });

  it("seleção: POST /selecao com o modo; a manual leva as identidades e a automática não", async () => {
    const { fonte, chamadas } = servidor([
      json(SELECAO, 201),
      json({ ...SELECAO, modo: "manual" }, 201),
    ]);
    await fonte.selecionar(ID, { modo: "automatica" });
    await fonte.selecionar(ID, {
      modo: "manual",
      identidades: ["cnpj:90000001000129"],
    });
    expect(chamadas.map((c) => [c.metodo, c.url, c.corpo])).toEqual([
      ["POST", `/api/prospeccoes/${ID}/selecao`, { modo: "automatica" }],
      [
        "POST",
        `/api/prospeccoes/${ID}/selecao`,
        { modo: "manual", identidades: ["cnpj:90000001000129"] },
      ],
    ]);
  });

  it("seleção repetida (200, criada: false) é sucesso e passa o aviso adiante", async () => {
    const { fonte } = servidor([
      json({ ...SELECAO, criada: false }, 200),
      json(SELECAO, 201),
    ]);
    expect((await fonte.selecionar(ID, { modo: "automatica" })).criada).toBe(
      false,
    );
    expect((await fonte.selecionar(ID, { modo: "automatica" })).criada).toBe(
      true,
    );
  });

  it("duplicar: POST /duplicar com a confirmação do orçamento", async () => {
    const { fonte, chamadas } = servidor([json(PROSPECCAO, 201)]);
    await fonte.duplicar(ID, CONFIRMACAO);
    expect(chamadas).toEqual([
      {
        url: `/api/prospeccoes/${ID}/duplicar`,
        metodo: "POST",
        cabecalhos: { "content-type": "application/json" },
        corpo: { confirmacao_orcamento: CONFIRMACAO },
      },
    ]);
  });
});

describe("prévia por cursor opaco", () => {
  it("duas páginas: a segunda pede o proximo da primeira e a última não tem proximo", async () => {
    const paginas = [
      { ...PAGINA, proximo: "cursor-da-pagina-2" },
      { ...PAGINA, proximo: null },
    ];
    const { fonte, chamadas } = servidor((c) =>
      json(c.url.includes("apos=") ? paginas[1] : paginas[0]),
    );
    const primeira = await fonte.lerPrevia(ID, { tamanho: 2 });
    expect(primeira.proximo).toBe("cursor-da-pagina-2");
    const segunda = await fonte.lerPrevia(ID, {
      tamanho: 2,
      apos: primeira.proximo,
    });
    expect(segunda.proximo).toBeNull();
    expect(chamadas.map((c) => c.url)).toEqual([
      `/api/prospeccoes/${ID}/previa?tamanho=2`,
      `/api/prospeccoes/${ID}/previa?tamanho=2&apos=cursor-da-pagina-2`,
    ]);
  });

  it("cursor_invalido (422) vira o erro do cursor, sem repetir o cursor", async () => {
    const { fonte } = servidor([erroDoServidor("cursor_invalido", 422)]);
    const erro = await recusa(
      fonte.lerPrevia(ID, { tamanho: 2, apos: ENTRADA }),
    );
    expect(erro.codigo).toBe("cursor_invalido");
    expect(erro.message).toBe(MENSAGENS.cursor_invalido);
    expect(erro.message).not.toContain(ENTRADA);
  });
});

describe("uma mensagem fixa por código de erro, sem repetir a entrada", () => {
  const codigos = Object.entries(CODIGOS_DO_SERVIDOR) as [
    CodigoDoServidor,
    number,
  ][];

  it.each(codigos)("%s (HTTP %i)", async (codigo, status) => {
    const { fonte } = servidor([erroDoServidor(codigo, status)]);
    const erro = await recusa(
      fonte.criar({ ...PLANO, texto: ENTRADA }, CONFIRMACAO),
    );
    expect(erro.codigo).toBe(codigo);
    expect(erro.message).toBe(MENSAGENS[codigo]);
    expect(erro.message).not.toContain(ENTRADA);
    expect(erro.message).not.toContain("MENSAGEM-DO-SERVIDOR");
  });

  it("as mensagens são todas diferentes, completas e sem marca de modelo", () => {
    const textos = Object.values(MENSAGENS);
    expect(new Set(textos).size).toBe(textos.length);
    for (const t of textos) {
      expect(t.trim()).toBe(t);
      expect(t).toMatch(/\.$/);
      expect(t).not.toMatch(/undefined|\{|\}/);
    }
  });

  it("o 422 padrão do FastAPI, que repete a entrada, não vira mensagem", async () => {
    const padrao = json(
      { detail: [{ loc: ["body", "plano"], msg: "invalid", input: ENTRADA }] },
      422,
    );
    const erro = await recusa(
      servidor([padrao]).fonte.criar(PLANO, CONFIRMACAO),
    );
    expect(erro.codigo).toBe("resposta_inesperada");
    expect(erro.message).toBe(MENSAGENS.resposta_inesperada);
    expect(erro.message).not.toContain(ENTRADA);
  });

  it("código desconhecido, corpo que não é JSON e sucesso fora do contrato viram resposta inesperada", async () => {
    const casos: Response[] = [
      erroDoServidor("codigo_novo", 422),
      new Response("<html>erro</html>", { status: 500 }),
      new Response("", { status: 404 }),
      json({ detail: "texto solto" }, 409),
      json(PROSPECCAO, 202),
      new Response("não é json", { status: 201 }),
      json({ prospecting_run_id: ID }, 201),
      json([PROSPECCAO], 201),
    ];
    for (const resposta of casos) {
      const erro = await recusa(
        servidor([resposta]).fonte.criar(PLANO, CONFIRMACAO),
      );
      expect(erro.codigo).toBe("resposta_inesperada");
    }
  });

  it("sem resposta do servidor (rede) é o erro de conexão", async () => {
    const { fonte } = servidor([new TypeError(`falha em ${ENTRADA}`)]);
    const erro = await recusa(fonte.criar(PLANO, CONFIRMACAO));
    expect(erro.codigo).toBe("sem_resposta");
    expect(erro.message).toBe(MENSAGENS.sem_resposta);
    expect(erro.message).not.toContain(ENTRADA);
  });

  it("cada operação trata o erro da mesma forma", async () => {
    const operacoes = [
      (f: ReturnType<typeof criarFonteHttp>) => f.ler(ID),
      (f: ReturnType<typeof criarFonteHttp>) => f.lerPrevia(ID, { tamanho: 1 }),
      (f: ReturnType<typeof criarFonteHttp>) =>
        f.selecionar(ID, { modo: "automatica" }),
      (f: ReturnType<typeof criarFonteHttp>) => f.duplicar(ID, CONFIRMACAO),
    ];
    for (const operacao of operacoes) {
      const { fonte } = servidor([
        erroDoServidor("prospeccao_inexistente", 404),
      ]);
      expect((await recusa(operacao(fonte))).codigo).toBe(
        "prospeccao_inexistente",
      );
    }
  });
});
