import { afterEach, describe, expect, it, vi } from "vitest";
import type { Afirmacao, Dossie } from "../empresas/dossie";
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

function abrir(
  dossie: (pedido: RequestInit) => Response | Promise<Response> = () =>
    json(DOSSIE),
) {
  servir(() => json(detalhe("a", "Exemplo")), dossie);
  return renderComRota(<Empresa />, {
    rota: "/empresas/a",
    caminho: "/empresas/:id",
  });
}

const regiao = async (name: string) =>
  within(await screen.findByRole("region", { name }));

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
      expect(
        r.queryByText("Há um bloqueio criado depois da última avaliação.") !==
          null,
      ).toBe(rotulo === "Bloqueio novo");
    },
  );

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
