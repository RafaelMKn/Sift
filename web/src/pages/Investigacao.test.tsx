// Confirmar o limite e os sites (issue 357, critérios 1, 2 e 5), sobre o cliente HTTP real e um
// servidor falso com o contrato da issue 325.
import { fireEvent, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { adiavel } from "../test/execucoes";
import {
  abrirInvestigacao,
  acharTitulo,
  botao,
  passar,
  relogioFalso,
  revisarConfirmacao,
} from "../test/investigacao";
import { screen, userEvent, within } from "../test/render";
import {
  criarServidorDaInvestigacao,
  empresa,
  empresas,
  LIMITES_DE_3,
  ROTA_DO_PEDIDO,
  type ServidorDaInvestigacao,
} from "../test/servidorDaInvestigacao";
import { resposta } from "../test/servidorDeTarefas";

const MIB = 1024 * 1024;
const CONFIRMAR = "Confirmar limite e começar";
const campoDoSite = (n: number) =>
  screen.getByRole("textbox", { name: new RegExp(`^Site de .*0${n}$`) });
const naRevisao = () =>
  screen.getByRole("region", { name: "Revise e confirme" });

/** Segura o pedido de confirmação até o teste liberar; ao liberar, o servidor o atende. */
function segurarConfirmacao(servidor: ServidorDaInvestigacao) {
  const espera = adiavel<Response | undefined>();
  servidor.interceptar((metodo) =>
    metodo === "POST" ? espera.promessa : undefined,
  );
  return espera;
}

afterEach(() => vi.useRealTimers());

describe("critério 1: sem confirmar, o pedido não sai", () => {
  it("preencher e revisar não envia nada", async () => {
    const servidor = criarServidorDaInvestigacao();
    abrirInvestigacao(servidor);
    const usuario = await revisarConfirmacao();
    expect(
      within(naRevisao()).getByText(/Nada foi enviado até aqui/),
    ).toBeVisible();
    expect(
      within(naRevisao()).getByText(/confirmar não inicia leituras reais/i),
    ).toBeVisible();
    await usuario.click(botao("Voltar e mudar"));
    await acharTitulo("Confirme o limite e os sites");
    expect(screen.getByText(/leitor de sites está desligado/i)).toBeVisible();
    expect(servidor.confirmacoes()).toEqual([]);
    expect(servidor.chamadas.every((c) => c.metodo === "GET")).toBe(true);
  });

  it("confirmado, sai um pedido com os limites e só os sites preenchidos", async () => {
    const servidor = criarServidorDaInvestigacao();
    abrirInvestigacao(servidor);
    await acharTitulo("Confirme o limite e os sites");
    const usuario = userEvent.setup();
    await usuario.type(campoDoSite(2), "Empresa-02.example.com");
    await revisarConfirmacao(usuario);
    expect(
      within(naRevisao()).getByText(/2 empresas ficam aguardando o site/),
    ).toBeVisible();
    await usuario.click(botao(CONFIRMAR));
    expect(
      await screen.findByText(/^Limite confirmado\. As empresas com site/),
    ).toHaveFocus();
    expect(servidor.confirmacoes()).toEqual([
      {
        confirmacao_orcamento: LIMITES_DE_3,
        sites: [
          { identidade: "osm:node-02", dominios: ["empresa-02.example.com"] },
        ],
      },
    ]);
    expect(
      await screen.findByText("Aguardando o site: 2. Na fila: 1."),
    ).toBeVisible();
  });

  it("duplo clique com resposta na hora envia uma vez", async () => {
    const servidor = criarServidorDaInvestigacao();
    abrirInvestigacao(servidor);
    const usuario = await revisarConfirmacao();
    await usuario.dblClick(botao(CONFIRMAR));
    await screen.findByText(/^Limite confirmado/);
    expect(servidor.confirmacoes()).toHaveLength(1);
  });

  it("cliques com o pedido no ar não mandam outro", async () => {
    const servidor = criarServidorDaInvestigacao();
    const espera = segurarConfirmacao(servidor);
    abrirInvestigacao(servidor);
    const usuario = await revisarConfirmacao();
    await usuario.click(botao(CONFIRMAR));
    const enviando = botao("Confirmando…");
    expect(enviando).toBeDisabled();
    expect(botao("Voltar e mudar")).toBeDisabled();
    fireEvent.click(enviando);
    fireEvent.click(enviando);
    espera.resolver(undefined);
    await screen.findByText(/^Limite confirmado/);
    expect(servidor.confirmacoes()).toHaveLength(1);
  });

  it("Enter segurado desde o formulário não confirma; na confirmação, vale uma vez", async () => {
    const servidor = criarServidorDaInvestigacao();
    abrirInvestigacao(servidor);
    await acharTitulo("Confirme o limite e os sites");
    const usuario = userEvent.setup();
    campoDoSite(1).focus();
    await usuario.keyboard("{Enter>5/}");
    expect(await acharTitulo("Revise e confirme")).toHaveFocus();
    expect(servidor.confirmacoes()).toEqual([]);
    botao(CONFIRMAR).focus();
    await usuario.keyboard("{Enter>5/}");
    await screen.findByText(/^Limite confirmado/);
    expect(servidor.confirmacoes()).toHaveLength(1);
  });

  it.each([
    [0, /já estava confirmado\. Nenhuma investigação nova foi criada/],
    [1, /já estava confirmado\. Os sites novos foram salvos/],
  ])(
    "repetir uma confirmação igual, com %i site gravado, diz o que mudou",
    async (sites_gravados, frase) => {
      const servidor = criarServidorDaInvestigacao();
      servidor.interceptar((metodo) =>
        metodo === "POST"
          ? resposta(200, { criada: false, sites_gravados })
          : undefined,
      );
      abrirInvestigacao(servidor);
      const usuario = await revisarConfirmacao();
      await usuario.click(botao(CONFIRMAR));
      expect(await screen.findByText(frase)).toBeVisible();
    },
  );
});

describe("sem a sugestão do servidor, não dá para confirmar", () => {
  const semBotao = () =>
    expect(
      screen.queryByRole("button", { name: /^(Revisar|Confirmar)/ }),
    ).toBeNull();
  /** Troca só a leitura da sugestão. */
  const comLeitura = (
    servidor: ServidorDaInvestigacao,
    trocar: () => Response | Promise<undefined>,
  ) =>
    servidor.interceptar((metodo, caminho) =>
      metodo === "GET" && caminho === ROTA_DO_PEDIDO ? trocar() : undefined,
    );

  it("carregando, não há botão; quando ela chega, confirma e envia uma vez", async () => {
    const servidor = criarServidorDaInvestigacao();
    const espera = adiavel<undefined>();
    comLeitura(servidor, () => espera.promessa);
    abrirInvestigacao(servidor);
    expect(
      await screen.findByText("Carregando a situação das empresas…"),
    ).toBeVisible();
    semBotao();
    espera.resolver(undefined);
    const usuario = await revisarConfirmacao();
    await usuario.click(botao(CONFIRMAR));
    await screen.findByText(/^Limite confirmado/);
    expect(servidor.confirmacoes()).toHaveLength(1);
  });

  it.each([
    [
      "a leitura falha",
      503,
      { detail: { codigo: "investigacao_indisponivel" } },
    ],
    ["a resposta vem sem a sugestão", 200, { candidatos: 3, confirmado: null }],
    ["a sugestão vem sem um limite", 200, { sugestao: { acoes: 24 } }],
  ])("%s: mostra o erro e tenta de novo", async (_, status, corpo) => {
    const servidor = criarServidorDaInvestigacao();
    comLeitura(servidor, () => resposta(status, corpo));
    abrirInvestigacao(servidor);
    const aviso = await screen.findByRole("alert");
    semBotao();
    expect(screen.queryByRole("textbox")).toBeNull();
    servidor.interceptar(undefined);
    await userEvent.click(within(aviso).getByRole("button"));
    await acharTitulo("Confirme o limite e os sites");
    expect(screen.getByLabelText("Ações")).toHaveValue("24");
    expect(servidor.confirmacoes()).toEqual([]);
  });

  it.each([
    ["falha", 503, {}],
    ["sem sugestão", 200, { candidatos: 3, confirmado: null }],
    ["incompleta", 200, { sugestao: { acoes: 24 } }],
  ])(
    "releitura %s impede envio até revalidar o rascunho",
    async (_, status, corpo) => {
      const servidor = criarServidorDaInvestigacao();
      relogioFalso();
      abrirInvestigacao(servidor, { intervaloPadraoMs: 1000 });
      await passar(0);
      await passar(0);
      fireEvent.change(campoDoSite(1), { target: { value: "a.example.com" } });
      fireEvent.change(screen.getByLabelText("Ações"), {
        target: { value: "7" },
      });
      fireEvent.click(botao("Revisar antes de confirmar"));
      botao(CONFIRMAR).focus();
      comLeitura(servidor, () => resposta(status, corpo));
      await passar(1000);
      semBotao();
      expect(screen.getByRole("alert")).toBeVisible();
      expect(servidor.confirmacoes()).toEqual([]);
      servidor.interceptar(undefined);
      fireEvent.click(botao("Tentar de novo"));
      await passar(0);
      expect(campoDoSite(1)).toHaveValue("a.example.com");
      expect(screen.getByLabelText("Ações")).toHaveValue("7");
      fireEvent.click(botao("Revisar antes de confirmar"));
      fireEvent.click(botao(CONFIRMAR));
      await passar(0);
      expect(servidor.confirmacoes()).toEqual([
        {
          confirmacao_orcamento: { ...LIMITES_DE_3, acoes: 7 },
          sites: [{ identidade: "osm:node-01", dominios: ["a.example.com"] }],
        },
      ]);
    },
  );

  it.each([503, 200])(
    "formulário aberto: releitura %i sem sugestão e recuperação com teto menor",
    async (status) => {
      const servidor = criarServidorDaInvestigacao();
      relogioFalso();
      abrirInvestigacao(servidor, { intervaloPadraoMs: 1000 });
      await passar(0);
      await passar(0);
      const campo = screen.getByLabelText("Ações");
      fireEvent.change(campo, { target: { value: "10" } });
      fireEvent.change(campoDoSite(1), { target: { value: "a.example.com" } });
      comLeitura(servidor, () =>
        resposta(status, { candidatos: 3, confirmado: null }),
      );
      await passar(1000);
      expect(campoDoSite(1)).toHaveValue("a.example.com");
      expect(campo).toHaveValue("10");
      semBotao();
      fireEvent.submit(campo.closest("form") as HTMLFormElement);
      semBotao();
      expect(servidor.confirmacoes()).toEqual([]);
      comLeitura(servidor, () =>
        resposta(200, {
          candidatos: 3,
          sugestao: { ...LIMITES_DE_3, acoes: 9 },
        }),
      );
      fireEvent.click(botao("Tentar de novo"));
      await passar(0);
      expect(campo).toHaveValue("10");
      expect(campoDoSite(1)).toHaveValue("a.example.com");
      fireEvent.click(botao("Revisar antes de confirmar"));
      expect(campo).toBeInvalid();
      expect(campo).toHaveAccessibleDescription(/O máximo é 9/);
      expect(servidor.confirmacoes()).toEqual([]);
    },
  );

  it("um teto menor durante a revisão exige corrigir os limites", async () => {
    const servidor = criarServidorDaInvestigacao();
    relogioFalso();
    abrirInvestigacao(servidor, { intervaloPadraoMs: 1000 });
    await passar(0);
    await passar(0);
    fireEvent.click(botao("Revisar antes de confirmar"));
    comLeitura(servidor, () =>
      resposta(200, {
        candidatos: 3,
        sugestao: { ...LIMITES_DE_3, acoes: 7, tokens: 0 },
      }),
    );
    await passar(1000);
    expect(screen.queryByRole("button", { name: CONFIRMAR })).toBeNull();
    const acoes = screen.getByLabelText("Ações");
    expect(acoes).toHaveValue("24");
    fireEvent.click(botao("Revisar antes de confirmar"));
    expect(acoes).toHaveAccessibleDescription(/O máximo é 7/);
    expect(servidor.confirmacoes()).toEqual([]);
    fireEvent.change(acoes, { target: { value: "7" } });
    const tokens = screen.getByLabelText("Tokens de IA");
    expect(tokens).not.toHaveAttribute("readonly");
    fireEvent.change(tokens, { target: { value: "0" } });
    fireEvent.click(botao("Revisar antes de confirmar"));
    fireEvent.click(botao(CONFIRMAR));
    await passar(0);
    expect(servidor.confirmacoes()).toEqual([
      {
        confirmacao_orcamento: { ...LIMITES_DE_3, acoes: 7, tokens: 0 },
        sites: [],
      },
    ]);
  });
});

describe("tokens em zero são uma escolha visível", () => {
  const AVISO = /não vai sugerir oportunidades com IA nesta prospecção/;

  it("a IA sem limite de gasto dá zero: diz por quê e avisa antes de confirmar", async () => {
    const servidor = criarServidorDaInvestigacao(undefined, { ia: false });
    abrirInvestigacao(servidor);
    await acharTitulo("Confirme o limite e os sites");
    const tokens = screen.getByLabelText("Tokens de IA");
    expect(tokens).toHaveValue("0");
    expect(tokens).toHaveAttribute("readonly");
    expect(tokens).toHaveAccessibleDescription(/não aceita limite de gasto/);
    await revisarConfirmacao();
    expect(within(naRevisao()).getByText(AVISO)).toBeVisible();
    expect(servidor.confirmacoes()).toEqual([]);
  });

  it("com tokens o aviso não aparece; reduzidos a zero, aparece", async () => {
    const servidor = criarServidorDaInvestigacao();
    abrirInvestigacao(servidor);
    const usuario = await revisarConfirmacao();
    expect(within(naRevisao()).getByText("até 600.000")).toBeVisible();
    expect(screen.queryByText(AVISO)).toBeNull();
    await usuario.click(botao("Voltar e mudar"));
    await usuario.clear(screen.getByLabelText("Tokens de IA"));
    await usuario.type(screen.getByLabelText("Tokens de IA"), "0");
    await revisarConfirmacao(usuario);
    expect(within(naRevisao()).getByText(AVISO)).toBeVisible();
    await usuario.click(botao(CONFIRMAR));
    await screen.findByText(/^Limite confirmado/);
    expect(servidor.confirmacoes()).toEqual([
      expect.objectContaining({
        confirmacao_orcamento: { ...LIMITES_DE_3, tokens: 0 },
      }),
    ]);
  });
});

describe("falha ao confirmar", () => {
  it("sem resposta do servidor, diz o erro, devolve o foco e deixa tentar de novo", async () => {
    const servidor = criarServidorDaInvestigacao();
    abrirInvestigacao(servidor);
    const usuario = await revisarConfirmacao();
    servidor.interceptar((metodo) => {
      if (metodo === "POST") throw new TypeError("sem rede");
      return undefined;
    });
    await usuario.click(botao(CONFIRMAR));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Não foi possível falar com o servidor.",
    );
    expect(botao(CONFIRMAR)).toHaveFocus();
    expect(screen.queryByText(/Nada foi enviado/)).toBeNull();
    servidor.interceptar(undefined);
    await usuario.keyboard("{Enter}");
    await screen.findByText(/^Limite confirmado/);
    expect(servidor.confirmacoes()).toHaveLength(2);
    expect(servidor.confirmacoes()[1]).toEqual(servidor.confirmacoes()[0]);
  });

  it("limite já confirmado com outros números fecha a confirmação e mostra o que vale", async () => {
    const servidor = criarServidorDaInvestigacao();
    abrirInvestigacao(servidor);
    const usuario = await revisarConfirmacao();
    servidor.gravado.limites = { acoes: 5, bytes: 20 * MIB, tokens: 0 };
    await usuario.click(botao(CONFIRMAR));
    const aviso = await screen.findByText(
      /já está confirmado, e a confirmação foi fechada\. Confira os números/,
    );
    expect(aviso).toHaveFocus();
    expect(aviso).not.toHaveTextContent("Nada foi enviado");
    expect(screen.getByText("Gasto: 0 de 5")).toBeVisible();
  });

  it.each([
    [404, "prospeccao_inexistente", /não existe neste Workspace/],
    [409, "prospeccao_nao_selecionada", /ainda não foram escolhidas/],
    [409, "investigacao_ja_iniciada", /já começou/],
    [422, "orcamento_invalido", /O limite não foi aceito/],
    [422, "site_invalido", /Um dos sites não foi aceito/],
    [422, "candidato_nao_selecionado", /não foi escolhida/],
    [503, "investigacao_indisponivel", /não está disponível/],
    [418, "codigo_novo", /não conhece/],
  ])("%i %s vira uma frase, sem o código", async (status, codigo, frase) => {
    const servidor = criarServidorDaInvestigacao();
    abrirInvestigacao(servidor);
    const usuario = await revisarConfirmacao();
    servidor.interceptar((metodo) =>
      metodo === "POST"
        ? resposta(status, { detail: { codigo, mensagem: "TEXTO-INTERNO" } })
        : undefined,
    );
    await usuario.click(botao(CONFIRMAR));
    expect(await screen.findByRole("alert")).toHaveTextContent(frase);
    expect(document.body).not.toHaveTextContent(codigo);
    expect(document.body).not.toHaveTextContent("TEXTO-INTERNO");
  });
});

describe("critério 2: domínio inválido é recusado na tela, ao lado do campo", () => {
  it.each(["com.br", "COM.BR.", "co.uk", "med.br"])(
    "sufixo isolado %s fica no campo até ser corrigido",
    async (sufixo) => {
      const servidor = criarServidorDaInvestigacao();
      abrirInvestigacao(servidor);
      await acharTitulo("Confirme o limite e os sites");
      const campo = campoDoSite(1);
      const usuario = userEvent.setup();
      await usuario.type(campo, sufixo);
      await usuario.keyboard("{Enter}");
      expect(campo).toBeInvalid();
      expect(campo).toHaveAccessibleDescription(/Falta o nome do site/);
      expect(screen.queryByRole("button", { name: CONFIRMAR })).toBeNull();
      expect(servidor.confirmacoes()).toEqual([]);
      await usuario.clear(campo);
      await usuario.type(campo, `example.${sufixo}`);
      await revisarConfirmacao(usuario);
      await usuario.click(botao(CONFIRMAR));
      expect(servidor.confirmacoes()).toHaveLength(1);
    },
  );

  it("não avança, liga a frase ao campo e leva o foco pelo resumo", async () => {
    const servidor = criarServidorDaInvestigacao();
    abrirInvestigacao(servidor);
    await acharTitulo("Confirme o limite e os sites");
    const usuario = userEvent.setup();
    await usuario.type(
      campoDoSite(1),
      "https://empresa-01.example.com/contato",
    );
    await usuario.type(campoDoSite(3), "empresa-03.example.com");
    await usuario.click(botao("Revisar antes de confirmar"));
    const resumo = await screen.findByRole("alert");
    expect(resumo).toHaveFocus();
    expect(resumo).toHaveTextContent("Corrija 1 campo antes de continuar.");
    expect(campoDoSite(1)).toBeInvalid();
    expect(campoDoSite(1)).toHaveAccessibleDescription(
      /Escreva só o endereço do site/,
    );
    expect(campoDoSite(3)).not.toHaveAccessibleDescription(/Escreva só/);
    await usuario.click(within(resumo).getByRole("link"));
    expect(campoDoSite(1)).toHaveFocus();
    await usuario.clear(campoDoSite(1));
    await usuario.type(campoDoSite(1), "empresa-01.example.com");
    expect(campoDoSite(1)).toBeValid();
    await revisarConfirmacao(usuario);
    expect(servidor.confirmacoes()).toEqual([]);
  });

  it("aceita até três sites por empresa e recusa o segundo inválido", async () => {
    const servidor = criarServidorDaInvestigacao(empresas(1));
    abrirInvestigacao(servidor);
    await acharTitulo("Confirme o limite e os sites");
    const usuario = userEvent.setup();
    await usuario.type(campoDoSite(1), "empresa-01.example.com");
    await usuario.click(botao(/^Adicionar outro site/));
    const segundo = screen.getByRole("textbox", { name: /^Site 2/ });
    expect(segundo).toHaveFocus();
    await usuario.type(segundo, "192.0.2.10");
    await usuario.click(botao(/^Adicionar outro site/));
    expect(
      screen.queryByRole("button", { name: /^Adicionar outro site/ }),
    ).toBeNull();
    await usuario.click(botao("Revisar antes de confirmar"));
    expect(segundo).toHaveAccessibleDescription(/número de IP não serve/);
    expect(campoDoSite(1)).toBeValid();
    await usuario.clear(segundo);
    await usuario.type(segundo, "loja.empresa-01.example.com");
    await revisarConfirmacao(usuario);
    await usuario.click(botao(CONFIRMAR));
    await screen.findByText(/^Limite confirmado/);
    expect(servidor.confirmacoes()).toEqual([
      expect.objectContaining({
        sites: [
          {
            identidade: "osm:node-01",
            dominios: ["empresa-01.example.com", "loja.empresa-01.example.com"],
          },
        ],
      }),
    ]);
  });
});

describe("site sugerido", () => {
  const comSugestao = () =>
    criarServidorDaInvestigacao([
      empresa(1, { dominio: "empresa-01.example.com" }),
      empresa(2, { dominio: "empresa-02.example.com", fonte: "rfb" }),
      empresa(3),
    ]);

  it("vem preenchido com a origem escrita, e só depois de conferido segue", async () => {
    const servidor = comSugestao();
    abrirInvestigacao(servidor);
    await acharTitulo("Confirme o limite e os sites");
    expect(campoDoSite(1)).toHaveValue("empresa-01.example.com");
    expect(campoDoSite(1)).toHaveAccessibleDescription(
      "Sugestão do OpenStreetMap. Confirme ou troque.",
    );
    expect(campoDoSite(2)).toHaveAccessibleDescription(
      "Sugestão da busca de empresas. Confirme ou troque.",
    );
    expect(campoDoSite(3)).toHaveValue("");
    expect(campoDoSite(3)).not.toHaveAccessibleDescription();
    const usuario = userEvent.setup();
    await usuario.click(botao("Revisar antes de confirmar"));
    const caixa = screen.getByRole("checkbox", {
      name: /^Conferi os 2 sites sugeridos/,
    });
    expect(caixa).toHaveAccessibleDescription(/Confira os sites sugeridos/);
    await usuario.click(caixa);
    await revisarConfirmacao(usuario);
    await usuario.click(botao(CONFIRMAR));
    await screen.findByText(/^Limite confirmado/);
    expect(servidor.confirmacoes()).toEqual([
      expect.objectContaining({
        sites: [
          { identidade: "osm:node-01", dominios: ["empresa-01.example.com"] },
          { identidade: "osm:node-02", dominios: ["empresa-02.example.com"] },
        ],
      }),
    ]);
  });

  it("trocada ou apagada, a origem some e a conferência deixa de ser pedida", async () => {
    const servidor = comSugestao();
    abrirInvestigacao(servidor);
    await acharTitulo("Confirme o limite e os sites");
    const usuario = userEvent.setup();
    await usuario.clear(campoDoSite(1));
    await usuario.clear(campoDoSite(2));
    await usuario.type(campoDoSite(2), "outra.example.com");
    expect(screen.queryByText(/^Sugestão d/)).toBeNull();
    expect(screen.queryByRole("checkbox")).toBeNull();
    await revisarConfirmacao(usuario);
    expect(servidor.confirmacoes()).toEqual([]);
  });
});

describe("limite de gasto", () => {
  it("mostra a sugestão do servidor e aceita reduzir", async () => {
    const servidor = criarServidorDaInvestigacao();
    abrirInvestigacao(servidor);
    await acharTitulo("Confirme o limite e os sites");
    expect(screen.getByLabelText("Ações")).toHaveValue("24");
    expect(screen.getByLabelText("Dados, em MB")).toHaveValue("30");
    expect(screen.getByLabelText("Tokens de IA")).toHaveValue("600000");
    const usuario = userEvent.setup();
    await usuario.clear(screen.getByLabelText("Ações"));
    await usuario.type(screen.getByLabelText("Ações"), "3");
    await usuario.clear(screen.getByLabelText("Dados, em MB"));
    await usuario.type(screen.getByLabelText("Dados, em MB"), "5");
    await revisarConfirmacao(usuario);
    expect(
      within(naRevisao()).getByText(
        /menor do que o sugerido para uma empresa, 10 MB\./,
      ),
    ).toBeVisible();
    await usuario.click(botao(CONFIRMAR));
    await screen.findByText(/^Limite confirmado/);
    expect(servidor.confirmacoes()).toEqual([
      expect.objectContaining({
        confirmacao_orcamento: { ...LIMITES_DE_3, acoes: 3, bytes: 5 * MIB },
      }),
    ]);
  });

  it("não aceita aumentar nem zerar, com a frase no campo", async () => {
    const servidor = criarServidorDaInvestigacao();
    abrirInvestigacao(servidor);
    await acharTitulo("Confirme o limite e os sites");
    const usuario = userEvent.setup();
    await usuario.clear(screen.getByLabelText("Ações"));
    await usuario.type(screen.getByLabelText("Ações"), "25");
    await usuario.clear(screen.getByLabelText("Dados, em MB"));
    await usuario.type(screen.getByLabelText("Dados, em MB"), "0");
    await usuario.click(botao("Revisar antes de confirmar"));
    expect(screen.getByLabelText("Ações")).toHaveAccessibleDescription(
      /O máximo é 24\. Você pode reduzir, não aumentar\./,
    );
    expect(screen.getByLabelText("Dados, em MB")).toHaveAccessibleDescription(
      /número inteiro de 1 a 30/,
    );
    expect(
      screen.queryByRole("heading", { name: "Revise e confirme" }),
    ).toBeNull();
  });
});

describe("a situação muda com a confirmação aberta (L-110)", () => {
  async function abrirComRelogio(servidor: ServidorDaInvestigacao) {
    relogioFalso();
    abrirInvestigacao(servidor, { intervaloPadraoMs: 1000 });
    await passar(0);
    await passar(0);
    fireEvent.click(botao("Revisar antes de confirmar"));
    expect(naRevisao()).toBeVisible();
  }

  it("confirmado em outro lugar, fecha sem enviar e leva o foco ao aviso", async () => {
    const servidor = criarServidorDaInvestigacao();
    await abrirComRelogio(servidor);
    servidor.gravado.limites = LIMITES_DE_3;
    await passar(1000);
    expect(screen.queryByRole("button", { name: CONFIRMAR })).toBeNull();
    expect(
      screen.getByText(/já está confirmado.*Nada foi enviado desta tela/),
    ).toHaveFocus();
    expect(servidor.confirmacoes()).toEqual([]);
  });

  it("sem mudança, continua aberta e o foco não se move", async () => {
    const servidor = criarServidorDaInvestigacao();
    await abrirComRelogio(servidor);
    botao(CONFIRMAR).focus();
    await passar(3000);
    expect(servidor.leiturasDaLista().length).toBeGreaterThan(2);
    expect(botao(CONFIRMAR)).toHaveFocus();
  });

  it("com o pedido no ar, espera a resposta dele em vez de dizer que nada saiu", async () => {
    const servidor = criarServidorDaInvestigacao();
    await abrirComRelogio(servidor);
    const espera = segurarConfirmacao(servidor);
    fireEvent.click(botao(CONFIRMAR));
    servidor.gravado.limites = LIMITES_DE_3;
    await passar(2000);
    expect(botao("Confirmando…")).toBeDisabled();
    espera.resolver(undefined);
    await passar(0);
    expect(screen.getByText(/^Este limite já estava confirmado/)).toBeVisible();
    expect(screen.queryByText(/Nada foi enviado/)).toBeNull();
    expect(servidor.confirmacoes()).toHaveLength(1);
  });

  it("empresa cancelada em outro lugar sai da confirmação e do pedido", async () => {
    const servidor = criarServidorDaInvestigacao([
      empresa(1, { dominio: "empresa-01.example.com" }),
      empresa(2, { dominio: "empresa-02.example.com" }),
    ]);
    relogioFalso();
    abrirInvestigacao(servidor, { intervaloPadraoMs: 1000 });
    await passar(0);
    await passar(0);
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(botao("Revisar antes de confirmar"));
    servidor.mudar(1, { estado: "cancelada" });
    await passar(1000);
    expect(
      screen.getByText(
        "A situação de 1 empresa mudou, e ela saiu desta confirmação.",
      ),
    ).toBeVisible();
    fireEvent.click(botao(CONFIRMAR));
    await passar(0);
    expect(servidor.confirmacoes()).toEqual([
      expect.objectContaining({
        sites: [
          { identidade: "osm:node-02", dominios: ["empresa-02.example.com"] },
        ],
      }),
    ]);
  });
});

describe("carregamento, erro e vazio", () => {
  it("diz que carrega e põe o foco no título", async () => {
    const servidor = criarServidorDaInvestigacao();
    abrirInvestigacao(servidor);
    expect(screen.getByRole("status")).toHaveTextContent(
      "Carregando as empresas escolhidas…",
    );
    expect(
      screen.getByRole("heading", {
        level: 1,
        name: "Investigação das empresas",
      }),
    ).toHaveFocus();
    await acharTitulo("Confirme o limite e os sites");
  });

  it.each([
    ["as empresas escolhidas", "/api/prospeccoes/prosp-1"],
    ["a situação das empresas", "/investigacoes"],
  ])(
    "falha ao carregar %s mostra o erro e tenta de novo",
    async (nome, rota) => {
      const servidor = criarServidorDaInvestigacao();
      servidor.interceptar((_, caminho) =>
        caminho.split("?")[0].endsWith(rota)
          ? resposta(500, { detail: "TEXTO-INTERNO" })
          : undefined,
      );
      abrirInvestigacao(servidor);
      const aviso = await screen.findByRole("alert");
      expect(aviso).toHaveTextContent(`Não foi possível carregar ${nome}.`);
      expect(document.body).not.toHaveTextContent("TEXTO-INTERNO");
      servidor.interceptar(undefined);
      await userEvent.click(within(aviso).getByRole("button"));
      await acharTitulo("Confirme o limite e os sites");
      expect(screen.queryByRole("alert")).toBeNull();
    },
  );

  it("sem seleção, manda escolher as empresas e não pede a lista", async () => {
    const servidor = criarServidorDaInvestigacao(empresas(2), {
      estado: "previa_pronta",
    });
    abrirInvestigacao(servidor);
    await acharTitulo("Nenhuma empresa escolhida");
    expect(
      screen.getByRole("link", { name: "Ir para Prospectar" }),
    ).toHaveAttribute("href", "/prospectar");
    expect(servidor.leiturasDaLista()).toEqual([]);
  });

  it("sem o limite confirmado e sem o bloco no item, ainda oferece a confirmação", async () => {
    abrirInvestigacao(
      criarServidorDaInvestigacao(empresas(2, { bloco: undefined })),
    );
    await acharTitulo("Confirme o limite e os sites");
  });

  it("lista vazia tem texto próprio, sem oferecer a confirmação", async () => {
    const servidor = criarServidorDaInvestigacao();
    servidor.interceptar((_, caminho) =>
      caminho.includes("/investigacoes")
        ? resposta(200, { itens: [], proximo: null, total: 0 })
        : undefined,
    );
    abrirInvestigacao(servidor);
    await acharTitulo("Nenhuma empresa na lista");
    expect(screen.queryByRole("button", { name: /^Revisar/ })).toBeNull();
  });

  it("não envia nome, site nem id fora do pedido, e o caminho só leva o id", async () => {
    const servidor = criarServidorDaInvestigacao();
    abrirInvestigacao(servidor);
    const usuario = await revisarConfirmacao();
    await usuario.click(botao(CONFIRMAR));
    await screen.findByText(/^Limite confirmado/);
    await waitFor(() =>
      expect(servidor.leiturasDaLista().length).toBeGreaterThan(1),
    );
    for (const { caminho } of servidor.chamadas)
      expect(caminho).toMatch(/^\/api\/prospeccoes\/prosp-1(\/|\?|$)/);
  });
});

describe("muitas empresas", () => {
  it("recusado por uma empresa de outra página, relê a lista toda e a tira do pedido", async () => {
    const dominio = (n: number) => `empresa-0${n}.example.com`;
    const servidor = criarServidorDaInvestigacao(
      [
        empresa(1, { dominio: dominio(1) }),
        empresa(2, { dominio: dominio(2) }),
        empresa(3, { dominio: dominio(3), estado: "cancelada" }),
      ],
      { pagina: 1 },
    );
    const sites = () =>
      servidor
        .confirmacoes()
        .map((c) =>
          (c as { sites: { identidade: string }[] }).sites.map(
            (s) => s.identidade,
          ),
        );
    const paginasSeguintes = () =>
      servidor
        .leiturasDaLista()
        .filter(({ caminho }) => caminho.includes("depois=")).length;
    abrirInvestigacao(servidor);
    await acharTitulo("Confirme o limite e os sites");
    await userEvent.click(screen.getByRole("checkbox"));
    const usuario = await revisarConfirmacao();
    expect(paginasSeguintes()).toBe(0);
    await usuario.click(botao(CONFIRMAR));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /já começou.*Nenhum site foi salvo/,
    );
    expect(
      await screen.findByText(/^A situação de 1 empresa mudou/),
    ).toBeVisible();
    expect(paginasSeguintes()).toBe(2);
    await usuario.click(botao(CONFIRMAR));
    await screen.findByText(/^Limite confirmado/);
    expect(sites()).toEqual([
      ["osm:node-01", "osm:node-02", "osm:node-03"],
      ["osm:node-01", "osm:node-02"],
    ]);
  });

  it("mostra 20 por página, guarda o digitado e leva ao erro de outra página", async () => {
    const servidor = criarServidorDaInvestigacao(empresas(25));
    abrirInvestigacao(servidor);
    await acharTitulo("Confirme o limite e os sites");
    const usuario = userEvent.setup();
    const campos = () => screen.getAllByRole("textbox", { name: /^Site de/ });
    expect(campos()).toHaveLength(20);
    await usuario.click(botao("Próximas empresas"));
    expect(campos()).toHaveLength(5);
    expect(await acharTitulo("Site de cada empresa")).toHaveFocus();
    await usuario.type(campos()[1], "endereco invalido");
    await usuario.click(botao("Empresas anteriores"));
    await usuario.click(botao("Revisar antes de confirmar"));
    await usuario.click(
      within(screen.getByRole("alert")).getByRole("link", {
        name: /^Empresa Exemplo 22:/,
      }),
    );
    expect(campos()[1]).toHaveFocus();
    expect(campos()[1]).toHaveValue("endereco invalido");
  });
});
