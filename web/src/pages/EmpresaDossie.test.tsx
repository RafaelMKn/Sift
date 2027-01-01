import { afterEach, describe, expect, it, vi } from "vitest";
import type {
  Afirmacao,
  Dossie,
  InvestigacaoDoDossie,
} from "../empresas/dossie";
import { DOSSIE_VAZIO, detalhe, json, recusa, servir } from "../test/empresas";
import { renderComRota, screen, userEvent, within } from "../test/render";
import Empresa from "./Empresa";

afterEach(() => vi.unstubAllGlobals());

const QUANDO = "2026-12-20T10:00:00+00:00";
const MARCADO =
  'Hipótese: <img src="https://imagem.example/x.png"> [ver](https://link.example) R$ 1.200,50 não é?';

const evidencia = (id: string, restrita = false) => ({
  evidence_id: id,
  trecho: restrita ? null : `Trecho ${id}`,
  endereco: restrita ? null : `https://fonte.example/${id}`,
  coletada_em: QUANDO,
  restrita,
  sustenta: true,
  substituida: false,
  contato_bloqueado: false,
});

const afirmacao = (
  estado: string,
  mudancas: Partial<Afirmacao> = {},
): Afirmacao => ({
  claim_id: estado,
  establishment_id: null,
  campo: `campo_${estado}`,
  grupo: "outros",
  estado,
  natureza: "fato",
  valor: estado === "restrito" ? null : `Valor ${estado}`,
  corrigido: false,
  contato_bloqueado: false,
  evidencias:
    estado === "desconhecido" ? [] : [evidencia(estado, estado === "restrito")],
  ...mudancas,
});

const DOSSIE: Dossie = {
  edicao_habilitada: false,
  afirmacoes: [
    "observado",
    "desconhecido",
    "restrito",
    "conflitante",
    "desatualizado",
  ].map((e) => afirmacao(e)),
  ofertas: [
    {
      oferta_id: "oferta-exemplo",
      nome: "Oferta Exemplo",
      establishment_id: null,
      analises: [
        {
          oportunidade_id: "op/1",
          criada_em: QUANDO,
          estado: "pendente",
          motivos: ["fit_nulo"],
          fit_estado: "sem_dados",
          fit_nota: null,
          fit_evidencias: [],
          fit_criterios: [],
          condicoes: [],
          contraindicacoes: [],
          briefing: {
            versao: 1,
            criado_em: QUANDO,
            fatos: [
              {
                claim_id: "observado",
                campo: "campo_observado",
                valor: "Valor observado",
                contraindica: false,
                corrigido_depois: false,
                contato_bloqueado: false,
              },
            ],
            hipoteses: [MARCADO],
            perguntas: ["Qual <b>canal</b>?"],
            edicoes: [],
          },
        },
      ],
    },
  ],
  linha_do_tempo: [
    {
      investigacao: 1,
      quando: QUANDO,
      evento: "execucao_concluida",
      motivo: null,
    },
  ],
  investigacoes: [
    {
      numero: 1,
      investigation_run_id: "investigacao-exemplo",
      original_id: "investigacao-exemplo",
      prospecting_run_id: "prospeccao-exemplo",
      tipo: "prospeccao",
      estado: "concluida",
      data: QUANDO,
      descartes: [
        { decisao: "descartada", codigo: "motivo_exemplo", quantidade: 1 },
      ],
    },
  ],
  investigacoes_total: 1,
  gates: [],
  cobertura: [],
};

const ORCAMENTO = {
  candidatos: 4,
  sugestao: { acoes: 40, bytes: 8_388_608, tokens: 4000 },
  ia_com_limite: true,
  confirmado: null,
  leitura_ativa: true,
};

function abrir(
  dossie: (pedido: RequestInit) => Response | Promise<Response> = () =>
    json(DOSSIE),
) {
  // Além da empresa, a tela lê o limite da prospecção para saber se a leitura
  // de sites está ligada (issue 492).
  servir(
    (url) =>
      url.pathname.startsWith("/api/prospeccoes/")
        ? json(ORCAMENTO)
        : json(detalhe("a", "Exemplo")),
    dossie,
  );
  return renderComRota(<Empresa />, {
    rota: "/empresas/a",
    caminho: "/empresas/:id",
  });
}

// O bloco "Gates" é o que mais demora para aparecer numa máquina carregada.
const regiao = async (name: string) => {
  const espera = name === "Gates" ? { timeout: 5000 } : undefined;
  return within(await screen.findByRole("region", { name }, espera));
};

describe("dossiê", () => {
  it("diz cada estado com um texto próprio e não mostra o valor restrito", async () => {
    abrir();
    const r = await regiao("Afirmações por rubrica");
    for (const frase of [
      "Nenhuma evidência sustenta esta afirmação.",
      "O valor fica oculto porque a fonte é restrita ou para proteger dados pessoais.",
      "As fontes dizem coisas diferentes: confira antes de usar.",
      "A coleta passou do prazo de validade.",
    ])
      expect(r.getByText(frase)).toBeInTheDocument();
    expect(r.queryByText("Valor restrito")).not.toBeInTheDocument();
    expect(r.queryByText("Trecho restrito")).not.toBeInTheDocument();
  });

  it("marca a prova substituída por coleta mais nova, e só ela", async () => {
    abrir(() =>
      json({
        ...DOSSIE,
        afirmacoes: [
          afirmacao("observado", {
            evidencias: [
              { ...evidencia("antiga"), substituida: true },
              evidencia("atual"),
            ],
          }),
        ],
      }),
    );
    const r = await regiao("Afirmações por rubrica");
    const item = (id: string) =>
      r.getByText(`Trecho ${id}`).closest("li") as HTMLElement;
    const marca = /substituída por uma coleta mais nova/;
    expect(item("antiga")).toHaveTextContent(marca);
    expect(item("atual")).not.toHaveTextContent(marca);
  });

  it("mostra hipótese e pergunta como texto, sem criar imagem, link ou negrito", async () => {
    const { container } = abrir();
    expect(await screen.findByText(MARCADO)).toBeInTheDocument();
    expect(
      screen.getByText("Pergunta: Qual <b>canal</b>?"),
    ).toBeInTheDocument();
    expect(container.querySelector("img, b")).toBeNull();
    expect(
      container.querySelector('a[href^="https://link.example"]'),
    ).toBeNull();
  });

  it("com a edição desligada, explica e não mostra o formulário", async () => {
    abrir();
    expect(
      await screen.findByText(/A edição está desligada/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("form")).not.toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("separa atualizar de reanalisar, dizendo qual usa a rede", async () => {
    abrir();
    const r = await regiao("Atualizar ou reanalisar");
    expect(
      r.getByRole("button", { name: "Atualizar" }),
    ).toHaveAccessibleDescription("Busca as fontes de novo: usa a rede.");
    expect(
      r.getByRole("button", { name: "Reanalisar" }),
    ).toHaveAccessibleDescription(/não usa a rede/);
  });

  it("no erro do dossiê, mantém a empresa e tenta de novo", async () => {
    const usuario = userEvent.setup();
    let vez = 0;
    abrir(() =>
      ++vez === 1
        ? recusa(500, "leitura_falhou", "Não foi possível ler o dossiê.")
        : json(DOSSIE_VAZIO),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Não foi possível ler o dossiê.",
    );
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      "Exemplo",
    );
    await usuario.click(
      screen.getByRole("button", { name: "Carregar o dossiê de novo" }),
    );
    expect(
      await screen.findByText("Nenhuma investigação registrada."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("mostra o texto fixo no item do briefing que o servidor ocultou", async () => {
    const oculto = "Texto oculto: pode conter o endereço.";
    const novo = structuredClone(DOSSIE);
    novo.ofertas[0].analises[0].briefing.hipoteses = [oculto];
    novo.ofertas[0].analises[0].briefing.perguntas = [oculto];
    abrir(() => json(novo));
    expect(await screen.findByText(`Pergunta: ${oculto}`)).toBeInTheDocument();
    const hipotese = document.querySelector('[data-tipo="hipotese"]');
    expect(hipotese).toHaveTextContent(oculto);
  });

  it("grava a edição uma vez, limpa o erro antigo e mostra a versão nova", async () => {
    const usuario = userEvent.setup();
    const editavel = { ...DOSSIE, edicao_habilitada: true };
    const novo = structuredClone(editavel);
    novo.ofertas[0].analises[0].briefing.versao = 2;
    const envios: unknown[] = [];
    abrir((pedido) => {
      if (pedido.method !== "POST") return json(editavel);
      envios.push(JSON.parse(String(pedido.body)));
      return envios.length === 1
        ? recusa(409, "edicao_concorrente", "Outra edição foi gravada.")
        : json(novo);
    });
    await usuario.type(await screen.findByLabelText("Autor"), "Ana Teste");
    await usuario.type(screen.getByLabelText("Motivo"), "conferido");
    await usuario.type(screen.getByLabelText("Texto"), "Ligar à tarde.");
    const gravar = screen.getByRole("button", { name: "Gravar nova versão" });
    await usuario.click(gravar);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Outra edição foi gravada.",
    );
    expect(screen.getByLabelText("Texto")).toHaveValue("Ligar à tarde.");
    await usuario.click(gravar);
    expect(await screen.findByText("Briefing · versão 2")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(envios).toHaveLength(2);
  });
});

const comGates = (
  gates: [gate: string, resultado: string, codigo: string][],
) => ({
  ...DOSSIE,
  gates: [
    {
      oferta_id: "oferta-exemplo",
      nome: "Oferta Exemplo",
      establishment_id: null,
      estado: "pending",
      motivos_de_stale: [],
      gates: gates.map(([gate, resultado, codigo]) => ({
        gate,
        resultado,
        codigo,
        acao: null,
      })),
      bloqueio_ativo: false,
    },
  ],
});

describe("gates e cobertura", () => {
  it.each([
    ["falhou", "nao_atendido", "Falhou", "O requisito não foi atendido."],
    [
      "desconhecido",
      "sem_dado",
      "Sem dado",
      "Falta a informação para avaliar.",
    ],
    [
      "desconhecido",
      "criterio_sem_avaliacao",
      "Pendente",
      "Um critério do ICP ainda não pôde ser avaliado.",
    ],
    ["passou", "atendido", "Passou", "O requisito foi atendido."],
    ["bloqueado", "bloqueado", "Bloqueado", "Há um bloqueio ativo."],
    [
      "resultado_novo",
      "codigo_novo",
      "Situação não reconhecida",
      "Motivo que esta tela ainda não reconhece.",
    ],
  ])(
    "diz %s por %s com texto próprio",
    async (resultado, codigo, rotulo, motivo) => {
      abrir(() => json(comGates([["fit", resultado, codigo]])));
      const r = await regiao("Gates");
      expect(r.getByText(rotulo)).toBeInTheDocument();
      expect(r.getByText(motivo)).toBeInTheDocument();
      expect(
        r.queryByText(/resultado_novo|codigo_novo/),
      ).not.toBeInTheDocument();
    },
  );

  // O bloqueio ativo vale até ser desfeito; requalificar não o resolve (issue 492).
  const PORQUE =
    "Há um bloqueio criado depois da última avaliação. Ele vale até ser desfeito.";

  it.each([
    ["blocked", "passou", "Bloqueio novo"],
    ["actionable", "passou", "Passou"],
    ["blocked", "bloqueado", "Bloqueado"],
  ])(
    "com situação %s e gate de bloqueios %s, o gate diz %s",
    async (estado, resultado, rotulo) => {
      const dossie = comGates([["bloqueios", resultado, "atendido"]]);
      dossie.gates[0].estado = estado;
      abrir(() => json(dossie));
      const r = await regiao("Gates");
      const item = r.getByText("Bloqueios").closest("li") as HTMLElement;
      const gate = within(item);
      expect(gate.getByText(rotulo)).toBeInTheDocument();
      expect(r.queryByText(PORQUE) !== null).toBe(rotulo === "Bloqueio novo");
    },
  );

  /** Bloqueios gravado como "passou", ao lado de outros dois gates gravados. */
  const comBloqueio = (estado: string, ativo: boolean) => {
    const dossie = comGates([
      ["identidade", "passou", "atendido"],
      ["fit", "falhou", "nao_atendido"],
      ["bloqueios", "passou", "atendido"],
    ]);
    dossie.gates[0].estado = estado;
    dossie.gates[0].bloqueio_ativo = ativo;
    return dossie;
  };
  const gateDe = (escopo: ReturnType<typeof within>, nome: string) =>
    within(escopo.getByText(nome).closest("li") as HTMLElement);
  it.each(["actionable", "pending", "ineligible", "blocked", "stale"])(
    "com situação %s e bloqueio ativo, diz Bloqueio novo e por quê, só em bloqueios",
    async (estado) => {
      abrir(() => json(comBloqueio(estado, true)));
      const r = await regiao("Gates");
      const bloqueios = gateDe(r, "Bloqueios");
      expect(bloqueios.getByText("Bloqueio novo")).toBeInTheDocument();
      expect(bloqueios.queryByText("Passou")).not.toBeInTheDocument();
      expect(bloqueios.getByText(PORQUE)).toBeInTheDocument();
      expect(r.queryByText(/requalific/i)).not.toBeInTheDocument();
      expect(gateDe(r, "Identidade").getByText("Passou")).toBeInTheDocument();
      expect(
        gateDe(r, "Fit com a oferta").getByText("Falhou"),
      ).toBeInTheDocument();
    },
  );

  it.each(["actionable", "pending", "ineligible", "stale"])(
    "com situação %s e sem bloqueio ativo, bloqueios fica como gravado",
    async (estado) => {
      abrir(() => json(comBloqueio(estado, false)));
      const r = await regiao("Gates");
      expect(gateDe(r, "Bloqueios").getByText("Passou")).toBeInTheDocument();
      expect(r.queryByText(PORQUE)).not.toBeInTheDocument();
      expect(r.queryByText("Bloqueio novo")).not.toBeInTheDocument();
    },
  );

  const linhaDaSituacao = (escopo: ReturnType<typeof within>) =>
    escopo.getByText(/^Situação:/).textContent;

  // Com bloqueio ativo, a linha avisa dele e não diz "pronta"; sem ele, é a do
  // servidor (issue 537).
  it.each([
    ["actionable", true, "Situação: Bloqueada · há um bloqueio novo"],
    ["actionable", false, "Situação: Pronta para abordagem"],
    ["pending", true, "Situação: Pendente · há um bloqueio novo"],
    ["pending", false, "Situação: Pendente"],
    ["ineligible", true, "Situação: Não elegível · há um bloqueio novo"],
    ["blocked", true, "Situação: Bloqueada · há um bloqueio novo"],
    ["blocked", false, "Situação: Bloqueada"],
  ])(
    "situação %s com bloqueio ativo %s: a linha é %j",
    async (estado, ativo, linha) => {
      abrir(() => json(comBloqueio(estado, ativo)));
      expect(linhaDaSituacao(await regiao("Gates"))).toBe(linha);
    },
  );

  it("desatualizada com bloqueio novo diz o motivo e o bloqueio", async () => {
    const dossie = comBloqueio("stale", true);
    const [oferta] = dossie.gates;
    abrir(() =>
      json({
        ...dossie,
        gates: [{ ...oferta, motivos_de_stale: ["icp_mudou"] }],
      }),
    );
    expect(linhaDaSituacao(await regiao("Gates"))).toBe(
      "Situação: Desatualizada (o ICP mudou) · há um bloqueio novo",
    );
  });

  it.each([
    ["blocked", "Situação: Bloqueada"],
    ["actionable", "Situação: Bloqueada"],
  ])(
    "situação %s com o bloqueio já gravado no gate: não é novo",
    async (estado, linha) => {
      const dossie = comGates([["bloqueios", "bloqueado", "bloqueado"]]);
      dossie.gates[0].estado = estado;
      dossie.gates[0].bloqueio_ativo = true;
      abrir(() => json(dossie));
      expect(linhaDaSituacao(await regiao("Gates"))).toBe(linha);
    },
  );

  it("o bloqueio de uma oferta não passa para a outra", async () => {
    const um = comGates([
      ["fit", "passou", "atendido"],
      ["bloqueios", "passou", "atendido"],
    ]).gates[0];
    const outra = comGates([
      ["fit", "falhou", "nao_atendido"],
      ["bloqueios", "passou", "atendido"],
    ]).gates[0];
    abrir(() =>
      json({
        ...DOSSIE,
        gates: [
          { ...um, oferta_id: "a", nome: "Oferta A", bloqueio_ativo: true },
          { ...outra, oferta_id: "b", nome: "Oferta B" },
        ],
      }),
    );
    const r = await regiao("Gates");
    const cartao = (oferta: string) =>
      within(
        r
          .getByRole("heading", { name: `${oferta} · Empresa` })
          .closest("li") as HTMLElement,
      );
    const a = cartao("Oferta A");
    const b = cartao("Oferta B");
    expect(linhaDaSituacao(a)).toBe("Situação: Pendente · há um bloqueio novo");
    expect(linhaDaSituacao(b)).toBe("Situação: Pendente");
    expect(
      gateDe(a, "Bloqueios").getByText("Bloqueio novo"),
    ).toBeInTheDocument();
    expect(
      gateDe(a, "Fit com a oferta").getByText("Passou"),
    ).toBeInTheDocument();
    expect(gateDe(b, "Bloqueios").getByText("Passou")).toBeInTheDocument();
    expect(
      gateDe(b, "Fit com a oferta").getByText("Falhou"),
    ).toBeInTheDocument();
    expect(b.queryByText("Bloqueio novo")).not.toBeInTheDocument();
  });

  it("diz a ação que resolve e que não há qualificação", async () => {
    const dossie = comGates([["contato", "desconhecido", "sem_dado"]]);
    dossie.gates[0].gates[0] = {
      ...dossie.gates[0].gates[0],
      acao: "informar_site" as never,
    };
    abrir(() => json(dossie));
    const r = await regiao("Gates");
    expect(
      r.getByText(/O que resolve: informar o site da empresa\./),
    ).toBeInTheDocument();
  });

  it("sem qualificação gravada, diz isso", async () => {
    abrir(() => json({ ...DOSSIE, gates: null, cobertura: null }));
    const r = await regiao("Gates");
    expect(
      r.getByText("Nenhuma qualificação gravada para esta empresa."),
    ).toBeInTheDocument();
  });

  it("sem tipo de negócio a cobertura é indisponível, nunca zero", async () => {
    abrir(() =>
      json({
        ...DOSSIE,
        cobertura: [
          {
            establishment_id: null,
            tipo_negocio: null,
            grupos: [{ grupo: "porte", cobertos: null, aplicaveis: null }],
          },
        ],
      }),
    );
    const r = await regiao("Afirmações por rubrica");
    expect(
      r.getByText("Indisponível: o tipo de negócio não foi gravado."),
    ).toBeInTheDocument();
    expect(r.queryByText(/0 de/)).not.toBeInTheDocument();
  });

  it("mostra a cobertura gravada e o grupo sem eixo aplicável", async () => {
    abrir(() =>
      json({
        ...DOSSIE,
        cobertura: [
          {
            establishment_id: null,
            tipo_negocio: "clinica",
            grupos: [
              { grupo: "porte", cobertos: 1, aplicaveis: 2 },
              {
                grupo: "maturidade_digital",
                cobertos: null,
                aplicaveis: null,
              },
            ],
          },
        ],
      }),
    );
    const r = await regiao("Afirmações por rubrica");
    expect(r.getByText("Tipo de negócio: Clínica")).toBeInTheDocument();
    expect(r.getByText("1 de 2 eixos cobertos")).toBeInTheDocument();
    expect(r.getByText("sem eixo aplicável")).toBeInTheDocument();
  });

  it("no lugar do contato bloqueado, diz que há um, na afirmação e na prova", async () => {
    abrir(() =>
      json({
        ...DOSSIE,
        ofertas: [],
        afirmacoes: [
          afirmacao("restrito", {
            contato_bloqueado: true,
            evidencias: [{ ...evidencia("x", true), contato_bloqueado: true }],
          }),
        ],
      }),
    );
    const r = await regiao("Afirmações por rubrica");
    expect(r.getAllByText("Contato bloqueado")).toHaveLength(2);
    expect(r.queryByText(/fonte é restrita/)).not.toBeInTheDocument();
  });
});

describe("contatos da ficha", () => {
  it("troca o valor bloqueado pelo aviso e mantém o livre", async () => {
    const leitura = {
      fonte: null,
      lido_em: null,
      gravado_em: QUANDO,
      desatualizada: false,
    };
    servir(
      () =>
        json(
          detalhe("a", "Exemplo", {
            contatos: [
              {
                campo: "telefone",
                estado: "presente",
                leitura: { ...leitura, valor: null },
                establishment_id: null,
                bloqueado: true,
              },
              {
                campo: "email",
                estado: "presente",
                leitura: { ...leitura, valor: "livre@example.com" },
                establishment_id: null,
                bloqueado: false,
              },
            ],
          }),
        ),
      () => json(DOSSIE),
    );
    renderComRota(<Empresa />, {
      rota: "/empresas/a",
      caminho: "/empresas/:id",
    });
    const r = await regiao("Contatos (2)");
    expect(r.getByText("Contato bloqueado")).toBeInTheDocument();
    expect(r.getByText("livre@example.com")).toBeInTheDocument();
  });
});

const investigacao = (
  numero: number,
  mudancas: Partial<InvestigacaoDoDossie> = {},
): InvestigacaoDoDossie => ({
  numero,
  investigation_run_id: `inv-exemplo-${numero}`,
  original_id: `inv-exemplo-${numero}`,
  prospecting_run_id: "prospeccao-exemplo",
  tipo: "prospeccao",
  estado: "concluida",
  data: QUANDO,
  descartes: [],
  ...mudancas,
});

describe("linha do tempo", () => {
  const comInvestigacoes = (
    investigacoes: InvestigacaoDoDossie[],
    total = investigacoes.length,
    linha_do_tempo: Dossie["linha_do_tempo"] = [],
  ) => ({
    ...DOSSIE,
    investigacoes,
    investigacoes_total: total,
    linha_do_tempo,
  });
  const titulo = "Linha do tempo da investigação";
  const AVISO =
    /falhou ou foi cancelada antes da análise pode não aparecer aqui/;
  const cartao = (escopo: ReturnType<typeof within>, nome: string) =>
    within(
      escopo.getByRole("heading", { name: nome }).closest("li") as HTMLElement,
    );

  it("mostra cada investigação com tipo, estado, data e os eventos dela", async () => {
    abrir(() =>
      json(
        comInvestigacoes(
          [
            investigacao(3, { tipo: "atualizacao", estado: "rodando" }),
            investigacao(2, { estado: "falhou" }),
            investigacao(1, {
              tipo: "migrada",
              data: null,
              original_id: null,
              prospecting_run_id: null,
            }),
          ],
          3,
          [
            {
              investigacao: 2,
              quando: QUANDO,
              evento: "execucao_falhou",
              motivo: "tempo_esgotado",
            },
            {
              investigacao: 3,
              quando: "2026-12-21T23:30:00+00:00",
              evento: "execucao_iniciada",
              motivo: null,
            },
          ],
        ),
      ),
    );
    const r = await regiao(titulo);
    expect(r.getByText(AVISO)).toBeInTheDocument();
    const nova = cartao(r, "Investigação 3 · Atualização");
    expect(nova.getByText("Rodando")).toBeInTheDocument();
    expect(nova.getByText("20/12/2026")).toBeInTheDocument();
    // Evento sem motivo não ganha "motivo:" nenhum.
    expect(nova.getByRole("listitem").textContent).toBe(
      "21/12/2026, 23:30 UTC · Investigação iniciada",
    );
    const meio = cartao(r, "Investigação 2 · Prospecção");
    expect(meio.getByText("Falhou")).toBeInTheDocument();
    expect(meio.getByRole("listitem")).toHaveTextContent(
      "Investigação falhou · motivo: O tempo da leitura acabou.",
    );
    const migrada = cartao(r, "Investigação 1 · Migrada");
    expect(migrada.getByText("data não informada")).toBeInTheDocument();
    expect(migrada.queryByRole("listitem")).not.toBeInTheDocument();
    expect(migrada.getByText("Nenhum evento registrado.")).toBeInTheDocument();
    expect(r.queryByText(/que não aparec/)).not.toBeInTheDocument();
  });

  // Os códigos que o servidor grava (issue 537): os 12 de `orquestracao_parada` e os
  // 6 de `execucao_falhou`. A linha do tempo diz o motivo e não oferece uma ação.
  const NAO_RECONHECIDO = "Motivo não reconhecido.";
  const SITE = "O site não respondeu.";
  const LIMITE = "O limite confirmado acabou antes da meta.";
  const PARADAS_NA_LINHA = [
    ["meta_atingida", "Meta atingida."],
    ["sem_pistas", "As fontes permitidas acabaram. Isto não reprova o Lead."],
    ["orcamento", LIMITE],
    ["cancelada", "Cancelada por você."],
    ["pausada", "Pausada por você."],
    ["limite_de_passos", LIMITE],
    ["gate_impeditivo", NAO_RECONHECIDO],
    ["erro", "Falha interna."],
    ["fonte_indisponivel", SITE],
    ["nome_nao_resolvido", SITE],
    ["reserva_expirada", SITE],
    [
      "lease_expirado",
      "A leitura parou no meio, por exemplo porque o computador dormiu.",
    ],
  ];
  const FALHAS_NA_LINHA = [
    ["limite_de_tentativas", "O limite de tentativas acabou."],
    ["fonte_indisponivel", SITE],
    ["tempo_esgotado", "O tempo da leitura acabou."],
    [
      "recusado_pela_politica",
      "A política de fontes não permite esta leitura.",
    ],
    ["erro_interno", "Falha interna."],
    ["falha_nao_classificada", "Falha interna."],
    ["codigo_novo", NAO_RECONHECIDO],
    ["toString", NAO_RECONHECIDO],
  ];

  it.each([
    ["orquestracao_parada", PARADAS_NA_LINHA],
    ["execucao_falhou", FALHAS_NA_LINHA],
  ] as const)(
    "%s: cada motivo sai em palavras, sem o código",
    async (evento, casos) => {
      abrir(() =>
        json(
          comInvestigacoes(
            [investigacao(1)],
            1,
            casos.map(([codigo]) => ({
              investigacao: 1,
              quando: QUANDO,
              evento,
              motivo: codigo,
            })),
          ),
        ),
      );
      const r = await regiao(titulo);
      const itens = cartao(r, "Investigação 1 · Prospecção").getAllByRole(
        "listitem",
      );
      expect(
        itens.map((li) => li.textContent?.split(" · motivo: ")[1]),
      ).toEqual(casos.map(([, frase]) => frase));
      for (const li of itens) expect(li.textContent).not.toContain("_");
    },
  );

  it("sem investigação, diz isso e mantém o aviso", async () => {
    abrir(() => json(comInvestigacoes([])));
    const r = await regiao(titulo);
    expect(r.getByText("Nenhuma investigação registrada.")).toBeInTheDocument();
    expect(r.getByText(AVISO)).toBeInTheDocument();
    expect(r.queryByText(/Há mais/)).not.toBeInTheDocument();
  });

  const vinte = Array.from({ length: 20 }, (_, i) => investigacao(20 - i));

  it.each([
    [20, null],
    [21, "Há mais 1 investigação antiga que não aparece aqui."],
    [25, "Há mais 5 investigações antigas que não aparecem aqui."],
  ])(
    "com %i no total e 20 na tela, diz o que ficou fora",
    async (total, frase) => {
      abrir(() => json(comInvestigacoes(vinte, total)));
      const r = await regiao(titulo);
      expect(r.getAllByRole("heading", { level: 3 })).toHaveLength(20);
      if (frase) expect(r.getByText(frase)).toBeInTheDocument();
      else expect(r.queryByText(/Há mais/)).not.toBeInTheDocument();
    },
  );

  it("diz motivo e quantidade de cada descarte, ou que não foi informado", async () => {
    abrir(() =>
      json(
        comInvestigacoes([
          investigacao(2, {
            descartes: [
              { decisao: "descartada", codigo: "duplicada", quantidade: 2 },
              {
                decisao: "negada",
                codigo: "url_bloqueada_pelo_guardrail",
                quantidade: 1,
              },
              { decisao: "negada", codigo: "codigo_novo", quantidade: 3 },
            ],
          }),
          investigacao(1),
        ]),
      ),
    );
    const r = await regiao(titulo);
    expect(
      cartao(r, "Investigação 2 · Prospecção").getByText(
        "Descarte: repetida (2); endereço bloqueado pelas regras de segurança (1); codigo_novo (3)",
      ),
    ).toBeInTheDocument();
    expect(
      cartao(r, "Investigação 1 · Prospecção").getByText(
        "Descarte: não informado",
      ),
    ).toBeInTheDocument();
  });

  it("tipo ou estado que a tela não conhece não quebra nem vira invenção", async () => {
    abrir(() =>
      json(
        comInvestigacoes([
          investigacao(1, { tipo: "tipo_novo", estado: "estado_novo" }),
        ]),
      ),
    );
    const r = await regiao(titulo);
    const unica = cartao(r, "Investigação 1 · tipo_novo");
    expect(unica.getByText("Estado não reconhecido")).toBeInTheDocument();
    expect(unica.queryByText("estado_novo")).not.toBeInTheDocument();
  });
});
