// A página da estratégia com o histórico de vendas: envio, contagens, proposta e teste (issue 333).
// As respostas simuladas seguem os exemplos das issues 543 e 544, com dados sintéticos.
import { fireEvent, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderComRota, screen, userEvent, within } from "../test/render";
import Estrategia from "./Estrategia";
import type { Estrategia as Dados } from "./fonte";
import type {
  CriterioContado,
  Historico,
  LeituraDoHistorico,
  Proposta,
  PropostaFeita,
  TesteNoHistorico,
} from "./historico";

afterEach(() => vi.unstubAllGlobals());

const ESTRATEGIA: Dados = {
  politica: { ativa: null, rascunhos: [], ativacoes: [] },
  icp: {
    ativa: {
      versao: 1,
      obrigatorios: ["uf:um_de:SP"],
      impeditivos: [],
      opcionais: [],
    },
    rascunhos: [],
    ativacoes: [],
  },
  pesos: { ativa: null, rascunhos: [], ativacoes: [] },
  limiares: [1, 3, 7, 10],
  pesos_iniciais: {
    fit: 40,
    icp_opcional: 25,
    forca_da_oportunidade: 20,
    cobertura: 15,
  },
};
const SEM_CLIENTE_IDEAL: Dados = {
  ...ESTRATEGIA,
  icp: { ativa: null, rascunhos: [], ativacoes: [] },
};
const COM_RASCUNHO: Dados = {
  ...ESTRATEGIA,
  icp: {
    ...ESTRATEGIA.icp,
    rascunhos: [
      {
        versao: 2,
        obrigatorios: ["uf:um_de:RJ"],
        impeditivos: [],
        opcionais: [],
      },
    ],
  },
};

const HISTORICO: Historico = {
  id: "h-1",
  criado_em: "2026-12-28T12:00:00Z",
  total: 120,
  aceitos: 112,
  ofertas: [{ oferta: null, ganhos: 70, perdidos: 42, aviso: null }],
  descartes: [{ codigo: "sem_identidade", quantidade: 8, linhas: [4, 9] }],
};
const LEITURA: LeituraDoHistorico = {
  historico: HISTORICO,
  parametros: {
    versao: "h1",
    hipotese: true,
    minimo_amostra: 10,
    topo: 20,
    maximo_de_linhas: 2000,
    limite_de_tokens: 75000,
  },
  catalogo_ligado: true,
  ia_configurada: true,
};
/** O mesmo histórico, com uma segunda oferta no arquivo. */
const DUAS_OFERTAS: LeituraDoHistorico = {
  ...LEITURA,
  historico: {
    ...HISTORICO,
    ofertas: [
      ...HISTORICO.ofertas,
      { oferta: "Oferta sintética", ganhos: 12, perdidos: 11, aviso: null },
    ],
  },
};
const CONTAGEM: CriterioContado = {
  criterio: "uf:um_de:RJ",
  aviso: null,
  ganhos: { presentes: 50, ausentes: 12, sem_dado: 8 },
  perdidos: { presentes: 10, ausentes: 27, sem_dado: 5 },
};
const PROPOSTA: Proposta = {
  historico_id: "h-1",
  oferta: null,
  ia_configurada: true,
  limite_de_tokens: 75000,
  ganhos: 70,
  perdidos: 42,
  aviso: null,
  contagens: [CONTAGEM],
  candidatos_omitidos: 0,
  empresas: [
    {
      linha: 2,
      resultado: "ganho",
      referencia: "exemplo-um.example",
      company_id: null,
    },
    {
      linha: 3,
      resultado: "ganho",
      referencia: "exemplo-dois.example",
      company_id: "c-2",
    },
    {
      linha: 7,
      resultado: "perdido",
      referencia: "15.740.317/0001-31",
      company_id: "c-7",
    },
  ],
  ultima: null,
};
const FEITA: PropostaFeita = {
  criado_em: "2026-12-28T12:05:00Z",
  modelo: "modelo-sintetico",
  parametros_versao: "h1",
  criterios: [
    {
      criterio: "uf:um_de:RJ",
      papel: "obrigatorio",
      justificativa: "Aparece muito mais entre os ganhos.",
      aviso: null,
      ganhos: { ...CONTAGEM.ganhos, linhas: [2, 3] },
      perdidos: { ...CONTAGEM.perdidos, linhas: [7] },
    },
  ],
  teste: {
    aviso: null,
    ganhos: { total: 70, passam: 50, barrados: 12, sem_dado: 8 },
    perdidos: { total: 42, passam: 10, barrados: 27, sem_dado: 5 },
  },
};
/** A mesma proposta, com um critério em cada papel e um sem apoio. */
const COMPLETA: PropostaFeita = {
  ...FEITA,
  criterios: [
    ...FEITA.criterios,
    ...(
      [
        ["email:presente", "impeditivo"],
        ["telefone:presente", "opcional"],
        ["perfil_social:presente", null],
      ] as const
    ).map(([criterio, papel]) => ({
      ...FEITA.criterios[0],
      criterio,
      papel,
      justificativa: null,
      aviso: papel === null ? "insuficiente" : null,
    })),
  ],
};
const TESTE: TesteNoHistorico = {
  historico_id: "h-1",
  oferta: null,
  icp_versao: 1,
  parametros_versao: "h1",
  versao_catalogo: null,
  ranking: { id: "r-1", criado_em: "2026-12-27T10:00:00Z", pesos_versao: 2 },
  motivo_sem_ranking: null,
  topo: 20,
  aviso: null,
  ganhos: {
    total: 70,
    passam: 50,
    barrados: 12,
    sem_dado: 8,
    com_posicao: 9,
    no_topo: 6,
  },
  perdidos: {
    total: 42,
    passam: 10,
    barrados: 27,
    sem_dado: 5,
    com_posicao: 2,
    no_topo: 0,
  },
};
/** Um grupo em que todos passam, sem posição na fila. */
const soPassam = (total: number) => ({
  total,
  passam: total,
  barrados: 0,
  sem_dado: 0,
  com_posicao: 0,
  no_topo: 0,
});

const SALVO = {
  versao: 2,
  obrigatorios: ["uf:um_de:SP"],
  impeditivos: [],
  opcionais: [],
  criada: true,
};

const json = (corpo: unknown, status = 200) =>
  new Response(JSON.stringify(corpo), { status });
const recusa = (status: number, codigo: string, linha?: number) =>
  json({ detail: { codigo, mensagem: "do servidor", linha } }, status);
const respondida = (codigo: string, ultima: PropostaFeita | null) => ({
  ...PROPOSTA,
  ultima,
  tentativa: { codigo, tentativas: 1, tokens_reservados: 1000 },
});

/** Uma resposta que só chega quando o teste mandar. */
function adiada() {
  let resolver: (resposta: Response) => void = () => {};
  const promessa = new Promise<Response>((r) => {
    resolver = r;
  });
  return { promessa, resolver };
}

interface Servidor {
  estrategia?: Dados;
  historico?: () => Response | Promise<Response>;
  proposta?: (url: string) => Response | Promise<Response>;
  teste?: () => Response | Promise<Response>;
  /** Respostas dos `POST` e `DELETE`, na ordem. */
  envios?: Array<() => Response | Promise<Response>>;
}

function servir(servidor: Servidor = {}) {
  const fila = [...(servidor.envios ?? [])];
  const ler = (url: string) => {
    if (url === "/api/estrategia")
      return json(servidor.estrategia ?? ESTRATEGIA);
    if (url === "/api/icp/historico")
      return servidor.historico?.() ?? json(LEITURA);
    if (url.startsWith("/api/icp/historico/proposta"))
      return servidor.proposta?.(url) ?? json(PROPOSTA);
    if (url.startsWith("/api/icp/historico/teste"))
      return servidor.teste?.() ?? json(TESTE);
    throw new Error(`leitura não esperada: ${url}`);
  };
  const pedido = vi.fn(async (url: string, init?: RequestInit) => {
    if (!init?.method) return ler(url);
    const proximo = fila.shift();
    if (!proximo) throw new Error(`envio não esperado: ${init.method} ${url}`);
    return proximo();
  });
  vi.stubGlobal("fetch", pedido);
  const chamadas = pedido.mock.calls;
  return {
    leituras: () => chamadas.filter(([, i]) => !i?.method).map(([url]) => url),
    envios: () =>
      chamadas
        .filter(([, i]) => i?.method)
        .map(([url, i]) => [`${i?.method} ${url}`, i] as const),
  };
}

const abrir = () => renderComRota(<Estrategia />);
const botao = (name: string) => screen.getByRole("button", { name });
const cartao = (name: string) => screen.getByRole("region", { name });
const caixa = (rotulo: string) =>
  screen.getByLabelText(new RegExp(`^${rotulo}\\.`));
const planilha = (nome = "vendas.csv") =>
  new File(["Resultado,Site\nganho,exemplo-um.example\n"], nome, {
    type: "text/csv",
  });
const linhasDe = (tabela: HTMLElement) =>
  [...tabela.querySelectorAll("tr")].map((tr) =>
    [...tr.children].map((celula) => celula.textContent?.trim()),
  );
const enviarArquivo = async (rotulo = "Enviar planilha", nome?: string) =>
  userEvent.upload(await screen.findByLabelText(rotulo), planilha(nome));
async function consultar() {
  await userEvent.click(
    await screen.findByRole("button", { name: "Pedir proposta à IA" }),
  );
  await userEvent.click(botao("Pedir proposta"));
}
const testar = async (versao: number) =>
  userEvent.click(
    await screen.findByRole("button", {
      name: `Testar no histórico a versão ${versao}`,
    }),
  );
const escolherOferta = async (oferta: string) =>
  userEvent.selectOptions(
    await screen.findByLabelText("Oferta analisada"),
    oferta,
  );
/** Salva o que está no formulário e espera o aviso. */
async function salvarRascunho() {
  await userEvent.click(
    within(cartao("Cliente ideal")).getByRole("button", {
      name: "Salvar rascunho",
    }),
  );
  expect(
    await screen.findByText("Rascunho na versão 2 salvo. Nada mudou ainda."),
  ).toBeVisible();
}
const ENVIADA = "Planilha enviada: 112 linhas entraram e 8 ficaram de fora.";

describe("histórico de vendas", () => {
  it("sem histórico, explica o formato e só oferece o envio", async () => {
    servir({ historico: () => json({ ...LEITURA, historico: null }) });
    abrir();
    expect(await screen.findByText("Nenhum histórico enviado.")).toBeVisible();
    expect(
      screen.getByLabelText("Enviar planilha"),
    ).toHaveAccessibleDescription(/Resultado .* CNPJ ou Site/);
    expect(
      screen.queryByRole("button", { name: "Remover histórico" }),
    ).toBeNull();
    expect(screen.queryByRole("region", { name: "Contagens" })).toBeNull();
    expect(
      screen.queryByRole("button", { name: /Testar no histórico/ }),
    ).toBeNull();
  });

  it("envia o arquivo no corpo, como text/csv, e anuncia o que entrou", async () => {
    let historico: Historico | null = null;
    const servidor = servir({
      historico: () => json({ ...LEITURA, historico }),
      envios: [
        () => {
          historico = HISTORICO;
          return json(LEITURA, 201);
        },
      ],
    });
    abrir();
    const arquivo = planilha();
    await userEvent.upload(
      await screen.findByLabelText("Enviar planilha"),
      arquivo,
    );
    expect(await screen.findByText(ENVIADA)).toHaveFocus();
    const [[chamada, pedido]] = servidor.envios();
    expect(chamada).toBe("POST /api/icp/historico");
    expect(pedido?.headers).toEqual({ "Content-Type": "text/csv" });
    expect(pedido?.body).toBe(arquivo);
    expect(await screen.findByLabelText("Trocar planilha")).toBeVisible();
    expect(
      screen.getByText("Sem CNPJ e sem site (linhas 4, 9 e mais 6)"),
    ).toBeVisible();
    expect(screen.queryByText(/inclua o CNPJ/)).toBeNull();
    expect(
      linhasDe(screen.getByRole("table", { name: "Vendas por oferta" })),
    ).toEqual([
      ["Oferta", "Ganhos", "Perdidos"],
      ["Sem oferta informada", "70", "42"],
    ]);
  });

  it.each([
    ["largura_invalida", "Número de colunas diferente do cabeçalho"],
    ["sem_identidade", "Sem CNPJ e sem site"],
    ["identidade_invalida", "CNPJ ou site inválido"],
    ["resultado_invalido", "Resultado diferente de ganho ou perdido"],
    ["data_invalida", "Data inválida (use AAAA-MM-DD ou DD/MM/AAAA)"],
    ["repetido", "Empresa repetida na mesma oferta: vale a primeira linha"],
    [
      "conflito",
      "A mesma empresa aparece como ganha e perdida na mesma oferta",
    ],
    ["alvo_nao_resolvido", "Empresa não encontrada"],
    ["alvo_ambiguo", "O site pode ser de mais de uma empresa"],
    ["constructor", "Outro motivo"],
  ])(
    "linha fora por %s aparece em palavras, com a linha",
    async (codigo, frase) => {
      const descartes = [{ codigo, quantidade: 1, linhas: [3] }];
      servir({
        historico: () =>
          json({ ...LEITURA, historico: { ...HISTORICO, descartes } }),
      });
      abrir();
      expect(await screen.findByText(`${frase} (linha 3)`)).toBeVisible();
    },
  );

  it("empresa não encontrada sugere incluir o CNPJ", async () => {
    const descartes = [
      { codigo: "alvo_nao_resolvido", quantidade: 1, linhas: [5] },
    ];
    servir({
      historico: () =>
        json({ ...LEITURA, historico: { ...HISTORICO, descartes } }),
    });
    abrir();
    expect(await screen.findByText(/inclua o CNPJ/)).toBeVisible();
  });

  it.each([
    [415, "tipo_invalido", undefined, "Envie uma planilha no formato CSV."],
    [413, "csv_grande", undefined, "O arquivo passa de 5 MB."],
    [422, "csv_vazio", undefined, "O arquivo está vazio."],
    [
      422,
      "csv_invalido",
      3,
      "Linha 3: Não deu para ler o arquivo como CSV. Salve a planilha como CSV e envie de novo.",
    ],
    [
      422,
      "separador_ambiguo",
      1,
      "Linha 1: Não deu para saber o que separa as colunas. Salve a planilha como CSV e envie de novo.",
    ],
    [
      422,
      "cabecalho_invalido",
      1,
      "Linha 1: O cabeçalho precisa ter a coluna Resultado e a coluna CNPJ ou Site.",
    ],
    [
      422,
      "coluna_duplicada",
      1,
      "Linha 1: O cabeçalho tem duas colunas com a mesma informação.",
    ],
    [422, "sem_registros", undefined, "A planilha só tem o cabeçalho."],
    [422, "historico_grande", undefined, "A planilha passa de 2.000 linhas."],
    [
      409,
      "historico_ja_existe",
      undefined,
      "Já há um histórico enviado. Use Trocar planilha.",
    ],
    // Sem frase própria, vale a do servidor.
    [503, "banco_ocupado", undefined, "do servidor"],
  ])(
    "envio recusado com %s %s aparece em palavras",
    async (status, codigo, linha, frase) => {
      const servidor = servir({
        historico: () => json({ ...LEITURA, historico: null }),
        envios: [() => recusa(status, codigo, linha)],
      });
      abrir();
      await enviarArquivo();
      const alerta = await screen.findByRole("alert");
      expect(alerta.textContent).toBe(frase);
      expect(alerta).toHaveFocus();
      // Toda recusa relê o histórico: ele pode ter mudado por outro caminho.
      expect(
        servidor.leituras().filter((u) => u === "/api/icp/historico"),
      ).toHaveLength(2);
    },
  );

  it("trocar pede confirmação; cancelar não envia e devolve o foco", async () => {
    const servidor = servir();
    abrir();
    // Sem o `upload` do user-event: o seletor que ele simula devolve o foco ao campo
    // depois da escolha, e o que se confere aqui é para onde a tela leva o foco.
    fireEvent.change(await screen.findByLabelText("Trocar planilha"), {
      target: { files: [planilha("novas.csv")] },
    });
    const confirmacao = screen.getByRole("form", {
      name: "Trocar a planilha?",
    });
    expect(confirmacao).toHaveTextContent("“novas.csv”");
    expect(botao("Trocar")).toHaveFocus();
    await userEvent.click(botao("Cancelar"));
    expect(screen.queryByRole("form")).toBeNull();
    expect(screen.getByLabelText("Trocar planilha")).toHaveFocus();
    expect(servidor.envios()).toEqual([]);
  });

  it("troca dizendo qual histórico sai, uma vez só", async () => {
    const resposta = adiada();
    const servidor = servir({ envios: [() => resposta.promessa] });
    abrir();
    await enviarArquivo("Trocar planilha", "novas.csv");
    await userEvent.dblClick(botao("Trocar"));
    // Enquanto envia, escolher outro arquivo não faz nada.
    await enviarArquivo("Trocar planilha", "outras.csv");
    expect(screen.queryByText(/outras\.csv/)).toBeNull();
    expect(servidor.envios().map(([chamada]) => chamada)).toEqual([
      "POST /api/icp/historico?substitui=h-1",
    ]);
    resposta.resolver(json(LEITURA, 201));
    expect(await screen.findByText(ENVIADA)).toHaveFocus();
    expect(screen.queryByRole("form")).toBeNull();
  });

  it("remover pede confirmação e apaga uma vez", async () => {
    let historico: Historico | null = HISTORICO;
    const servidor = servir({
      historico: () => json({ ...LEITURA, historico }),
      envios: [
        () => {
          historico = null;
          return new Response(null, { status: 204 });
        },
      ],
    });
    abrir();
    const remover = await screen.findByRole("button", {
      name: "Remover histórico",
    });
    await userEvent.click(remover);
    expect(botao("Remover")).toHaveFocus();
    await userEvent.click(botao("Cancelar"));
    expect(remover).toHaveFocus();
    expect(servidor.envios()).toEqual([]);
    await userEvent.click(remover);
    await userEvent.dblClick(botao("Remover"));
    expect(
      await screen.findByText(
        "Histórico removido. As versões do cliente ideal salvas continuam.",
      ),
    ).toHaveFocus();
    expect(await screen.findByText("Nenhum histórico enviado.")).toBeVisible();
    expect(screen.queryByRole("region", { name: "Contagens" })).toBeNull();
    expect(servidor.envios().map(([chamada]) => chamada)).toEqual([
      "DELETE /api/icp/historico/h-1",
    ]);
  });

  it("a confirmação fecha quando o histórico muda por outro caminho", async () => {
    let historico = HISTORICO;
    servir({
      historico: () => json({ ...LEITURA, historico }),
      envios: [
        () => {
          historico = { ...HISTORICO, id: "h-2" };
          return recusa(409, "historico_mudou");
        },
      ],
    });
    abrir();
    await userEvent.click(
      await screen.findByRole("button", { name: "Remover histórico" }),
    );
    await consultar();
    await waitFor(() =>
      expect(
        screen.queryByRole("form", { name: "Remover o histórico de vendas?" }),
      ).toBeNull(),
    );
  });

  it("avisa enquanto o histórico não chega", async () => {
    servir({ historico: () => adiada().promessa });
    abrir();
    expect(await screen.findByText("Carregando o histórico…")).toHaveAttribute(
      "role",
      "status",
    );
  });

  it("falha em palavras, tenta de novo e avisa sem o cadastro público", async () => {
    let falhar = true;
    servir({
      historico: () =>
        falhar
          ? recusa(503, "historico_indisponivel")
          : json({ ...LEITURA, catalogo_ligado: false }),
    });
    abrir();
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("do servidor");
    falhar = false;
    await userEvent.click(
      within(alerta).getByRole("button", { name: "Tentar de novo" }),
    );
    expect(
      await screen.findByText(/cadastro público de empresas está desligado/),
    ).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("sem linha aceita, não há o que contar nem testar", async () => {
    const historico = { ...HISTORICO, aceitos: 0, total: 8, ofertas: [] };
    servir({ historico: () => json({ ...LEITURA, historico }) });
    abrir();
    expect(await screen.findByText(/Nenhuma linha entrou/)).toBeVisible();
    expect(screen.queryByRole("region", { name: "Contagens" })).toBeNull();
    expect(
      screen.queryByRole("button", { name: /Testar no histórico/ }),
    ).toBeNull();
  });

  it("com todas as linhas de fora, diz que nenhuma entrou mesmo com a oferta listada", async () => {
    // O servidor lista toda oferta do arquivo, também a que não ligou linha nenhuma.
    const vazia = { oferta: null, ganhos: 0, perdidos: 0, aviso: null };
    const historico = { ...HISTORICO, aceitos: 0, total: 8, ofertas: [vazia] };
    servir({ historico: () => json({ ...LEITURA, historico }) });
    abrir();
    expect(await screen.findByText(/Nenhuma linha entrou/)).toBeVisible();
    expect(
      screen.queryByRole("table", { name: "Vendas por oferta" }),
    ).toBeNull();
  });
});

describe("contagens", () => {
  it("mostra, por critério, quem atende entre ganhos e perdidos", async () => {
    const servidor = servir();
    abrir();
    const tabela = await screen.findByRole("table", {
      name: "Vendas por critério",
    });
    expect(linhasDe(tabela)).toEqual([
      ["Resultado", "Atende", "Não atende", "Sem dado"],
      ["Estado: RJ uf:um_de:RJ"],
      ["Ganhos", "50", "12", "8"],
      ["Perdidos", "10", "27", "5"],
    ]);
    expect(screen.getByText("70 ganhos e 42 perdidos.")).toBeVisible();
    expect(cartao("Contagens")).toHaveTextContent(
      "Oferta: Sem oferta informada.",
    );
    expect(servidor.leituras()).toContain("/api/icp/historico/proposta");
  });

  it("avisa amostra insuficiente no total, no critério e na oferta", async () => {
    const poucas = { ganhos: 3, perdidos: 2, aviso: "insuficiente" };
    servir({
      historico: () =>
        json({
          ...LEITURA,
          historico: { ...HISTORICO, ofertas: [{ oferta: null, ...poucas }] },
        }),
      proposta: () =>
        json({
          ...PROPOSTA,
          ...poucas,
          contagens: [{ ...CONTAGEM, aviso: "insuficiente" }],
          candidatos_omitidos: 2,
        }),
    });
    abrir();
    await screen.findByRole("table", { name: "Vendas por critério" });
    const contagens = within(cartao("Contagens"));
    expect(contagens.getByText("amostra insuficiente")).toBeVisible();
    expect(contagens.getByText("insuficiente")).toBeVisible();
    expect(cartao("Contagens")).toHaveTextContent("O mínimo é 10.");
    expect(
      contagens.getByText("Mais 2 critérios possíveis ficaram de fora."),
    ).toBeVisible();
    expect(
      within(cartao("Histórico de vendas")).getByText("amostra insuficiente"),
    ).toBeVisible();
  });

  it("com mais de uma oferta, segue a escolhida", async () => {
    const servidor = servir({
      historico: () => json(DUAS_OFERTAS),
      proposta: (url) =>
        json({ ...PROPOSTA, ganhos: url.includes("oferta=") ? 12 : 70 }),
    });
    abrir();
    await escolherOferta("Oferta sintética");
    expect(await screen.findByText("12 ganhos e 42 perdidos.")).toBeVisible();
    await testar(1);
    await screen.findByRole("table", { name: /Teste da versão 1/ });
    expect(servidor.leituras().slice(-2)).toEqual([
      "/api/icp/historico/proposta?oferta=Oferta+sint%C3%A9tica",
      "/api/icp/historico/teste?versao=1&oferta=Oferta+sint%C3%A9tica",
    ]);
  });

  it("avisa enquanto conta as vendas da oferta", async () => {
    servir({ proposta: () => adiada().promessa });
    abrir();
    expect(await screen.findByText("Contando…")).toHaveAttribute(
      "role",
      "status",
    );
  });

  it("sem critério para contar, diz isso", async () => {
    servir({ proposta: () => json({ ...PROPOSTA, contagens: [] }) });
    abrir();
    expect(
      await screen.findByText(/Não há critérios para contar/),
    ).toBeVisible();
  });

  it("se a leitura falha, dá para tentar de novo", async () => {
    let falhar = true;
    servir({
      proposta: () =>
        falhar ? recusa(503, "fonte_indisponivel") : json(PROPOSTA),
    });
    abrir();
    const alerta = await screen.findByRole("alert");
    falhar = false;
    await userEvent.click(
      within(alerta).getByRole("button", { name: "Tentar de novo" }),
    );
    expect(
      await screen.findByRole("table", { name: "Vendas por critério" }),
    ).toBeVisible();
  });
});

describe("proposta da IA", () => {
  it("sem IA configurada, explica e mantém as contagens", async () => {
    servir({ proposta: () => json({ ...PROPOSTA, ia_configurada: false }) });
    abrir();
    expect(await screen.findByText(/A IA não está configurada/)).toBeVisible();
    expect(
      screen.getByRole("link", { name: "Configurar o provedor de IA" }),
    ).toHaveAttribute("href", "/config");
    expect(
      screen.queryByRole("button", { name: "Pedir proposta à IA" }),
    ).toBeNull();
    expect(
      screen.getByRole("table", { name: "Vendas por critério" }),
    ).toBeVisible();
  });

  it("só consulta a IA depois da confirmação, uma vez", async () => {
    const resposta = adiada();
    const servidor = servir({ envios: [() => resposta.promessa] });
    abrir();
    const pedir = await screen.findByRole("button", {
      name: "Pedir proposta à IA",
    });
    expect(cartao("Proposta")).toHaveTextContent(
      "Limite de uso da IA por pedido: 75.000 tokens.",
    );
    await userEvent.click(pedir);
    expect(
      screen.getByRole("form", { name: "Pedir uma proposta à IA?" }),
    ).toHaveTextContent(
      "Limite de uso da IA: 75.000 tokens, somando as tentativas do pedido.",
    );
    await userEvent.click(botao("Cancelar"));
    expect(pedir).toHaveFocus();
    expect(servidor.envios()).toEqual([]);
    await userEvent.click(pedir);
    await userEvent.dblClick(botao("Pedir proposta"));
    await userEvent.click(pedir);
    expect(screen.getByText("Consultando a IA…")).toBeVisible();
    resposta.resolver(json(respondida("proposta", FEITA)));
    expect(
      await screen.findByText(
        "Proposta pronta. O cliente ideal não mudou: confira e use no formulário.",
      ),
    ).toHaveFocus();
    const [[chamada, pedido], ...outras] = servidor.envios();
    expect(outras).toEqual([]);
    expect(chamada).toBe("POST /api/icp/historico/proposta");
    expect(JSON.parse(String(pedido?.body))).toEqual({
      oferta: null,
      limite_de_tokens: 75000,
    });
  });

  it("o pedido à IA leva a oferta escolhida", async () => {
    const servidor = servir({
      historico: () => json(DUAS_OFERTAS),
      envios: [() => adiada().promessa],
    });
    abrir();
    await escolherOferta("Oferta sintética");
    await consultar();
    const [[, pedido]] = servidor.envios();
    expect(JSON.parse(String(pedido?.body))).toEqual({
      oferta: "Oferta sintética",
      limite_de_tokens: 75000,
    });
  });

  it.each([
    [
      "sem_candidato",
      "Não há critérios para contar nas empresas deste histórico.",
    ],
    [
      "amostra_insuficiente",
      "Amostra insuficiente: nenhum critério tem vendas bastantes para ganhar um papel. A IA não foi consultada.",
    ],
    ["sem_proposta", "A IA não viu apoio para propor nenhum critério."],
    [
      "provedor_sem_teto",
      "O provedor de IA configurado não permite limitar o uso, então não foi consultado.",
    ],
    [
      "limite_de_tokens",
      "O pedido passaria do limite de uso da IA. A IA não foi consultada.",
    ],
    ["prazo_esgotado", "A IA demorou demais para responder."],
    ["falha_do_provedor", "O serviço de IA falhou."],
    [
      "resposta_invalida",
      "A resposta da IA foi recusada: veio fora do formato esperado.",
    ],
    [
      "candidato_desconhecido",
      "A resposta da IA foi recusada: citou um critério que não está nas contagens.",
    ],
    [
      "candidato_repetido",
      "A resposta da IA foi recusada: repetiu um critério.",
    ],
    [
      "campo_repetido",
      "A resposta da IA foi recusada: deu regras obrigatórias que não combinam para o mesmo dado.",
    ],
    [
      "papel_nao_permitido",
      "A resposta da IA foi recusada: deu a um critério um papel que as contagens não sustentam.",
    ],
    [
      "justificativa_recusada",
      "A resposta da IA foi recusada: a justificativa trazia número ou texto fora do padrão.",
    ],
  ])("pedido sem proposta por %s diz o motivo", async (codigo, frase) => {
    servir({ envios: [() => json(respondida(codigo, null))] });
    abrir();
    await consultar();
    expect(await screen.findByText(`${frase} Nada foi salvo.`)).toHaveFocus();
    expect(
      screen.queryByRole("button", { name: "Usar no formulário" }),
    ).toBeNull();
  });

  it("a proposta anterior continua quando a nova é recusada", async () => {
    servir({
      proposta: () => json({ ...PROPOSTA, ultima: FEITA }),
      envios: [() => json(respondida("resposta_invalida", FEITA))],
    });
    abrir();
    await consultar();
    expect(
      await screen.findByText(/A proposta anterior continua\./),
    ).toBeVisible();
    expect(
      screen.getByText("Aparece muito mais entre os ganhos."),
    ).toBeVisible();
  });

  it.each([
    [
      409,
      "proposta_em_andamento",
      "Já há uma proposta sendo feita. Espere um pouco e tente de novo.",
    ],
    [422, "limite_invalido", "O limite de uso da IA não foi aceito."],
    [
      503,
      "ia_indisponivel",
      "A IA está indisponível agora. As contagens continuam valendo.",
    ],
  ])(
    "pedido recusado com %s %s aparece em palavras",
    async (status, codigo, frase) => {
      servir({ envios: [() => recusa(status, codigo)] });
      abrir();
      await consultar();
      const alerta = await screen.findByRole("alert");
      expect(alerta.textContent).toBe(frase);
      expect(alerta).toHaveFocus();
    },
  );

  it.each([
    [
      409,
      "historico_mudou",
      "O histórico de vendas mudou. Confira as contagens e peça a proposta de novo.",
    ],
    [404, "historico_inexistente", "Esse histórico não existe mais."],
    [404, "oferta_inexistente", "O histórico não tem vendas dessa oferta."],
  ])(
    "recusa %s %s avisa e lê o histórico de novo",
    async (status, codigo, frase) => {
      const servidor = servir({ envios: [() => recusa(status, codigo)] });
      abrir();
      await consultar();
      expect(await screen.findByText(frase)).toHaveFocus();
      await waitFor(() =>
        expect(
          servidor.leituras().filter((u) => u.endsWith("/proposta")),
        ).toHaveLength(2),
      );
      expect(
        servidor.leituras().filter((u) => u === "/api/icp/historico"),
      ).toHaveLength(2);
    },
  );

  it("cada critério proposto traz as contagens e as empresas que o sustentam", async () => {
    servir({ proposta: () => json({ ...PROPOSTA, ultima: COMPLETA }) });
    abrir();
    await screen.findByRole("button", { name: "Usar no formulário" });
    const proposta = within(cartao("Proposta"));
    expect(
      proposta.getAllByRole("heading", { level: 3 }).map((h) => h.textContent),
    ).toEqual([
      "Obrigatórios",
      "Impeditivos",
      "Opcionais",
      "Sem apoio suficiente",
      "Com as regras juntas",
    ]);
    expect(proposta.getByText("insuficiente")).toBeVisible();
    expect(cartao("Proposta")).toHaveTextContent(
      "feita pela IA (modelo-sintetico), com as regras h1.",
    );
    const [primeiro] = proposta.getAllByText(
      "Ganhos: 50 atendem, 12 não atendem, 8 sem dado. Perdidos: 10 atendem, 27 não atendem, 5 sem dado.",
    );
    expect(primeiro).toBeVisible();
    const empresas = proposta.getByRole("button", {
      name: "Empresas que atendem ao critério Estado: RJ",
    });
    expect(empresas).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(empresas);
    const itens = (name: string) =>
      within(proposta.getByRole("list", { name }))
        .getAllByRole("listitem")
        .map((li) => li.textContent);
    expect(itens("Ganhos que atendem")).toEqual([
      "Linha 2: exemplo-um.example",
      "Linha 3: exemplo-dois.example",
    ]);
    expect(itens("Perdidos que atendem")).toEqual([
      "Linha 7: 15.740.317/0001-31",
    ]);
    // Só a empresa que está na base tem página, na linha com site ou com CNPJ.
    expect(
      proposta
        .getAllByRole("link")
        .map((a) => [a.textContent, a.getAttribute("href")]),
    ).toEqual([
      ["Linha 3: exemplo-dois.example", "/empresas/c-2"],
      ["Linha 7: 15.740.317/0001-31", "/empresas/c-7"],
    ]);
  });

  it("diz cada critério proposto em palavras, e o botão leva a frase", async () => {
    const estranho = {
      ...FEITA.criterios[0],
      criterio: "campo_novo:um_de:x",
      papel: "opcional" as const,
      justificativa: null,
    };
    const criterios = [...FEITA.criterios, estranho];
    servir({
      proposta: () => json({ ...PROPOSTA, ultima: { ...FEITA, criterios } }),
    });
    abrir();
    await screen.findByRole("button", { name: "Usar no formulário" });
    const proposta = within(cartao("Proposta"));
    const item = (criterio: string) =>
      proposta.getByText(criterio, { selector: "code" }).parentElement;
    expect(item("uf:um_de:RJ")).toHaveTextContent(/^Estado: RJ uf:um_de:RJ$/);
    expect(item("campo_novo:um_de:x")).toHaveTextContent(
      /^campo_novo:um_de:x$/,
    );
    expect(
      proposta
        .getAllByRole("button", { name: /^Empresas que atendem/ })
        .map((b) => b.getAttribute("aria-label")),
    ).toEqual([
      "Empresas que atendem ao critério Estado: RJ",
      "Empresas que atendem ao critério campo_novo:um_de:x",
    ]);
  });

  it("antes de usar, mostra quantos passam com as regras juntas", async () => {
    const teste = {
      aviso: "insuficiente",
      ganhos: { total: 70, passam: 45, barrados: 17, sem_dado: 8 },
      perdidos: { total: 42, passam: 6, barrados: 31, sem_dado: 5 },
    };
    servir({
      proposta: () => json({ ...PROPOSTA, ultima: { ...COMPLETA, teste } }),
    });
    abrir();
    const tabela = await screen.findByRole("table", {
      name: "Teste da proposta no histórico",
    });
    expect(linhasDe(tabela)).toEqual([
      ["Situação", "Ganhos", "Perdidos"],
      ["Total", "70", "42"],
      ["Passam", "45", "6"],
      ["Barrados", "17", "31"],
      ["Sem dado", "8", "5"],
    ]);
    const proposta = within(cartao("Proposta"));
    expect(
      proposta.getByText("Amostra: 112 vendas (70 ganhos e 42 perdidos)."),
    ).toBeVisible();
    expect(proposta.getByText("amostra insuficiente")).toBeVisible();
    // Os números vêm antes do botão que leva a proposta ao formulário.
    expect(tabela.compareDocumentPosition(botao("Usar no formulário"))).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );
  });

  it("proposta sem nenhum ganho passando diz isso, e dá para salvar", async () => {
    const servidor = servir({
      envios: [
        () => json(respondida("nenhum_ganho_passa", null)),
        () => json(SALVO),
      ],
    });
    abrir();
    await consultar();
    expect(
      await screen.findByText(
        "A resposta da IA foi recusada: com as regras juntas, nenhum ganho passava. Nada foi salvo.",
      ),
    ).toHaveFocus();
    await salvarRascunho();
    expect(servidor.envios().map(([chamada]) => chamada)).toEqual([
      "POST /api/icp/historico/proposta",
      "POST /api/estrategia/icp/rascunho",
    ]);
  });
});

describe("usar no formulário", () => {
  const PRONTA =
    "A proposta está no formulário. Nada foi salvo: revise e salve o rascunho.";

  it("com as caixas vazias, preenche as três sem salvar nem ativar", async () => {
    const servidor = servir({
      estrategia: SEM_CLIENTE_IDEAL,
      proposta: () => json({ ...PROPOSTA, ultima: COMPLETA }),
    });
    abrir();
    await userEvent.click(
      await screen.findByRole("button", { name: "Usar no formulário" }),
    );
    expect(screen.getByText(PRONTA)).toHaveFocus();
    expect(caixa("Obrigatórios")).toHaveValue("uf:um_de:RJ");
    expect(caixa("Impeditivos")).toHaveValue("email:presente");
    expect(caixa("Opcionais")).toHaveValue("telefone:presente");
    expect(servidor.envios()).toEqual([]);
  });

  it("com texto nas caixas, confirma antes; cancelar mantém o que estava", async () => {
    const servidor = servir({
      proposta: () => json({ ...PROPOSTA, ultima: FEITA }),
    });
    abrir();
    const usar = await screen.findByRole("button", {
      name: "Usar no formulário",
    });
    await userEvent.click(usar);
    expect(
      screen.getByRole("form", {
        name: "Substituir o que está no formulário?",
      }),
    ).toBeVisible();
    expect(botao("Substituir")).toHaveFocus();
    await userEvent.click(botao("Cancelar"));
    expect(usar).toHaveFocus();
    expect(caixa("Obrigatórios")).toHaveValue("uf:um_de:SP");
    await userEvent.click(usar);
    await userEvent.click(botao("Substituir"));
    expect(screen.getByText(PRONTA)).toHaveFocus();
    expect(caixa("Obrigatórios")).toHaveValue("uf:um_de:RJ");
    expect(screen.queryByRole("form")).toBeNull();
    expect(servidor.envios()).toEqual([]);
  });

  it("proposta de um histórico que mudou não entra no formulário", async () => {
    let historico = HISTORICO;
    servir({
      historico: () => json({ ...LEITURA, historico }),
      proposta: () => json({ ...PROPOSTA, ultima: FEITA }),
      envios: [
        () => {
          historico = { ...HISTORICO, id: "h-2" };
          return recusa(409, "historico_mudou");
        },
      ],
    });
    abrir();
    await userEvent.click(
      await screen.findByRole("button", { name: "Usar no formulário" }),
    );
    expect(botao("Substituir")).toBeVisible();
    await consultar();
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "Substituir" })).toBeNull(),
    );
    expect(caixa("Obrigatórios")).toHaveValue("uf:um_de:SP");
  });
});

describe("o gesto que abre a confirmação não confirma", () => {
  /** Todo ato que gasta, apaga ou substitui: como se abre e quem confirma. */
  const ATOS = [
    ["pedir a proposta", "Pedir proposta à IA", "Pedir proposta"],
    ["remover o histórico", "Remover histórico", "Remover"],
    ["substituir o formulário", "Usar no formulário", "Substituir"],
  ] as const;
  const preparar = () =>
    servir({
      proposta: () => json({ ...PROPOSTA, ultima: FEITA }),
      envios: [() => adiada().promessa],
    });
  /** Quantos atos saíram: envios ao servidor e a troca do texto do formulário. */
  const atos = (servidor: ReturnType<typeof servir>) => {
    const { value } = caixa("Obrigatórios") as HTMLTextAreaElement;
    return servidor.envios().length + Number(value !== "uf:um_de:SP");
  };

  it.each(ATOS)(
    "para %s, Enter segurado só abre; um Enter novo confirma",
    async (_ato, abre) => {
      const servidor = preparar();
      abrir();
      (await screen.findByRole("button", { name: abre })).focus();
      await userEvent.keyboard("{Enter>8/}");
      expect(screen.getByRole("form")).toBeVisible();
      expect(atos(servidor)).toBe(0);
      await userEvent.keyboard("{Enter}");
      expect(atos(servidor)).toBe(1);
    },
  );

  it.each(ATOS)(
    "para %s, o segundo clique do duplo clique não confirma",
    async (_ato, abre, confirma) => {
      const servidor = preparar();
      abrir();
      await userEvent.click(await screen.findByRole("button", { name: abre }));
      fireEvent.click(botao(confirma), { detail: 2 });
      expect(atos(servidor)).toBe(0);
      await userEvent.click(botao(confirma));
      expect(atos(servidor)).toBe(1);
    },
  );

  it("na troca da planilha, clique e Enter repetidos não trocam", async () => {
    const servidor = preparar();
    abrir();
    fireEvent.change(await screen.findByLabelText("Trocar planilha"), {
      target: { files: [planilha("novas.csv")] },
    });
    const trocar = botao("Trocar");
    const repetido = { key: "Enter", repeat: true };
    expect(fireEvent.keyDown(trocar, repetido)).toBe(false);
    fireEvent.click(trocar, { detail: 2 });
    expect(atos(servidor)).toBe(0);
    await userEvent.click(trocar);
    expect(atos(servidor)).toBe(1);
  });
});

describe("teste no histórico", () => {
  it("ao lado de cada versão, compara ganhos e perdidos e cita as versões", async () => {
    const resposta = adiada();
    const servidor = servir({
      estrategia: COM_RASCUNHO,
      teste: () => resposta.promessa,
    });
    abrir();
    expect(
      await screen.findByRole("button", {
        name: "Testar no histórico a versão 2",
      }),
    ).toBeVisible();
    await userEvent.dblClick(botao("Testar no histórico a versão 1"));
    expect(screen.getByText("Testando…")).toBeVisible();
    resposta.resolver(json(TESTE));
    const tabela = await screen.findByRole("table", {
      name: "Teste da versão 1 no histórico",
    });
    expect(linhasDe(tabela)).toEqual([
      ["Situação", "Ganhos", "Perdidos"],
      ["Total", "70", "42"],
      ["Passam", "50", "10"],
      ["Barrados", "12", "27"],
      ["Sem dado", "8", "5"],
      ["Com posição na fila", "9", "2"],
      ["No topo (20 primeiros)", "6", "0"],
    ]);
    expect(
      screen.getByText("Amostra: 112 vendas (70 ganhos e 42 perdidos)."),
    ).toBeVisible();
    expect(
      screen.queryByText(/Falta o outro grupo|Nenhum ganho passa/),
    ).toBeNull();
    expect(
      screen.getByText(
        /Calculado com a versão 1 do cliente ideal, as regras h1, sem o cadastro público e a fila de .* \(pesos versão 2\)\./,
      ),
    ).toBeVisible();
    expect(servidor.leituras().filter((u) => u.includes("/teste"))).toEqual([
      "/api/icp/historico/teste?versao=1",
    ]);
  });

  it.each([
    ["sem_oferta", "estas vendas não têm oferta informada"],
    [
      "oferta_fora_do_portfolio",
      "a oferta do arquivo não corresponde a exatamente uma oferta do Portfólio",
    ],
    ["sem_ranking", "ainda não há fila ordenada para esta oferta"],
    [
      "ranking_de_outra_versao",
      "a fila atual foi ordenada com outra versão do cliente ideal",
    ],
  ])(
    "sem posição por %s, explica e não mostra a fila",
    async (motivo, frase) => {
      const semFila = { com_posicao: null, no_topo: null };
      servir({
        teste: () =>
          json({
            ...TESTE,
            ranking: null,
            motivo_sem_ranking: motivo,
            ganhos: { ...TESTE.ganhos, ...semFila },
            perdidos: { ...TESTE.perdidos, ...semFila },
          }),
      });
      abrir();
      await testar(1);
      expect(
        await screen.findByText(`Sem posição na fila: ${frase}.`),
      ).toBeVisible();
      expect(screen.queryByText("Com posição na fila")).toBeNull();
      expect(screen.getByText(/ e sem fila\./)).toBeVisible();
    },
  );

  it("avisa amostra pequena e cita o cadastro público", async () => {
    servir({
      teste: () =>
        json({ ...TESTE, aviso: "insuficiente", versao_catalogo: "2026-12" }),
    });
    abrir();
    await testar(1);
    expect(
      await screen.findByText(/o cadastro público 2026-12 e a fila de/),
    ).toBeVisible();
    expect(
      within(cartao("Cliente ideal")).getByText("amostra insuficiente"),
    ).toBeVisible();
  });

  it("testa o rascunho antes de ativar", async () => {
    const servidor = servir({
      estrategia: COM_RASCUNHO,
      teste: () => json({ ...TESTE, icp_versao: 2 }),
    });
    abrir();
    await testar(2);
    expect(
      await screen.findByRole("table", {
        name: "Teste da versão 2 no histórico",
      }),
    ).toBeVisible();
    expect(servidor.leituras().filter((u) => u.includes("/teste"))).toEqual([
      "/api/icp/historico/teste?versao=2",
    ]);
    expect(servidor.envios()).toEqual([]);
  });

  it.each([
    [18, 0, "perdido"],
    [0, 12, "ganho"],
  ])(
    "com %i ganhos e %i perdidos, mostra os totais e diz que falta o outro grupo",
    async (ganhos, perdidos, ausente) => {
      servir({
        teste: () =>
          json({
            ...TESTE,
            ganhos: soPassam(ganhos),
            perdidos: soPassam(perdidos),
          }),
      });
      abrir();
      await testar(1);
      expect(
        await screen.findByText(
          `Falta o outro grupo para comparar: não há nenhum ${ausente}.`,
        ),
      ).toBeVisible();
      expect(
        screen.getByText(
          `Amostra: ${ganhos + perdidos} vendas (${ganhos} ganhos e ${perdidos} perdidos).`,
        ),
      ).toBeVisible();
      expect(screen.queryByText(/Nenhum ganho passa/)).toBeNull();
    },
  );

  it("sem ganho nem perdido, o teste diz que não há nenhum dos dois", async () => {
    servir({
      teste: () =>
        json({ ...TESTE, ganhos: soPassam(0), perdidos: soPassam(0) }),
    });
    abrir();
    await testar(1);
    expect(
      await screen.findByText("Não há ganhos nem perdidos para comparar."),
    ).toBeVisible();
    expect(screen.queryByText(/Falta o outro grupo/)).toBeNull();
  });

  it("trocar de oferta limpa o teste da versão", async () => {
    servir({ historico: () => json(DUAS_OFERTAS) });
    abrir();
    await testar(1);
    await screen.findByRole("table", { name: /Teste da versão 1/ });
    await escolherOferta("Oferta sintética");
    expect(
      screen.queryByRole("table", { name: /Teste da versão 1/ }),
    ).toBeNull();
  });

  it("versão em que nenhum ganho passa diz isso, e dá para salvar", async () => {
    const servidor = servir({
      teste: () =>
        json({
          ...TESTE,
          ganhos: { ...TESTE.ganhos, passam: 0, barrados: 62 },
        }),
      envios: [() => json(SALVO)],
    });
    abrir();
    await testar(1);
    expect(
      await screen.findByText("Nenhum ganho passa com estas regras juntas."),
    ).toBeVisible();
    await salvarRascunho();
    expect(servidor.envios().map(([chamada]) => chamada)).toEqual([
      "POST /api/estrategia/icp/rascunho",
    ]);
  });

  it("recusa do teste aparece em palavras", async () => {
    servir({ teste: () => recusa(404, "versao_inexistente") });
    abrir();
    await testar(1);
    expect(
      await screen.findByText("Essa versão do cliente ideal não existe mais."),
    ).toBeVisible();
  });
});

describe("palavras da tela", () => {
  it("não usa ICP nem backtest, e diz token só como unidade do limite", async () => {
    servir({ proposta: () => json({ ...PROPOSTA, ultima: COMPLETA }) });
    abrir();
    await testar(1);
    await screen.findByRole("table", { name: /Teste da versão 1/ });
    await userEvent.click(
      await screen.findByRole("button", { name: "Pedir proposta à IA" }),
    );
    const rotulos = [...document.querySelectorAll("[aria-label]")].map((e) =>
      e.getAttribute("aria-label"),
    );
    const textos = [document.body.textContent, ...rotulos].join("\n");
    expect(textos).toContain("cliente ideal");
    expect(textos).not.toMatch(/\bicps?\b|backtest/i);
    expect(textos.replace(/75\.000 tokens/g, "")).not.toMatch(/token/i);
  });
});
