// A lista das empresas depois da confirmação (issue 357, critérios 3, 4 e 5): situação, gasto,
// páginas e o site que faltava. Cliente HTTP real, servidor falso com o contrato da issue 325.
import { fireEvent } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { adiavel } from "../test/execucoes";
import {
  abrirInvestigacao,
  acharTitulo,
  botao,
  linhaDe,
  passar,
  relogioFalso,
} from "../test/investigacao";
import { screen, userEvent, within } from "../test/render";
import {
  criarServidorDaInvestigacao,
  empresa,
  empresas,
  LIMITES_DE_3,
  ROTA_DA_PREVIA,
  ROTA_DO_PEDIDO,
  type ServidorDaInvestigacao,
  SITE_FORA_DO_AR,
} from "../test/servidorDaInvestigacao";
import { resposta } from "../test/servidorDeTarefas";

const MIB = 1024 * 1024;
const confirmado = (
  lista = empresas(3),
  extra: Parameters<typeof criarServidorDaInvestigacao>[1] = {},
) => criarServidorDaInvestigacao(lista, { limites: LIMITES_DE_3, ...extra });
const limite = () => screen.getByRole("region", { name: "Limite e gasto" });
const abrirSite = (n: number) =>
  userEvent.click(botao(`Informar o site de Empresa Exemplo 0${n}`));
const campo = () => screen.getByRole("textbox", { name: /^Site de/ });

async function abrirComRelogio(servidor: ServidorDaInvestigacao) {
  relogioFalso();
  abrirInvestigacao(servidor, { intervaloPadraoMs: 1000 });
  await passar(0);
  await passar(0);
}

afterEach(() => vi.useRealTimers());

describe("situação, gasto e limite", () => {
  it("mostra cada empresa com o lugar, a situação e o motivo, e soma o gasto", async () => {
    const servidor = confirmado([
      empresa(1, {
        estado: "rodando",
        sites: ["empresa-01.example.com"],
        gasto: { acoes: 2, bytes: 3 * MIB },
      }),
      empresa(2, {
        estado: "concluida",
        parada: { codigo: "sem_pistas", natureza: "fim_normal" },
        gasto: { acoes: 1, bytes: MIB / 2 },
      }),
      empresa(3, { sites: ["empresa-03.example.com"] }),
    ]);
    abrirInvestigacao(servidor);
    await acharTitulo("Limite e gasto");
    expect(screen.queryByRole("heading", { name: /^Confirme/ })).toBeNull();
    const primeira = linhaDe("Empresa Exemplo 01");
    expect(primeira.getByText("Município Sintético Alfa, RJ")).toBeVisible();
    expect(primeira.getByText("Em andamento")).toBeVisible();
    expect(
      linhaDe("Empresa Exemplo 02").getByText(
        "As fontes permitidas acabaram. Isto não reprova o Lead.",
      ),
    ).toBeVisible();
    expect(linhaDe("Empresa Exemplo 03").getByText("Na fila")).toBeVisible();
    const quadro = within(limite());
    expect(quadro.getByText("Gasto: 3 de 24")).toBeVisible();
    expect(quadro.getByText("Gasto: 3,5 MB de 30 MB")).toBeVisible();
    expect(quadro.getByText("Gasto: 0 de 600.000")).toBeVisible();
    expect(quadro.getByText("Não medido")).toBeVisible();
    expect(document.body).not.toHaveTextContent(/sem_pistas|inv-0|osm:/);
  });

  it("site fora do ar não aparece como fontes esgotadas, nem o contrário", async () => {
    const lido = { codigo: "sem_pistas", natureza: "fim_normal" };
    abrirInvestigacao(
      confirmado([
        empresa(1, SITE_FORA_DO_AR),
        empresa(2, { ...SITE_FORA_DO_AR, parada: lido }),
      ]),
    );
    await acharTitulo("Limite e gasto");
    const fora = linhaDe("Empresa Exemplo 01");
    expect(
      fora.getByText(
        "O site não respondeu. Isto não reprova a empresa. Você pode tentar de novo mais tarde.",
      ),
    ).toBeVisible();
    expect(fora.queryByText(/fontes permitidas acabaram/)).toBeNull();
    const lida = linhaDe("Empresa Exemplo 02");
    expect(lida.getByText(/^As fontes permitidas acabaram/)).toBeVisible();
    expect(lida.queryByText(/não respondeu/)).toBeNull();
    expect(document.body).not.toHaveTextContent(
      /retomar|site_nao_respondeu|sem_pistas/i,
    );
  });

  it("limite encerrado diz o que fazer; aberto não mostra o aviso", async () => {
    const aberto = abrirInvestigacao(confirmado());
    await acharTitulo("Limite e gasto");
    expect(screen.queryByText(/foi encerrado/)).toBeNull();
    aberto.unmount();
    abrirInvestigacao(confirmado(empresas(3), { fechado: true }));
    await acharTitulo("Limite e gasto");
    expect(within(limite()).getByText(/foi encerrado/)).toBeVisible();
  });

  it("anuncia a contagem por situação quando ela muda", async () => {
    const servidor = confirmado(empresas(2, { sites: ["empresa.example"] }));
    await abrirComRelogio(servidor);
    expect(screen.getByText("Na fila: 2.")).toHaveAttribute("role", "status");
    servidor.mudar(1, { estado: "rodando" });
    await passar(1000);
    expect(screen.getByText("Em andamento: 1. Na fila: 1.")).toHaveAttribute(
      "role",
      "status",
    );
  });

  it("todas terminadas, a lista para de ser relida; com uma aberta, continua", async () => {
    const parada = { codigo: "meta_atingida", natureza: "fim_normal" };
    const servidor = confirmado([
      empresa(1, { estado: "concluida", parada }),
      empresa(2, { estado: "rodando" }),
    ]);
    await abrirComRelogio(servidor);
    await passar(2000);
    expect(servidor.leiturasDaLista().length).toBe(3);
    servidor.mudar(2, { estado: "concluida", parada });
    await passar(5000);
    expect(servidor.leiturasDaLista().length).toBe(4);
  });
});

describe("critério 4: resposta incompleta ou nova não quebra a tela", () => {
  it.each([
    ["sem o bloco", undefined],
    ["bloco nulo", null],
    ["bloco de outro tipo", "texto"],
    ["bloco vazio", {}],
    [
      "campos trocados",
      {
        candidato: 3,
        aguardando: ["site"],
        meta: "cnpj",
        orcamento: { acoes: null, bytes: { limite: "10" } },
        parada: [],
      },
    ],
  ])("%s mostra o que sabe e diz o que falta", async (_, bloco) => {
    const servidor = confirmado([
      empresa(1, { estado: "rodando", bloco }),
      empresa(2, { estado: "rodando" }),
    ]);
    abrirInvestigacao(servidor);
    await acharTitulo("Limite e gasto");
    // O nome vem da prévia quando a resposta não o traz.
    expect(
      linhaDe("Empresa Exemplo 01").getByText("Em andamento"),
    ).toBeVisible();
    expect(
      linhaDe("Empresa Exemplo 02").getByText("Em andamento"),
    ).toBeVisible();
    expect(document.body).not.toHaveTextContent(/undefined|null|NaN|\[object/);
  });

  it("estado, espera e código novos têm frase própria, sem o código", async () => {
    const servidor = confirmado([
      empresa(1, { estado: "hibernando" }),
      empresa(2, {
        estado: "concluida",
        parada: { codigo: "motivo_novo", natureza: "natureza_nova" },
      }),
      empresa(3, {
        bloco: { aguardando: "meta_atingida", orcamento: { acoes: {} } },
      }),
    ]);
    abrirInvestigacao(servidor);
    await acharTitulo("Limite e gasto");
    expect(linhaDe(/01/).getByText("Situação não reconhecida")).toBeVisible();
    expect(linhaDe(/02/).getByText("Motivo não reconhecido.")).toBeVisible();
    expect(
      linhaDe(/03/).getByText(/que esta tela não reconhece/),
    ).toBeVisible();
    expect(document.body).not.toHaveTextContent(
      /hibernando|motivo_novo|natureza_nova|meta_atingida/,
    );
  });

  it("empresa sem id não aparece e a tela diz quantas são", async () => {
    const servidor = confirmado([
      empresa(1),
      empresa(2, { tarefa: { id: undefined } }),
    ]);
    abrirInvestigacao(servidor);
    await acharTitulo("Limite e gasto");
    expect(
      screen.getByText(/^1 empresa veio sem identificação e não aparece/),
    ).toBeVisible();
    expect(
      within(screen.getByRole("list")).getAllByRole("listitem"),
    ).toHaveLength(1);
  });

  it("confirmação sem um dos limites: não reabre a tela nem oferece o site", async () => {
    const servidor = confirmado();
    servidor.interceptar((_, caminho) =>
      caminho === ROTA_DO_PEDIDO
        ? resposta(200, { confirmado: { acoes: 24 } })
        : undefined,
    );
    abrirInvestigacao(servidor);
    await acharTitulo("Limite e gasto");
    expect(screen.queryByRole("button", { name: /^Informar/ })).toBeNull();
    expect(
      screen.getAllByText(/^Não dá para informar o site agora/),
    ).toHaveLength(3);
  });
});

describe("informar o site que faltava", () => {
  it.each([
    ["com a identidade no item", false],
    ["sem a identidade no item, pela execução da prévia", true],
  ])("%s, o pedido leva a empresa certa", async (_, semIdentidade) => {
    const servidor = confirmado(empresas(3), { semIdentidade });
    abrirInvestigacao(servidor);
    await acharTitulo("Limite e gasto");
    await abrirSite(2);
    await userEvent.type(campo(), "empresa-02.example.com{Enter}");
    await screen.findByText(/^Site de Empresa Exemplo 02 salvo/);
    expect(servidor.confirmacoes()).toEqual([
      {
        confirmacao_orcamento: LIMITES_DE_3,
        sites: [
          { identidade: "osm:node-02", dominios: ["empresa-02.example.com"] },
        ],
      },
    ]);
  });

  it("a prévia sem a execução liga a empresa pela identidade do item", async () => {
    const servidor = confirmado();
    const lida = await servidor.fetch(`${ROTA_DA_PREVIA}?tamanho=100`);
    const previa = await lida.json();
    for (const item of previa.itens) item.investigation_run_id = null;
    servidor.interceptar((_, caminho) =>
      caminho.startsWith(ROTA_DA_PREVIA) ? resposta(200, previa) : undefined,
    );
    abrirInvestigacao(servidor);
    await acharTitulo("Limite e gasto");
    expect(botao("Informar o site de Empresa Exemplo 03")).toBeVisible();
  });

  it("recarregada a página, usa os limites de `confirmado`, não os do gasto", async () => {
    const lista = empresas(1, {
      bloco: {
        candidato: { identidade: "osm:node-01" },
        aguardando: "site",
        orcamento: { acoes: { limite: 999 } },
      },
    });
    const limites = { acoes: 7, bytes: 20 * MIB, tokens: 5 };
    const servidor = confirmado(lista, { limites });
    abrirInvestigacao(servidor).unmount();
    abrirInvestigacao(servidor);
    await acharTitulo("Limite e gasto");
    await abrirSite(1);
    await userEvent.type(campo(), "empresa-01.example.com{Enter}");
    await screen.findByText(/^Site de Empresa Exemplo 01 salvo/);
    expect(servidor.confirmacoes()).toEqual([
      expect.objectContaining({ confirmacao_orcamento: limites }),
    ]);
  });

  it("site igual ao já gravado diz que nada mudou, mesmo com a investigação começada", async () => {
    const servidor = confirmado();
    abrirInvestigacao(servidor);
    await acharTitulo("Limite e gasto");
    await abrirSite(1);
    await userEvent.type(campo(), "empresa-01.example.com");
    servidor.mudar(1, { estado: "rodando", sites: ["empresa-01.example.com"] });
    await userEvent.click(botao(/^Salvar o site/));
    expect(
      await screen.findByText(
        "O site de Empresa Exemplo 01 já estava salvo. Nada mudou.",
      ),
    ).toHaveFocus();
  });

  it("repete o pedido com os mesmos limites e só o site novo, uma vez", async () => {
    const servidor = confirmado(
      [
        empresa(1, { dominio: "empresa-01.example.com" }),
        empresa(2, { sites: ["empresa-02.example.com"] }),
      ],
      { limites: { acoes: 7, bytes: 20 * MIB, tokens: 5 } },
    );
    abrirInvestigacao(servidor);
    await acharTitulo("Limite e gasto");
    expect(linhaDe(/01/).getByText("Aguardando o site")).toBeVisible();
    expect(linhaDe(/02/).queryByRole("button")).toBeNull();
    await abrirSite(1);
    expect(campo()).toHaveFocus();
    expect(campo()).toHaveValue("empresa-01.example.com");
    expect(campo()).toHaveAccessibleDescription(/^Sugestão do OpenStreetMap/);
    expect(servidor.confirmacoes()).toEqual([]);
    await userEvent.dblClick(botao(/^Salvar o site/));
    expect(
      await screen.findByText(
        "Site de Empresa Exemplo 01 salvo. Ela entra na fila.",
      ),
    ).toHaveFocus();
    expect(servidor.confirmacoes()).toEqual([
      {
        confirmacao_orcamento: { acoes: 7, bytes: 20 * MIB, tokens: 5 },
        sites: [
          { identidade: "osm:node-01", dominios: ["empresa-01.example.com"] },
        ],
      },
    ]);
    expect(await screen.findByText("Na fila: 2.")).toBeVisible();
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  it.each([
    ["", "Escreva o site da empresa."],
    ["empresa", "Falta o final do endereço, como .com ou .com.br."],
    ["pessoa@empresa.example", /parece um e-mail/],
  ])("recusa %j no campo, sem enviar", async (valor, frase) => {
    const servidor = confirmado(empresas(1));
    abrirInvestigacao(servidor);
    await acharTitulo("Limite e gasto");
    await abrirSite(1);
    if (valor) await userEvent.type(campo(), valor);
    await userEvent.click(botao(/^Salvar o site/));
    expect(campo()).toHaveAccessibleDescription(frase);
    expect(campo()).toHaveFocus();
    expect(servidor.confirmacoes()).toEqual([]);
  });

  it("Enter segurado no campo salva uma vez", async () => {
    const servidor = confirmado();
    abrirInvestigacao(servidor);
    await acharTitulo("Limite e gasto");
    await abrirSite(1);
    await userEvent.type(campo(), "empresa-01.example.com{Enter>5/}");
    await screen.findByText(/^Site de Empresa Exemplo 01 salvo/);
    expect(servidor.confirmacoes()).toHaveLength(1);
  });

  it("fechar sem salvar não envia e devolve o foco ao botão", async () => {
    const servidor = confirmado();
    abrirInvestigacao(servidor);
    await acharTitulo("Limite e gasto");
    await abrirSite(2);
    await userEvent.type(campo(), "empresa-02.example.com");
    await userEvent.click(botao("Fechar sem salvar"));
    expect(botao("Informar o site de Empresa Exemplo 02")).toHaveFocus();
    expect(servidor.confirmacoes()).toEqual([]);
  });

  it("a investigação já começou: mostra a frase da recusa e fecha quando a lista chega", async () => {
    const servidor = confirmado();
    abrirInvestigacao(servidor);
    await acharTitulo("Limite e gasto");
    await abrirSite(1);
    await userEvent.type(campo(), "empresa-01.example.com");
    servidor.mudar(1, { estado: "rodando", sites: ["outro-01.example.com"] });
    await userEvent.click(botao(/^Salvar o site/));
    const aviso = await screen.findByText(
      /^A situação da empresa mudou.*Confira a lista\.$/,
    );
    expect(aviso).toHaveFocus();
    expect(linhaDe(/01/).getByText("Em andamento")).toBeVisible();
  });

  it("falha do servidor mantém o que foi digitado e o foco no botão", async () => {
    const servidor = confirmado();
    abrirInvestigacao(servidor);
    await acharTitulo("Limite e gasto");
    await abrirSite(1);
    await userEvent.type(campo(), "empresa-01.example.com");
    servidor.interceptar((metodo) =>
      metodo === "POST"
        ? resposta(422, { detail: { codigo: "site_invalido", mensagem: "x" } })
        : undefined,
    );
    await userEvent.click(botao(/^Salvar o site/));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /O site não foi salvo\..*Um dos sites não foi aceito/,
    );
    expect(campo()).toHaveValue("empresa-01.example.com");
    expect(botao(/^Salvar o site/)).toHaveFocus();
  });

  it("a situação muda com o formulário aberto: fecha, avisa e nada sai", async () => {
    const servidor = confirmado();
    await abrirComRelogio(servidor);
    fireEvent.click(botao("Informar o site de Empresa Exemplo 01"));
    servidor.mudar(1, { estado: "cancelada" });
    await passar(1000);
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(
      screen.getByText(/^A situação da empresa mudou.*Nada foi enviado\.$/),
    ).toHaveFocus();
    expect(servidor.confirmacoes()).toEqual([]);
  });

  it("outra empresa muda: o formulário e o que foi digitado continuam", async () => {
    const servidor = confirmado();
    await abrirComRelogio(servidor);
    fireEvent.click(botao("Informar o site de Empresa Exemplo 01"));
    fireEvent.change(campo(), { target: { value: "empresa-01.example.com" } });
    servidor.mudar(2, { estado: "cancelada" });
    await passar(1000);
    expect(campo()).toHaveValue("empresa-01.example.com");
    expect(campo()).toHaveFocus();
  });

  it("com o pedido no ar, a mudança que ele mesmo fez não vira 'nada foi enviado'", async () => {
    const servidor = confirmado();
    await abrirComRelogio(servidor);
    fireEvent.click(botao("Informar o site de Empresa Exemplo 01"));
    fireEvent.change(campo(), { target: { value: "empresa-01.example.com" } });
    const espera = adiavel<Response | undefined>();
    servidor.interceptar((metodo) =>
      metodo === "POST" ? espera.promessa : undefined,
    );
    fireEvent.click(botao(/^Salvar o site/));
    servidor.mudar(1, { sites: ["empresa-01.example.com"] });
    await passar(1000);
    expect(botao(/^Salvando…/)).toBeDisabled();
    espera.resolver(resposta(200, { criada: false, sites_gravados: 1 }));
    await passar(0);
    expect(screen.getByText(/^Site de Empresa Exemplo 01 salvo/)).toBeVisible();
    expect(screen.queryByText(/Nada foi enviado/)).toBeNull();
    expect(servidor.confirmacoes()).toHaveLength(1);
  });
});

describe("páginas da lista (L-081, L-102, L-115)", () => {
  const sete = () =>
    confirmado(empresas(7, { sites: ["empresa.example"] }), { pagina: 3 });
  const nomes = () =>
    screen.getAllByRole("link", { name: /^Empresa/ }).map((l) => l.textContent);

  it("carrega página a página até o fim e então tira o botão", async () => {
    const servidor = sete();
    abrirInvestigacao(servidor);
    await screen.findByText("Mostrando 3 de 7 empresas.");
    await userEvent.click(botao("Carregar mais empresas"));
    await screen.findByText("Mostrando 6 de 7 empresas.");
    await userEvent.click(botao("Carregar mais empresas"));
    await screen.findByText("Mostrando 7 de 7 empresas.");
    expect(screen.queryByRole("button", { name: /^Carregar mais/ })).toBeNull();
    expect(new Set(nomes()).size).toBe(7);
  });

  it("dois cliques seguidos pedem uma página, não duas", async () => {
    abrirInvestigacao(sete());
    await screen.findByText("Mostrando 3 de 7 empresas.");
    await userEvent.dblClick(botao("Carregar mais empresas"));
    await screen.findByText("Mostrando 6 de 7 empresas.");
    expect(nomes()).toHaveLength(6);
  });

  it("a página pedida durante uma releitura não se perde", async () => {
    const servidor = sete();
    await abrirComRelogio(servidor);
    const espera = adiavel<undefined>();
    servidor.interceptar(() => espera.promessa);
    await passar(1000);
    fireEvent.click(botao("Carregar mais empresas"));
    expect(botao("Carregando…")).toHaveAttribute("aria-disabled", "true");
    servidor.interceptar(undefined);
    espera.resolver(undefined);
    await passar(0);
    expect(screen.getByText("Mostrando 6 de 7 empresas.")).toBeVisible();
    await passar(3000);
    expect(nomes()).toHaveLength(6);
  });

  it.each([
    ["a atualização automática", () => passar(3000)],
    [
      "Atualizar agora",
      async () => {
        fireEvent.click(botao("Atualizar agora"));
        await passar(0);
      },
    ],
  ])(
    "%s durante o pedido da página 2 não descarta a página",
    async (_, reler) => {
      const servidor = sete();
      await abrirComRelogio(servidor);
      const espera = adiavel<undefined>();
      servidor.interceptar((_, caminho) =>
        caminho.includes("depois=") ? espera.promessa : undefined,
      );
      fireEvent.click(botao("Carregar mais empresas"));
      await passar(0);
      await reler();
      expect(nomes()).toHaveLength(3);
      // Todas terminam enquanto a página 2 está no ar.
      for (let n = 1; n <= 7; n += 1)
        servidor.mudar(n, { estado: "concluida" });
      espera.resolver(undefined);
      await passar(0);
      await passar(2000);
      expect(nomes()).toHaveLength(6);
      expect(screen.getByText("Mostrando 6 de 7 empresas.")).toBeVisible();
      expect(screen.getByText("Terminada: 6.")).toBeVisible();
    },
  );

  it("falha na segunda página mantém a primeira e o botão; tentar de novo recupera", async () => {
    const servidor = sete();
    abrirInvestigacao(servidor);
    await screen.findByText("Mostrando 3 de 7 empresas.");
    servidor.interceptar((_, caminho) =>
      caminho.includes("depois=") ? resposta(500, {}) : undefined,
    );
    await userEvent.click(botao("Carregar mais empresas"));
    const aviso = await screen.findByRole("alert");
    expect(aviso).toHaveTextContent("Mostrando a última situação carregada.");
    expect(nomes()).toHaveLength(3);
    expect(botao("Carregar mais empresas")).toBeEnabled();
    servidor.interceptar(undefined);
    await userEvent.click(within(aviso).getByRole("button"));
    await screen.findByText("Mostrando 6 de 7 empresas.");
  });

  it("ciclo entre páginas avisa, mantém a lista e espera antes de tentar de novo", async () => {
    const servidor = sete();
    await abrirComRelogio(servidor);
    fireEvent.click(botao("Carregar mais empresas"));
    await passar(0);
    const antes = nomes();
    expect(new Set(antes).size).toBe(6);
    const pedidos: (string | null)[] = [];
    servidor.interceptar((_, caminho) => {
      if (!caminho.includes("/investigacoes?")) return;
      const depois = new URLSearchParams(caminho.split("?")[1]).get("depois");
      pedidos.push(depois);
      if (depois === "inv-06")
        return resposta(200, { itens: [], proximo: "inv-03", total: 7 });
    });
    fireEvent.click(botao("Carregar mais empresas"));
    await passar(999);
    expect(screen.getByRole("alert")).toHaveTextContent("página repetida");
    expect(pedidos).toEqual([null, "inv-03", "inv-06"]);
    expect(nomes()).toEqual(antes);
    servidor.interceptar(undefined);
    await passar(1);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(nomes()).toHaveLength(7);
    expect(new Set(nomes()).size).toBe(7);
  });

  it("um cursor que não anda vira erro, não um pedido sem fim", async () => {
    const servidor = sete();
    abrirInvestigacao(servidor);
    await screen.findByText("Mostrando 3 de 7 empresas.");
    servidor.interceptar((_, caminho) =>
      caminho.includes("depois=inv-03")
        ? resposta(200, { itens: [], proximo: "inv-03", total: 7 })
        : undefined,
    );
    await userEvent.click(botao("Carregar mais empresas"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /de um jeito que esta tela não conhece/,
    );
    expect(servidor.leiturasDaLista().length).toBeLessThan(5);
  });
});
