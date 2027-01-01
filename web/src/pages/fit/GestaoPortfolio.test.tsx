import { waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api, ErroApi, type Oferta } from "../../api";
import { renderComRota, screen, userEvent, within } from "../../test/render";
import { GestaoPortfolio } from "./GestaoPortfolio";

vi.mock("../../api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api")>()),
  api: {
    listarPortfolio: vi.fn(),
    criarOferta: vi.fn(),
    atualizarOferta: vi.fn(),
    arquivarOferta: vi.fn(),
  },
}));

const existente: Oferta = {
  id: "automacao",
  ativo: true,
  ordem: 1,
  nome: "Automação",
  categoria: "Operações",
  descricao: "Automação de processos",
  criterio_3: "Processo manual",
  criterio_7: "Processo recorrente",
  criterios: ["Processo manual", "Processo recorrente"],
  versao_matriz: "1",
};
const nova: Oferta = {
  ...existente,
  id: "video",
  ordem: 2,
  nome: "Vídeo",
  categoria: "",
  descricao: "Vídeo em motion",
  criterio_3: "Marca ativa",
  criterio_7: "Campanha recorrente",
  criterios: ["Marca ativa", "Campanha recorrente"],
};
const com = (criterios: string[]): Oferta => ({ ...existente, criterios });
const numerados = (total: number) =>
  Array.from({ length: total }, (_, i) => `sinal ${i + 1}`);

const AVISO =
  "As notas já calculadas usam os critérios antigos até uma nova análise.";
const AVISO_DO_NOME =
  "Se você mudar o nome, elas saem da matriz e dos rankings até lá.";

const botao = (name: string) => screen.getByRole("button", { name });
const campo = (numero: number) =>
  screen.getByRole("textbox", { name: `Critério ${numero}` });
const campos = () =>
  screen.queryAllByRole("textbox", { name: /^Critério \d+$/ });
const textos = () => campos().map((c) => (c as HTMLTextAreaElement).value);
const remocoes = () =>
  screen.queryAllByRole("button", { name: /^Remover critério/ });

async function abrir(oferta: Oferta = existente) {
  vi.mocked(api.listarPortfolio).mockResolvedValue([oferta]);
  const user = userEvent.setup();
  const aoSalvar = vi.fn();
  renderComRota(<GestaoPortfolio aoSalvar={aoSalvar} />);
  await screen.findByRole("heading", { name: oferta.nome });
  return { user, aoSalvar };
}

async function abrirNova() {
  const tela = await abrir();
  await tela.user.click(botao("Nova oferta"));
  return tela;
}

async function abrirEdicao(criterios: string[]) {
  const tela = await abrir(com(criterios));
  await tela.user.click(botao("Editar Automação"));
  return tela;
}

/** Oferta nova com nome e descrição preenchidos; o foco fica na descrição. */
async function preencherNova() {
  const tela = await abrirNova();
  await tela.user.type(screen.getByLabelText("Nome"), "Vídeo");
  await tela.user.type(screen.getByLabelText("Descrição"), "Vídeo em motion");
  return tela;
}

const enviado = (criterios: string[]) => ({
  nome: "Vídeo",
  categoria: "",
  descricao: "Vídeo em motion",
  criterios,
});

beforeEach(() => {
  vi.mocked(api.listarPortfolio).mockReset();
  vi.mocked(api.criarOferta).mockReset().mockResolvedValue(nova);
  vi.mocked(api.atualizarOferta).mockReset().mockResolvedValue(existente);
  vi.mocked(api.arquivarOferta).mockReset();
});

it("cria uma oferta e avisa o Fit para recarregar", async () => {
  const { user, aoSalvar } = await preencherNova();
  await user.type(campo(1), "Marca ativa");
  await user.click(botao("Adicionar critério"));
  await user.keyboard("Campanha recorrente");
  vi.mocked(api.listarPortfolio).mockResolvedValue([existente, nova]);

  await user.click(botao("Salvar oferta"));

  await waitFor(() => expect(screen.getByText("Oferta criada.")).toHaveFocus());
  expect(api.criarOferta).toHaveBeenCalledWith(
    enviado(["Marca ativa", "Campanha recorrente"]),
  );
  expect(aoSalvar).toHaveBeenCalledTimes(1);
  expect(await screen.findByRole("heading", { name: "Vídeo" })).toBeVisible();
});

it("arquiva (remove) uma oferta ativa", async () => {
  vi.mocked(api.arquivarOferta).mockResolvedValue({
    ...existente,
    ativo: false,
  });
  const { user, aoSalvar } = await abrir();
  vi.mocked(api.listarPortfolio).mockResolvedValue([]);

  await user.click(botao("Arquivar Automação"));

  expect(api.arquivarOferta).toHaveBeenCalledWith("automacao");
  await waitFor(() =>
    expect(screen.getByText("Oferta arquivada.")).toHaveFocus(),
  );
  expect(aoSalvar).toHaveBeenCalledTimes(1);
  expect(await screen.findByText("Nenhuma oferta ativa.")).toBeVisible();
  expect(
    screen.queryByRole("heading", { name: "Automação" }),
  ).not.toBeInTheDocument();
});

describe("lista de critérios", () => {
  it("começa com um campo vazio, sem botão de remover", async () => {
    const { user } = await abrirNova();
    expect(textos()).toEqual([""]);
    expect(remocoes()).toHaveLength(0);

    await user.click(botao("Adicionar critério"));
    expect(remocoes()).toHaveLength(2);

    await user.click(botao("Remover critério 2"));
    expect(textos()).toEqual([""]);
    expect(remocoes()).toHaveLength(0);
    expect(campo(1)).toHaveFocus();
  });

  it("chega a 10 critérios, com o foco no novo campo, e não passa disso", async () => {
    const { user } = await abrirNova();
    for (let numero = 2; numero <= 10; numero++) {
      await user.click(botao("Adicionar critério"));
      expect(campo(numero)).toHaveFocus();
    }
    expect(campos()).toHaveLength(10);
    expect(screen.getByRole("status")).toHaveTextContent("10 de 10 critérios");
    expect(botao("Adicionar critério")).toBeDisabled();
    expect(screen.getByText("Limite de 10 critérios")).toBeVisible();
    expect(botao("Adicionar critério")).toHaveAccessibleDescription(
      "Limite de 10 critérios",
    );

    await user.click(botao("Adicionar critério"));
    expect(campos()).toHaveLength(10);

    await user.click(botao("Remover critério 10"));
    expect(botao("Adicionar critério")).toBeEnabled();
    expect(botao("Adicionar critério")).not.toHaveAccessibleDescription();
    expect(
      screen.queryByText("Limite de 10 critérios"),
    ).not.toBeInTheDocument();
  });

  it.each([
    { removido: 1, sobram: ["dois", "três"], comFoco: 1 },
    { removido: 2, sobram: ["um", "três"], comFoco: 2 },
    { removido: 3, sobram: ["um", "dois"], comFoco: 2 },
  ])(
    "remover o critério $removido de 3 preserva os outros e move o foco",
    async ({ removido, sobram, comFoco }) => {
      const { user } = await abrirEdicao(["um", "dois", "três"]);

      await user.click(botao(`Remover critério ${removido}`));

      expect(textos()).toEqual(sobram);
      expect(campo(comFoco)).toHaveFocus();
      expect(screen.getByRole("status")).toHaveTextContent("2 de 10");
    },
  );

  it("dá nome próprio a cada campo e botão e anuncia a contagem", async () => {
    const { user } = await abrirEdicao(["um", "dois", "três"]);
    expect(screen.getByRole("list", { name: "Critérios" })).toBeVisible();
    for (const numero of [1, 2, 3]) {
      expect(campo(numero)).toBeVisible();
      expect(botao(`Remover critério ${numero}`)).toBeVisible();
    }
    const contagem = screen.getByRole("status");
    expect(contagem).toHaveTextContent("3 de 10 critérios");

    await user.click(botao("Adicionar critério"));
    expect(contagem).toHaveTextContent("4 de 10 critérios");
    expect(screen.getByText(/Cada critério vale o mesmo/)).toHaveTextContent(
      "A nota é a parte deles que o site da empresa comprova: 6 de 10 dá nota 6.",
    );
  });

  it("permite montar, remover e salvar só com o teclado", async () => {
    const { user } = await abrir();
    botao("Nova oferta").focus();
    await user.keyboard("{Enter}");
    expect(screen.getByLabelText("Nome")).toHaveFocus();
    await user.keyboard("Vídeo");
    await user.tab();
    await user.tab();
    await user.keyboard("Vídeo em motion");
    await user.tab();
    expect(campo(1)).toHaveFocus();
    await user.keyboard("um");

    await user.tab();
    expect(botao("Adicionar critério")).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(campo(2)).toHaveFocus();
    await user.keyboard("dois");
    await user.tab();
    await user.keyboard("{Enter}");
    expect(campo(3)).toHaveFocus();

    await user.tab({ shift: true });
    expect(botao("Remover critério 3")).toHaveFocus();
    await user.tab({ shift: true });
    await user.tab({ shift: true });
    expect(botao("Remover critério 2")).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(campo(2)).toHaveFocus();
    await user.keyboard("três");

    await user.tab();
    await user.tab();
    expect(botao("Salvar oferta")).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(api.criarOferta).toHaveBeenCalledWith(enviado(["um", "três"]));
  });

  it("devolve o foco ao botão que abriu o formulário ao cancelar", async () => {
    const { user } = await abrirNova();
    await user.click(botao("Cancelar"));
    expect(botao("Nova oferta")).toHaveFocus();

    await user.click(botao("Editar Automação"));
    await user.click(botao("Cancelar"));
    expect(botao("Editar Automação")).toHaveFocus();
  });
});

describe("conferência dos critérios ao salvar", () => {
  async function recusadoNoCampo(numero: number, mensagem: string) {
    expect(campo(numero)).toHaveFocus();
    expect(campo(numero)).toBeInvalid();
    expect(campo(numero)).toHaveAccessibleDescription(mensagem);
    expect(api.criarOferta).not.toHaveBeenCalled();
  }

  it("pede ao menos um critério quando só há campos em branco", async () => {
    const { user } = await preencherNova();
    await user.type(campo(1), "   ");

    await user.click(botao("Salvar oferta"));

    await recusadoNoCampo(1, "Escreva ao menos um critério.");
    expect(textos()).toEqual(["   "]);
  });

  it("aponta o critério repetido e acompanha a numeração ao remover", async () => {
    const { user } = await abrirNova();
    await user.type(screen.getByLabelText("Nome"), "Vídeo");
    await user.type(screen.getByLabelText("Descrição"), "Vídeo em motion");
    for (const [indice, texto] of ["um", "dois", "  dois "].entries()) {
      if (indice) await user.click(botao("Adicionar critério"));
      await user.type(campo(indice + 1), texto);
    }

    await user.click(botao("Salvar oferta"));

    await recusadoNoCampo(3, "Este critério repete o critério 2.");
    expect(textos()).toEqual(["um", "dois", "  dois "]);

    await user.click(botao("Remover critério 1"));
    expect(campo(2)).toHaveAccessibleDescription(
      "Este critério repete o critério 1.",
    );
  });

  it("recusa 2001 caracteres sem cortar o texto e aceita 2000", async () => {
    const { user } = await preencherNova();
    await user.click(campo(1));
    await user.paste("a".repeat(2001));

    await user.click(botao("Salvar oferta"));

    await recusadoNoCampo(
      1,
      "Este critério tem 2001 caracteres. O limite é 2000.",
    );
    expect(textos()).toEqual(["a".repeat(2001)]);

    await user.keyboard("{End}{Backspace}");
    expect(campo(1)).not.toBeInvalid();
    await user.click(botao("Salvar oferta"));
    expect(api.criarOferta).toHaveBeenCalledWith(enviado(["a".repeat(2000)]));
  });

  it("conta um emoji como um caractere, como o servidor", async () => {
    const { user } = await preencherNova();
    await user.click(campo(1));
    await user.paste("🙂".repeat(2000));

    await user.click(botao("Salvar oferta"));

    expect(api.criarOferta).toHaveBeenCalledWith(enviado(["🙂".repeat(2000)]));
  });

  it("leva o foco ao primeiro campo com erro", async () => {
    const { user } = await abrirEdicao(["um", "dois", "três"]);
    for (const numero of [2, 3]) {
      await user.clear(campo(numero));
      await user.type(campo(numero), "um");
    }

    await user.click(botao("Salvar oferta"));

    expect(campo(2)).toHaveFocus();
    expect(campo(3)).toHaveAccessibleDescription(
      "Este critério repete o critério 1.",
    );
    expect(api.atualizarOferta).not.toHaveBeenCalled();
  });

  it.each([
    ["maiúscula", "tem LOJA"],
    ["espaço a mais", "tem  loja"],
    ["quebra de linha", "Tem\nloja"],
  ])("trata como repetido o texto que só difere em %s", async (_, outro) => {
    const { user } = await abrirEdicao(["um", "Tem loja", "três", outro]);
    await user.clear(campo(1));
    await user.clear(campo(3));

    await user.click(botao("Salvar oferta"));

    // A numeração conta os campos vazios: é a que a pessoa vê na tela.
    expect(campo(4)).toHaveFocus();
    expect(campo(4)).toHaveAccessibleDescription(
      "Este critério repete o critério 2.",
    );
    expect(api.atualizarOferta).not.toHaveBeenCalled();
  });

  it("aceita textos que diferem só num sinal ou num acento", async () => {
    const criterios = ["Nota > 4", "Nota < 4", "Pública", "Publica"];
    const { user } = await abrirEdicao(criterios);

    await user.click(botao("Salvar oferta"));

    expect(api.atualizarOferta).toHaveBeenCalledWith(
      "automacao",
      expect.objectContaining({ criterios }),
    );
  });

  it("não mostra erro antes da primeira tentativa de salvar", async () => {
    const { user } = await abrirNova();
    expect(campo(1)).not.toBeInvalid();

    await user.type(campo(1), "um");
    await user.click(botao("Adicionar critério"));
    await user.keyboard("um");

    expect(campo(2)).not.toBeInvalid();
    expect(
      screen.queryByText(/Este critério|Escreva ao menos/),
    ).not.toBeInTheDocument();
  });

  it("envia cada critério sem os espaços das pontas", async () => {
    const { user } = await preencherNova();
    await user.type(campo(1), "  um  ");

    await user.click(botao("Salvar oferta"));

    expect(api.criarOferta).toHaveBeenCalledWith(enviado(["um"]));
  });

  it("descarta o campo vazio do meio e envia o resto na ordem", async () => {
    const { user } = await abrirEdicao(["um", "dois", "três"]);
    await user.clear(campo(2));

    await user.click(botao("Salvar oferta"));

    expect(api.atualizarOferta).toHaveBeenCalledWith(
      "automacao",
      expect.objectContaining({ criterios: ["um", "três"] }),
    );
  });
});

describe("recusa do servidor", () => {
  it("mostra a mensagem no formulário sem perder o que foi digitado", async () => {
    const recusa = new ErroApi(
      "Já existe uma oferta com o nome 'Vídeo'.",
      409,
      null,
    );
    vi.mocked(api.criarOferta)
      .mockRejectedValueOnce(recusa)
      .mockRejectedValueOnce(recusa);
    const { user, aoSalvar } = await preencherNova();
    await user.type(campo(1), "um");
    await user.click(botao("Adicionar critério"));
    await user.keyboard("dois");

    for (const tentativa of [1, 2]) {
      await user.click(botao("Salvar oferta"));
      const alerta = await screen.findByRole("alert");
      expect(alerta).toHaveTextContent(recusa.message);
      await waitFor(() => expect(alerta).toHaveFocus());
      expect(api.criarOferta).toHaveBeenCalledTimes(tentativa);
    }
    expect(screen.getByLabelText("Nome")).toHaveValue("Vídeo");
    expect(screen.getByLabelText("Descrição")).toHaveValue("Vídeo em motion");
    expect(textos()).toEqual(["um", "dois"]);
    expect(aoSalvar).not.toHaveBeenCalled();

    await user.click(botao("Salvar oferta"));
    expect(await screen.findByText("Oferta criada.")).toBeVisible();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("envia uma só vez com dois cliques em salvar", async () => {
    vi.mocked(api.criarOferta).mockReturnValue(new Promise(() => {}));
    const { user } = await preencherNova();
    await user.type(campo(1), "um");

    await user.dblClick(botao("Salvar oferta"));

    expect(api.criarOferta).toHaveBeenCalledTimes(1);
  });
});

describe("oferta com vários critérios", () => {
  it("abre a tela mesmo se o servidor não mandar a lista", async () => {
    const { criterios: _, ...semLista } = existente;

    await abrir(semLista as Oferta);

    expect(screen.getByRole("heading", { name: "Automação" })).toBeVisible();
    expect(botao("Editar Automação")).toBeEnabled();
  });

  it("abre para editar com todos na ordem e envia a lista inteira", async () => {
    const { user } = await abrirEdicao(numerados(10));
    expect(textos()).toEqual(numerados(10));
    expect(botao("Adicionar critério")).toBeDisabled();
    expect(screen.getByText(`${AVISO} ${AVISO_DO_NOME}`)).toBeVisible();
    // Só o formulário: a ajuda da planilha fica na primeira frase.
    expect(screen.getAllByText(new RegExp(AVISO_DO_NOME))).toHaveLength(1);

    await user.type(campo(10), " novo");
    await user.click(botao("Salvar oferta"));

    expect(api.atualizarOferta).toHaveBeenCalledWith("automacao", {
      nome: "Automação",
      categoria: "Operações",
      descricao: "Automação de processos",
      criterios: [...numerados(9), "sinal 10 novo"],
    });
    expect(await screen.findByText("Oferta atualizada.")).toBeVisible();
  });

  it("mostra a lista numerada inteira no cartão quando há até 3", async () => {
    await abrir(com(numerados(3)));
    const lista = screen.getByRole("list", { name: "Critérios de Automação" });
    expect(
      within(lista)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(numerados(3));
    expect(
      screen.queryByText("Ver todos os critérios"),
    ).not.toBeInTheDocument();
  });

  it("guarda do quarto em diante em 'Ver todos os critérios'", async () => {
    const { user } = await abrir(com(numerados(10)));
    const abridor = screen.getByText("Ver todos os critérios");
    expect(abridor).toHaveAccessibleName("Ver todos os critérios de Automação");
    expect(screen.getByText("sinal 3")).toBeVisible();
    expect(screen.getByText("sinal 4")).not.toBeVisible();

    await user.click(abridor);

    expect(screen.getByText("sinal 10")).toBeVisible();
    const demais = screen.getByRole("list", {
      name: "Demais critérios de Automação",
    });
    expect(demais).toHaveAttribute("start", "4");
    expect(within(demais).getAllByRole("listitem")).toHaveLength(7);
  });

  it("explica na importação as colunas e a troca da lista", async () => {
    await abrir();
    expect(screen.getByText(/A planilha antiga/)).toHaveTextContent(
      "Colunas: nome (ou produto), descricao, de criterio_1 a criterio_10 e categoria (opcional). A planilha antiga, com criterio_3 e criterio_7, continua valendo.",
    );
    expect(screen.getByText(/A importação mescla pelo nome/)).toHaveTextContent(
      `troca a lista inteira de critérios do produto e reativa ofertas arquivadas que constam no arquivo. ${AVISO}`,
    );
    expect(
      screen.queryByText(new RegExp(AVISO_DO_NOME)),
    ).not.toBeInTheDocument();
  });
});
