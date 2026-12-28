// A leitura tolerante do bloco `investigacao` e as frases de cada estado e motivo (#357,
// critérios 3 e 4). A lista de códigos e de naturezas é a do contrato da #325.
import { describe, expect, it } from "vitest";
import {
  type Investigacao,
  investigacaoDaTarefa,
  lerInvestigacao,
  rotaDaEmpresa,
} from "./investigacao";
import {
  andamentoDaMeta,
  dados,
  FRASE_DESCONHECIDA,
  lugarDe,
  nomeDe,
  objetivoDe,
  PARADAS,
  situacaoDe,
} from "./investigacaoFrases";
import {
  ESTADO_DESCONHECIDO,
  ESTADOS_EXECUCAO,
  type EstadoMonitorado,
} from "./tipos";

/** A tabela de paradas do contrato: código, natureza e a frase para quem vende. */
const DO_CONTRATO = [
  ["meta_atingida", "fim_normal", /^Meta atingida/, "ok", "concluida"],
  [
    "sem_pistas",
    "fim_normal",
    /As fontes permitidas acabaram/,
    "ok",
    "concluida",
  ],
  ["orcamento", "limite", /O limite confirmado acabou/, "warn", "concluida"],
  [
    "limite_de_passos",
    "limite",
    /O limite confirmado acabou/,
    "warn",
    "concluida",
  ],
  [
    "fonte_indisponivel",
    "precisa_de_acao",
    /O site não respondeu/,
    "warn",
    "pausada",
  ],
  [
    "nome_nao_resolvido",
    "precisa_de_acao",
    /O site não respondeu/,
    "warn",
    "pausada",
  ],
  [
    "reserva_expirada",
    "precisa_de_acao",
    /O site não respondeu/,
    "warn",
    "pausada",
  ],
  [
    "lease_expirado",
    "precisa_de_acao",
    /A leitura parou no meio/,
    "warn",
    "pausada",
  ],
  [
    "site_nao_respondeu",
    "precisa_de_acao",
    /O site não respondeu/,
    "warn",
    "concluida",
  ],
  ["pausada", "pedido", /^Pausada por você/, "warn", "pausada"],
  ["cancelada", "pedido", /^Cancelada por você/, "neutral", "cancelada"],
  ["erro", "erro", /^Falha interna/, "err", "falhou"],
] as const;

const TODOS: readonly EstadoMonitorado[] = [
  ...ESTADOS_EXECUCAO,
  ESTADO_DESCONHECIDO,
];

const bloco = (extra: Record<string, unknown> = {}): Investigacao =>
  lerInvestigacao({ meta: { campos: ["cnpj"], atingida: false }, ...extra });
const comParada = (codigo: unknown, natureza: unknown = "limite") =>
  bloco({ parada: { codigo, natureza } });
const textoDe = (estado: EstadoMonitorado, i: Investigacao) => {
  const { rotulo, frase } = situacaoDe(estado, i);
  return `${rotulo.texto} ${frase}`;
};

describe("critério 3: cada motivo de parada tem a sua frase", () => {
  it("a tela conhece os códigos do contrato, e só eles", () => {
    expect(Object.keys(PARADAS).sort()).toEqual(
      DO_CONTRATO.map(([codigo]) => codigo).sort(),
    );
  });

  it.each(DO_CONTRATO)("%s", (codigo, natureza, frase, classe, estado) => {
    expect(PARADAS[codigo].natureza).toBe(natureza);
    const situacao = situacaoDe(estado, comParada(codigo, natureza));
    expect(situacao.frase).toMatch(frase);
    expect(situacao.rotulo.classe).toBe(classe);
  });

  it.each([
    ["falhou", "site_nao_respondeu", "Falha interna."],
    ["falhou", "meta_atingida", "Falha interna."],
    ["concluida", "fonte_indisponivel", "Terminou sem motivo informado."],
    ["concluida", "pausada", "Terminou sem motivo informado."],
    ["concluida", "erro", "Terminou sem motivo informado."],
    ["pausada", "site_nao_respondeu", "Pausada. Você pode retomar."],
  ] as const)("o estado %s prevalece sobre %s", (estado, codigo, frase) => {
    expect(situacaoDe(estado, comParada(codigo)).frase).toBe(frase);
  });

  it("o site fora do ar diz para tentar mais tarde; só quem está pausada pode retomar", () => {
    const frase = (estado: EstadoMonitorado, codigo: string) =>
      situacaoDe(estado, comParada(codigo, "precisa_de_acao")).frase;
    expect(frase("concluida", "site_nao_respondeu")).toBe(
      "O site não respondeu. Isto não reprova a empresa. Você pode tentar de novo mais tarde.",
    );
    for (const c of [
      "fonte_indisponivel",
      "nome_nao_resolvido",
      "reserva_expirada",
    ])
      expect(frase("pausada", c)).toBe(
        "O site não respondeu. Você pode retomar.",
      );
  });

  it.each(["gate_impeditivo", "codigo_novo", "", "toString", 7, null])(
    "código %j fora do contrato tem a frase de motivo desconhecido",
    (codigo) => {
      for (const estado of ["pausada", "concluida", "falhou"] as const)
        expect(situacaoDe(estado, comParada(codigo)).frase).toBe(
          FRASE_DESCONHECIDA,
        );
      expect(situacaoDe("concluida", comParada(codigo)).rotulo.classe).toBe(
        "neutral",
      );
    },
  );

  it("natureza nova com código conhecido usa a do código", () => {
    expect(
      situacaoDe("concluida", comParada("orcamento", "nova")).rotulo.classe,
    ).toBe("warn");
  });
});

describe("critério 3: cada estado tem a sua frase", () => {
  it("os oito estados e o desconhecido têm rótulo e frase diferentes", () => {
    const textos = TODOS.map((e) => textoDe(e, bloco()));
    expect(new Set(textos).size).toBe(ESTADOS_EXECUCAO.length + 1);
  });

  it.each([
    ["site", "Aguardando o site"],
    ["confirmacao", "Aguardando a confirmação"],
    ["meta_atingida", "Aguardando"],
    [null, "Na fila"],
    [undefined, "Na fila"],
  ])("na fila, esperando %j: %s", (aguardando, texto) => {
    expect(situacaoDe("na_fila", bloco({ aguardando })).rotulo.texto).toBe(
      texto,
    );
  });

  it("quem já saiu da fila não aparece esperando", () => {
    expect(textoDe("rodando", bloco({ aguardando: "site" }))).not.toMatch(
      /Aguardando/,
    );
  });

  it("sem o motivo, o fim diz que ele não veio", () => {
    expect(situacaoDe("concluida", bloco()).frase).toBe(
      "Terminou sem motivo informado.",
    );
    expect(situacaoDe("pausada", bloco()).frase).toBe(
      "Pausada. Você pode retomar.",
    );
  });

  it("cancelada depois de pausada não sugere retomar; código novo continua desconhecido", () => {
    for (const codigo of ["pausada", "fonte_indisponivel", "cancelada"])
      expect(situacaoDe("cancelada", comParada(codigo)).frase).toBe(
        "Cancelada por você.",
      );
    expect(situacaoDe("cancelada", comParada("codigo_novo")).frase).toBe(
      FRASE_DESCONHECIDA,
    );
  });

  it("nenhum texto diz 'reprovado' nem mostra um código", () => {
    const codigos = [...Object.keys(PARADAS), "gate_impeditivo", "codigo_novo"];
    for (const estado of TODOS)
      for (const codigo of codigos)
        for (const aguardando of ["site", "confirmacao", "outra", null]) {
          const i = bloco({ aguardando, parada: { codigo, natureza: "erro" } });
          const texto = `${textoDe(estado, i)} ${andamentoDaMeta(estado, i)}`;
          expect(texto).not.toMatch(/reprovad/i);
          expect(texto).not.toMatch(/_/);
        }
  });
});

describe("critério 4: a leitura não falha", () => {
  it.each([undefined, null, 3, "texto", [], {}])(
    "%j vira um bloco vazio",
    (v) => {
      expect(lerInvestigacao(v)).toEqual({
        candidato: {
          identidade: null,
          nome: null,
          uf: null,
          municipio: null,
        },
        aguardando: null,
        meta: { campos: [], atingida: undefined },
        orcamento: null,
        parada: null,
        analise: null,
      });
    },
  );

  it("número fora do formato fica como não informado, sem virar zero", () => {
    const { orcamento } = lerInvestigacao({
      orcamento: {
        acoes: { limite: 10, gasto: -1, gasto_desta: "2", restante: 1.5 },
        bytes: null,
        fechado: "sim",
      },
    });
    expect(orcamento?.acoes).toEqual({
      limite: 10,
      gasto: null,
      gasto_desta: null,
      reservado: null,
      restante: null,
    });
    expect(orcamento?.bytes.limite).toBeNull();
    expect(orcamento?.tokens.gasto).toBeNull();
    expect(orcamento?.fechado).toBeNull();
  });

  it("o bloco completo do contrato é lido inteiro", () => {
    const uso = {
      limite: 80,
      gasto: 12,
      gasto_desta: 1,
      reservado: 1,
      restante: 67,
    };
    const completo = {
      candidato: {
        identidade: "osm:node-1",
        nome: "Empresa Exemplo",
        uf: "RJ",
        municipio: "Alfa",
      },
      aguardando: "site",
      meta: { campos: ["cnpj"], atingida: false },
      orcamento: { acoes: uso, bytes: uso, tokens: uso, fechado: true },
      parada: { codigo: "sem_pistas", natureza: "fim_normal" },
      analise: null,
    };
    expect(
      lerInvestigacao({
        ...completo,
        orcamento: { ...completo.orcamento, ms: null, campo_novo: 1 },
      }),
    ).toEqual(completo);
  });

  it("só uma investigação tem o bloco", () => {
    expect(investigacaoDaTarefa({ tipo: "lote" })).toBeNull();
    expect(investigacaoDaTarefa(null)).toBeNull();
    expect(investigacaoDaTarefa({ tipo: "investigacao" })).not.toBeNull();
    expect(investigacaoDaTarefa({ investigacao: {} })).not.toBeNull();
  });
});

describe("textos que faltam ou mudam de unidade", () => {
  it("meta", () => {
    expect(objetivoDe(bloco())).toMatch(/CNPJ/);
    expect(objetivoDe(bloco({ meta: { campos: ["campo_novo"] } }))).toBe(
      "Um dado que esta tela não reconhece",
    );
    expect(objetivoDe(bloco({ meta: {} }))).toBe("Não informado");
    const com = (atingida: unknown) => bloco({ meta: { atingida } });
    expect(andamentoDaMeta("na_fila", com(null))).toBe("Ainda não começou");
    expect(andamentoDaMeta("rodando", com(false))).toBe("Ainda não atingida");
    expect(andamentoDaMeta("concluida", com(false))).toBe("Não atingida");
    expect(andamentoDaMeta("concluida", com(true))).toBe("Atingida");
    expect(andamentoDaMeta("concluida", com("sim"))).toBe("Não informado");
  });

  it("nome, lugar e dados", () => {
    expect(nomeDe(null)).toBe("Empresa sem nome");
    expect(lugarDe(null, null)).toBe("Lugar não informado");
    expect(lugarDe(null, "RJ")).toBe("RJ");
    expect(
      [0, 512, 1024 * 1024 - 1, 1024 * 1024, 1.5 * 1024 * 1024].map(dados),
    ).toEqual(["0 MB", "0,5 KB", "1.024 KB", "1 MB", "1,5 MB"]);
  });

  it("o endereço escapa os ids", () => {
    expect(rotaDaEmpresa("a/b", "c?d")).toBe(
      "/prospectar/a%2Fb/investigacao/c%3Fd",
    );
  });
});
