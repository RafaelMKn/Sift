import { act, fireEvent, render, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ProspeccaoProvider } from "../prospeccao/contexto";
import { MENSAGENS } from "../prospeccao/erros";
import { criarFonteDeFixtures } from "../prospeccao/fixtures";
import { ErroFonte } from "../prospeccao/fonte";
import { criarFonteHttp } from "../prospeccao/http";
import type { QueryPlan } from "../prospeccao/tipos";
import {
  adiavel,
  criarPrevia,
  fonteEspionada,
  identidadesDaPagina,
  linhasDaPrevia,
  PLANO_PADRAO,
  preencher,
  renderProspectar,
  revisar,
  revisarPlano,
  segurarSelecao,
  tabelaDaPrevia,
} from "../test/prospeccao";
import { screen, userEvent, within } from "../test/render";
import { ProspectarSelecao } from "./ProspectarSelecao";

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
const botao = (nome: RegExp | string) =>
  screen.getByRole("button", { name: nome });
const preparar = () => userEvent.setup();

describe("formulário do plano", () => {
  it("tem os campos do contrato, com rótulo, e o aviso de que a meta é um alvo", () => {
    renderProspectar(fonteEspionada());
    for (const rotulo of [
      /^Objetivo/,
      /^UFs/,
      /^Municípios/,
      /^CNAEs/,
      /^ICP/,
      /^Oferta/,
      /^Meta de candidatos \(alvo\)/,
      /^Orçamento/,
      /^Exclusões/,
    ])
      expect(screen.getByLabelText(rotulo)).toBeVisible();
    expect(screen.getAllByRole("checkbox")).toHaveLength(5);
    expect(
      screen.getByRole("radio", { name: "Novas e conhecidas" }),
    ).toBeChecked();
    expect(screen.getByRole("radio", { name: /^Automática/ })).toBeChecked();
    expect(
      screen.getByText(/A meta é um alvo, não uma promessa/),
    ).toBeVisible();
    expect(screen.queryByText("Dados de exemplo")).not.toBeInTheDocument();
  });

  it("mostra o erro de cada campo, liga cada um ao seu campo e leva o foco ao resumo", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await preencher(usuario, { meta: "0", orcamento: "abc", ufs: "rj sp xx1" });
    await usuario.click(botao("Revisar plano"));
    const resumo = await screen.findByRole("alert");
    expect(resumo).toHaveFocus();
    expect(resumo).toHaveTextContent(
      "Corrija 3 campos antes de revisar o plano.",
    );
    const meta = screen.getByLabelText(/^Meta de candidatos/);
    expect(meta).toBeInvalid();
    expect(meta).toHaveAccessibleDescription(
      /`meta` deve estar entre 1 e 10.000\./,
    );
    expect(screen.getByLabelText(/^Orçamento/)).toHaveAccessibleDescription(
      /`orcamento` deve ser um inteiro\./,
    );
    expect(screen.getByLabelText(/^UFs/)).toHaveAccessibleDescription(
      /`ufs` tem valor fora do formato\./,
    );
    expect(fonte.criar).not.toHaveBeenCalled();
  });

  it("o link do resumo leva o foco ao campo com erro, pelo teclado", async () => {
    const usuario = preparar();
    renderProspectar(fonteEspionada());
    await preencher(usuario, { texto: "loja", orcamento: "50" });
    await usuario.click(botao("Revisar plano"));
    const link = await within(await screen.findByRole("alert")).findByRole(
      "link",
      {
        name: "`meta` é obrigatório.",
      },
    );
    link.focus();
    await usuario.keyboard("{Enter}");
    expect(screen.getByLabelText(/^Meta de candidatos/)).toHaveFocus();
  });

  it("plano vazio e orçamento menor que a meta são recusados antes de chamar a fonte", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await preencher(usuario, { meta: "10", orcamento: "5" });
    await usuario.click(botao("Revisar plano"));
    const resumo = await screen.findByRole("alert");
    expect(resumo).toHaveTextContent("plano vazio");
    expect(resumo).toHaveTextContent(
      "`orcamento` não pode ser menor que `meta`.",
    );
    expect(fonte.criar).not.toHaveBeenCalled();
  });

  it("mais de 64 combinações de filtros aparecem no grupo de filtros", async () => {
    const usuario = preparar();
    renderProspectar(fonteEspionada());
    const ufs = Array.from({ length: 5 }, (_, i) => `A${"ABCDE"[i]}`).join(" ");
    const municipios = Array.from({ length: 13 }, (_, i) =>
      String(1000 + i),
    ).join(" ");
    await preencher(usuario, { ufs, municipios, meta: "5", orcamento: "50" });
    await usuario.click(botao("Revisar plano"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "`filtros` somam mais de 64 combinações.",
    );
  });

  it("UF em minúsculas é recusada como no QueryPlan, sem virar maiúscula", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await preencher(usuario, { ufs: "rj", meta: "8", orcamento: "100" });
    await usuario.click(botao("Revisar plano"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "`ufs` tem valor fora do formato.",
    );
    expect(fonte.criar).not.toHaveBeenCalled();
  });

  it("campo em branco de ICP e oferta vira ausente", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await preencher(usuario, { ufs: "RJ", meta: "8", orcamento: "100" });
    await usuario.click(botao("Revisar plano"));
    await screen.findByRole("heading", { level: 2, name: "Revisão do plano" });
    // Revisar o plano não envia nada: a fonte só é chamada depois de confirmar o orçamento.
    expect(fonte.criar).not.toHaveBeenCalled();
    await criarPrevia(usuario);
    expect(fonte.criar).toHaveBeenCalledWith(
      expect.objectContaining({
        ufs: ["RJ"],
        icp: null,
        oferta: null,
        escopo: "ambas",
      }),
      { meta: 8, orcamento: 100 },
    );
  });

  it("navegação por teclado: Tab percorre os campos na ordem e Enter envia o formulário", async () => {
    const usuario = preparar();
    renderProspectar(fonteEspionada());
    const ordem: string[] = [];
    for (let i = 0; i < 22 && !ordem.includes("Revisar plano"); i++) {
      await usuario.tab();
      const atual = document.activeElement as HTMLElement;
      ordem.push(
        (atual.getAttribute("aria-label") ??
          document.querySelector(`label[for="${atual.id}"]`)?.textContent ??
          atual.closest("label")?.textContent ??
          atual.textContent) as string,
      );
    }
    expect(ordem.slice(0, 5)).toEqual([
      "Objetivo",
      "UFs",
      "Municípios",
      "CNAEs",
      "E-commerce",
    ]);
    expect(ordem.at(-1)).toBe("Revisar plano");
    // Radios entram como um grupo só na ordem do Tab.
    expect(ordem.filter((o) => /^(Só empresas|Novas e)/.test(o))).toHaveLength(
      1,
    );
    // Preenche só pelo teclado e envia com Enter num campo de texto.
    await usuario.keyboard("{Shift>}{Tab}{/Shift}");
    screen.getByLabelText(/^Objetivo/).focus();
    await usuario.keyboard("loja");
    screen.getByLabelText(/^Meta de candidatos/).focus();
    await usuario.keyboard("3");
    screen.getByLabelText(/^Orçamento/).focus();
    await usuario.keyboard("30{Enter}");
    expect(
      await screen.findByRole("heading", {
        level: 2,
        name: "Revisão do plano",
      }),
    ).toHaveFocus();
  });
});

describe("estado de erro e carregamento ao criar a prévia", () => {
  async function ateOPasso(
    usuario: ReturnType<typeof preparar>,
    fonte: ReturnType<typeof fonteEspionada>,
  ) {
    renderProspectar(fonte);
    await preencher(usuario);
    await usuario.click(botao("Revisar plano"));
    await screen.findByRole("heading", { level: 2, name: "Revisão do plano" });
    await usuario.click(botao(/^Confirmar orçamento de/));
  }

  it("erro da fonte aparece com o motivo, mantém o orçamento confirmado e deixa tentar de novo", async () => {
    const fonte = fonteEspionada();
    fonte.criar.mockRejectedValueOnce(new ErroFonte("fonte_indisponivel"));
    const usuario = preparar();
    await ateOPasso(usuario, fonte);
    await usuario.click(botao("Criar prévia"));
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("A prévia não foi criada.");
    expect(alerta).toHaveTextContent(MENSAGENS.fonte_indisponivel);
    expect(
      screen.getByText(/Orçamento de 100 registros confirmado\./),
    ).toBeVisible();
    expect(botao("Criar prévia")).toHaveFocus();
    await usuario.click(botao("Criar prévia"));
    expect(
      await screen.findByRole("heading", {
        level: 2,
        name: "Prospecção criada",
      }),
    ).toBeVisible();
    expect(fonte.criar).toHaveBeenCalledTimes(2);
  });

  it("a fonte que recusa a confirmação faz a tela pedir o orçamento de novo", async () => {
    const fonte = fonteEspionada();
    fonte.criar.mockRejectedValueOnce(
      new ErroFonte("orcamento_nao_confirmado"),
    );
    const usuario = preparar();
    await ateOPasso(usuario, fonte);
    await usuario.click(botao("Criar prévia"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      MENSAGENS.orcamento_nao_confirmado,
    );
    expect(botao("Criar prévia")).toBeDisabled();
    await usuario.click(botao(/^Confirmar orçamento de/));
    await usuario.click(botao("Criar prévia"));
    await screen.findByRole("heading", { level: 2, name: "Prospecção criada" });
  });

  it.each([
    "plano_invalido",
    "corpo_invalido",
    "orcamento_nao_confirmado",
    "fonte_indisponivel",
    "prospeccao_indisponivel",
    "sem_resposta",
    "resposta_inesperada",
  ] as const)(
    "o erro %s de criar mostra a sua mensagem fixa",
    async (codigo) => {
      const fonte = fonteEspionada();
      fonte.criar.mockRejectedValueOnce(new ErroFonte(codigo));
      const usuario = preparar();
      await ateOPasso(usuario, fonte);
      await usuario.click(botao("Criar prévia"));
      expect(await screen.findByRole("alert")).toHaveTextContent(
        MENSAGENS[codigo],
      );
    },
  );

  it("enquanto a prévia é criada o botão mostra o andamento e um segundo clique não envia", async () => {
    const fonte = fonteEspionada();
    const espera = adiavel<Awaited<ReturnType<typeof fonte.base.criar>>>();
    fonte.criar.mockReturnValueOnce(espera.promessa);
    const usuario = preparar();
    await ateOPasso(usuario, fonte);
    const criar = botao("Criar prévia");
    act(() => {
      fireEvent.click(criar);
      fireEvent.click(criar);
    });
    expect(
      await screen.findByRole("button", { name: "Criando a prévia…" }),
    ).toBeDisabled();
    expect(fonte.criar).toHaveBeenCalledTimes(1);
    espera.resolver(await fonte.base.criar(PLANO, { meta: 8, orcamento: 100 }));
    await screen.findByRole("heading", { level: 2, name: "Prospecção criada" });
    expect(fonte.criar).toHaveBeenCalledTimes(1);
  });
});

describe("revisão do plano e prévia", () => {
  it("mostra o plano normalizado, a meta como alvo e o orçamento, com o foco no título", async () => {
    const usuario = preparar();
    renderProspectar(fonteEspionada());
    await revisarPlano(usuario, {
      ...PLANO_PADRAO,
      texto: "  loja   virtual ",
      ufs: "SP RJ RJ",
    });
    const titulo = screen.getByRole("heading", {
      level: 2,
      name: "Revisão do plano",
    });
    expect(titulo).toHaveFocus();
    const plano = titulo.closest("section") as HTMLElement;
    const valor = (nome: string) =>
      plano.querySelector(`dt:not(:empty)`) &&
      [...plano.querySelectorAll("dt")].find((d) => d.textContent === nome)
        ?.nextElementSibling?.textContent;
    expect(valor("Objetivo")).toBe("loja virtual");
    expect(valor("UFs")).toBe("RJ, SP");
    expect(valor("Meta (alvo)")).toBe("até 8 candidatos");
    expect(valor("Orçamento")).toBe("até 100 registros lidos");
    expect(valor("Aprovação")).toBe("Automática");
  });

  it("a prévia mostra o resumo, a primeira página e a paginação", async () => {
    const usuario = preparar();
    renderProspectar(fonteEspionada());
    await revisar(usuario);
    expect(linhasDaPrevia()).toHaveLength(5);
    expect(screen.getByText(/8 de 8 candidatos/)).toBeVisible();
    expect(screen.getByText(/Meta atingida\./)).toBeVisible();
    expect(screen.getByText(/10 de até 100 registros lidos/)).toBeVisible();
    expect(
      screen.getByText(/Página 1 de 2 \(candidatos 1–5 de 8\)/),
    ).toBeVisible();
  });

  it("a meta fecha no primeiro item do lote e a prévia conta o lote inteiro como lido", async () => {
    const usuario = preparar();
    renderProspectar(fonteEspionada());
    await revisar(usuario, { ...PLANO_PADRAO, meta: "1", orcamento: "100" });
    expect(await screen.findByText(/1 de 1 candidatos/)).toBeVisible();
    expect(screen.getByText(/Meta atingida\./)).toBeVisible();
    // Lote de 2 registros (LOTE_DA_FIXTURE): 1 candidato e 2 lidos (L-058).
    expect(screen.getByText(/2 de até 100 registros lidos/)).toBeVisible();
    expect(linhasDaPrevia()).toHaveLength(1);
  });

  it("estado vazio explica o que fazer e leva de volta ao formulário", async () => {
    const usuario = preparar();
    renderProspectar(fonteEspionada());
    await revisar(usuario, { ...PLANO_PADRAO, ufs: "SP" });
    expect(
      await screen.findByText("Nenhum candidato encontrado"),
    ).toBeVisible();
    expect(screen.getByText(/Amplie os filtros/)).toBeVisible();
    expect(
      screen.queryByRole("table", { name: "Candidatos da prévia" }),
    ).not.toBeInTheDocument();
    await usuario.click(
      within(
        screen.getByRole("region", { name: "Prévia dos candidatos" }),
      ).getByRole("button", { name: "Editar plano" }),
    );
    expect(
      screen.getByRole("heading", { level: 2, name: "Plano da prospecção" }),
    ).toHaveFocus();
    expect(screen.getByLabelText(/^UFs/)).toHaveValue("SP");
  });

  it("estado parcial: o orçamento acaba antes da meta e a tela diz isso", async () => {
    const usuario = preparar();
    renderProspectar(fonteEspionada());
    await revisar(usuario, { ...PLANO_PADRAO, orcamento: "8" });
    expect(
      await screen.findByText(/o orçamento acabou antes da meta/),
    ).toBeVisible();
    expect(screen.getByText(/de 8 candidatos/)).toBeVisible();
    expect(screen.queryByText(/Meta atingida/)).not.toBeInTheDocument();
  });

  it("estado parcial: as fontes acabam antes da meta, sem culpar o orçamento", async () => {
    const usuario = preparar();
    renderProspectar(fonteEspionada());
    await revisar(usuario, { ufs: "RJ", meta: "500", orcamento: "1000" });
    expect(
      await screen.findByText(/as fontes acabaram antes da meta/),
    ).toBeVisible();
    expect(screen.queryByText(/o orçamento acabou/)).not.toBeInTheDocument();
  });

  it("avisos do contrato aparecem com texto claro: fonte não consultada e filtro não aplicado", async () => {
    const usuario = preparar();
    renderProspectar(fonteEspionada());
    await revisar(usuario, {
      texto: "loja",
      cnaes: "4781400",
      meta: "3",
      orcamento: "30",
    });
    const avisos = await screen.findByRole("region", {
      name: "Avisos da descoberta",
    });
    expect(avisos).toHaveTextContent(
      /O OpenStreetMap \(OSM\) não foi consultado/,
    );
    expect(avisos).toHaveTextContent(/não aplica o texto do objetivo/);
  });

  it("código de aviso desconhecido aparece com o código, nunca some", async () => {
    const fonte = fonteEspionada();
    fonte.lerPrevia.mockImplementation(async (sha, pagina) => ({
      ...(await fonte.base.lerPrevia(sha, pagina)),
      avisos: ["catalogo:filtro_nao_aplicado:cnaes", "adaptador_novo:algo"],
    }));
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    const avisos = await screen.findByRole("region", {
      name: "Avisos da descoberta",
    });
    expect(avisos).toHaveTextContent(
      "A fonte catalogo não aplica o filtro `cnaes`.",
    );
    expect(avisos).toHaveTextContent(
      "Aviso da descoberta: adaptador_novo:algo.",
    );
  });

  it("registros recusados pela fonte aparecem na contagem, com o motivo", async () => {
    const usuario = preparar();
    renderProspectar(fonteEspionada());
    await revisar(usuario, { ufs: "RJ", meta: "50", orcamento: "100" });
    expect(
      await screen.findByText(
        /recusados: 1 com CNPJ com dígitos verificadores inválidos/,
      ),
    ).toBeVisible();
  });

  it("ambíguos aparecem à parte, sem caixa de seleção, mesmo na aprovação manual", async () => {
    const usuario = preparar();
    renderProspectar(fonteEspionada());
    await revisar(usuario, { ...PLANO_PADRAO, manual: true });
    const secao = await screen.findByRole("region", {
      name: /^Ambíguos \(2\)/,
    });
    expect(secao).toHaveTextContent(
      /Mais de uma empresa do Workspace tem a mesma raiz de CNPJ/,
    );
    const tabela = within(secao).getByRole("table", {
      name: "Candidatos ambíguos",
    });
    expect(within(tabela).getAllByRole("row")).toHaveLength(3);
    expect(within(tabela).queryAllByRole("checkbox")).toHaveLength(0);
    expect(within(tabela).getAllByText("Ambígua")).toHaveLength(2);
    // E não estão na prévia dos candidatos.
    const ambiguosNaPrevia = linhasDaPrevia().filter((l) =>
      /Ambígua/.test(l.textContent ?? ""),
    );
    expect(ambiguosNaPrevia).toHaveLength(0);
  });

  it("erro ao ler a prévia aparece com saída e se recupera ao tentar de novo", async () => {
    const fonte = fonteEspionada();
    fonte.lerPrevia.mockRejectedValueOnce(new ErroFonte("fonte_indisponivel"));
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("Não foi possível carregar a prévia.");
    expect(alerta).toHaveTextContent(MENSAGENS.fonte_indisponivel);
    await usuario.click(
      within(alerta).getByRole("button", { name: "Tentar de novo" }),
    );
    expect(
      await screen.findByRole("table", { name: "Candidatos da prévia" }),
    ).toBeVisible();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("erro numa página mantém a anterior na tela e o cursor inválido recomeça da primeira", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    const primeira = identidadesDaPagina();
    fonte.lerPrevia.mockRejectedValueOnce(new ErroFonte("cursor_invalido"));
    await usuario.click(botao("Próxima página"));
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(
      "Não foi possível carregar esta página da prévia.",
    );
    expect(alerta).toHaveTextContent("Você continua na página 1.");
    expect(identidadesDaPagina()).toEqual(primeira);
    await usuario.click(
      within(alerta).getByRole("button", { name: "Tentar de novo" }),
    );
    await waitFor(() =>
      expect(screen.queryByRole("alert")).not.toBeInTheDocument(),
    );
    expect(screen.getByText(/Página 1 de 2/)).toBeVisible();
  });

  it("falha ao ler a próxima página: continua na confirmada (número, faixa e itens) e só avança com a resposta", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    const primeira = identidadesDaPagina();
    expect(screen.getByText(/Página 1 de 2/)).toBeVisible();
    fonte.lerPrevia.mockRejectedValueOnce(new ErroFonte("fonte_indisponivel"));
    await usuario.click(botao("Próxima página"));
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(MENSAGENS.fonte_indisponivel);
    expect(alerta).toHaveTextContent("Você continua na página 1.");
    // Nada avançou: mesmo número, mesma faixa e mesmos itens.
    expect(
      screen.getByText(/Página 1 de 2 \(candidatos 1–5 de /),
    ).toBeVisible();
    expect(screen.queryByText(/Página 2 de/)).not.toBeInTheDocument();
    expect(identidadesDaPagina()).toEqual(primeira);
    expect(botao("Página anterior")).toHaveAttribute("aria-disabled", "true");
    // Tentar de novo lê a mesma página pedida e, com a resposta, avança.
    await usuario.click(
      within(alerta).getByRole("button", { name: "Tentar de novo" }),
    );
    expect(await screen.findByText(/Página 2 de 2/)).toBeVisible();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(identidadesDaPagina()).not.toEqual(primeira);
    expect(screen.queryByText(/Página 3 de/)).not.toBeInTheDocument();
  });

  it("falha na próxima página e novo clique em Próxima lê a página 2, não a 3", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    const primeira = identidadesDaPagina();
    fonte.lerPrevia.mockRejectedValueOnce(new ErroFonte("fonte_indisponivel"));
    await usuario.click(botao("Próxima página"));
    await screen.findByRole("alert");
    expect(identidadesDaPagina()).toEqual(primeira);
    await usuario.click(botao("Próxima página"));
    expect(await screen.findByText(/Página 2 de 2/)).toBeVisible();
    expect(screen.queryByText(/Página 3 de/)).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("carregando: mostra o andamento enquanto a fonte não responde", async () => {
    const fonte = fonteEspionada();
    const espera = adiavel<Awaited<ReturnType<typeof fonte.base.lerPrevia>>>();
    fonte.lerPrevia.mockReturnValueOnce(espera.promessa);
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    expect(await screen.findByText("Carregando a prévia…")).toBeVisible();
    espera.resolver(
      await fonte.base.lerPrevia(
        (await fonte.criar.mock.results[0].value).prospecting_run_id,
        { tamanho: 5 },
      ),
    );
    expect(
      await screen.findByRole("table", { name: "Candidatos da prévia" }),
    ).toBeVisible();
  });
});

describe("paginação e seleção", () => {
  it("anda por cursor sem repetir candidato e volta para a página anterior", async () => {
    const usuario = preparar();
    renderProspectar(fonteEspionada());
    await revisar(usuario);
    const p1 = identidadesDaPagina();
    await usuario.click(botao("Próxima página"));
    await screen.findByText(/Página 2 de 2/);
    const p2 = identidadesDaPagina();
    expect(p2).toHaveLength(3);
    expect(new Set([...p1, ...p2]).size).toBe(8);
    await usuario.click(botao("Página anterior"));
    await screen.findByText(/Página 1 de 2/);
    expect(identidadesDaPagina()).toEqual(p1);
  });

  it("nos limites, os botões ficam indisponíveis sem perder o foco e o clique é ignorado", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    const anterior = botao("Página anterior");
    expect(anterior).toHaveAttribute("aria-disabled", "true");
    const chamadas = fonte.lerPrevia.mock.calls.length;
    await usuario.click(anterior);
    expect(fonte.lerPrevia).toHaveBeenCalledTimes(chamadas);
    const proxima = botao("Próxima página");
    await usuario.click(proxima);
    await screen.findByText(/Página 2 de 2/);
    expect(proxima).toHaveFocus();
    expect(proxima).toHaveAttribute("aria-disabled", "true");
    await usuario.click(proxima);
    expect(fonte.lerPrevia).toHaveBeenCalledTimes(chamadas + 1);
  });

  it("a seleção só existe na aprovação manual e fica ao trocar de página", async () => {
    const usuario = preparar();
    renderProspectar(fonteEspionada());
    await revisar(usuario);
    expect(within(tabelaDaPrevia()).queryAllByRole("checkbox")).toHaveLength(0);
    await usuario.click(botao("Editar plano"));
    await revisar(usuario, { manual: true });
    expect(within(tabelaDaPrevia()).getAllByRole("checkbox")).toHaveLength(5);
    const marcar = async (nome: RegExp) =>
      usuario.click(screen.getByRole("checkbox", { name: nome }));
    await marcar(/Selecionar Empresa Exemplo 01/);
    await marcar(/Selecionar Empresa Exemplo 04/);
    await usuario.click(botao("Próxima página"));
    await screen.findByText(/Página 2 de 2/);
    expect(
      screen
        .getAllByRole("checkbox")
        .every((c) => !(c as HTMLInputElement).checked),
    ).toBe(true);
    await marcar(/Selecionar Empresa Exemplo 10/);
    expect(screen.getByText("3 candidatos selecionados.")).toBeVisible();
    await usuario.click(botao("Página anterior"));
    await screen.findByText(/Página 1 de 2/);
    expect(
      screen.getByRole("checkbox", { name: /Empresa Exemplo 01/ }),
    ).toBeChecked();
    expect(
      screen.getByRole("checkbox", { name: /Empresa Exemplo 04/ }),
    ).toBeChecked();
    expect(
      screen.getByRole("checkbox", { name: /Empresa Exemplo 02/ }),
    ).not.toBeChecked();
    await usuario.click(botao("Próxima página"));
    await screen.findByText(/Página 2 de 2/);
    expect(
      screen.getByRole("checkbox", { name: /Empresa Exemplo 10/ }),
    ).toBeChecked();
    await marcar(/Selecionar Empresa Exemplo 10/);
    expect(screen.getByText("2 candidatos selecionados.")).toBeVisible();
  });

  it("navegação por teclado na prévia: Tab chega à caixa, Espaço marca e Enter muda de página", async () => {
    const usuario = preparar();
    renderProspectar(fonteEspionada());
    await revisar(usuario, { ...PLANO_PADRAO, manual: true });
    const primeira = screen.getByRole("checkbox", {
      name: /Empresa Exemplo 01/,
    });
    for (let i = 0; i < 40 && document.activeElement !== primeira; i++)
      await usuario.tab();
    expect(primeira).toHaveFocus();
    await usuario.keyboard(" ");
    expect(primeira).toBeChecked();
    for (
      let i = 0;
      i < 12 && document.activeElement !== botao("Próxima página");
      i++
    )
      await usuario.tab();
    expect(botao("Próxima página")).toHaveFocus();
    await usuario.keyboard("{Enter}");
    await screen.findByText(/Página 2 de 2/);
    expect(botao("Próxima página")).toHaveFocus();
    await usuario.tab({ shift: true });
    await usuario.keyboard("{Enter}");
    await screen.findByText(/Página 1 de 2/);
    expect(
      screen.getByRole("checkbox", { name: /Empresa Exemplo 01/ }),
    ).toBeChecked();
  });
});

describe("orçamento confirmado antes de criar", () => {
  /** Fonte HTTP de verdade com um `fetch` falso que responde como a fonte de fixtures. */
  function fonteHttpFalsa() {
    const base = criarFonteDeFixtures();
    const chamadas: { metodo: string; url: string; corpo: unknown }[] = [];
    const buscar = vi.fn(async (url: string, init?: RequestInit) => {
      const corpo =
        typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
      chamadas.push({ metodo: init?.method ?? "GET", url, corpo });
      const criada = await base.criar(corpo.plano, corpo.confirmacao_orcamento);
      return new Response(JSON.stringify(criada), { status: 201 });
    });
    return { fonte: criarFonteHttp(buscar), buscar, chamadas };
  }

  it("sem confirmar, nenhuma requisição sai: nem ao revisar o plano nem ao clicar em criar", async () => {
    const { fonte, buscar } = fonteHttpFalsa();
    const usuario = preparar();
    renderProspectar(fonte);
    await preencher(usuario);
    await usuario.click(botao("Revisar plano"));
    await screen.findByRole("heading", { level: 2, name: "Revisão do plano" });
    expect(botao("Criar prévia")).toBeDisabled();
    await usuario.click(botao("Criar prévia"));
    fireEvent.click(botao("Criar prévia"));
    expect(
      screen.getByText("Confirme o orçamento para poder criar a prévia."),
    ).toBeVisible();
    expect(buscar).not.toHaveBeenCalled();
  });

  it("confirmar o orçamento também não envia nada; só criar envia, com a confirmação no corpo", async () => {
    const { fonte, buscar, chamadas } = fonteHttpFalsa();
    const usuario = preparar();
    renderProspectar(fonte);
    await preencher(usuario);
    await usuario.click(botao("Revisar plano"));
    await usuario.click(botao(/^Confirmar orçamento de 100 registros/));
    expect(buscar).not.toHaveBeenCalled();
    await usuario.click(botao("Criar prévia"));
    await screen.findByRole("heading", { level: 2, name: "Prospecção criada" });
    expect(chamadas[0]).toMatchObject({
      metodo: "POST",
      url: "/api/prospeccoes",
      corpo: { confirmacao_orcamento: { meta: 8, orcamento: 100 } },
    });
  });

  it("o passo diz o orçamento e a meta como alvo; confirmar leva o foco ao aviso e liga o criar", async () => {
    const usuario = preparar();
    renderProspectar(fonteEspionada());
    await revisarPlano(usuario);
    const passo = screen
      .getByRole("heading", { level: 2, name: "Orçamento e prévia" })
      .closest("section") as HTMLElement;
    expect(passo).toHaveTextContent("até 100 registros");
    expect(passo).toHaveTextContent("chegar a 8 candidatos");
    expect(passo).toHaveTextContent("A meta é um alvo, não uma promessa");
    expect(passo).toHaveTextContent("até lá, nada é enviado ao servidor");
    expect(botao("Criar prévia")).toBeDisabled();
    await usuario.click(botao("Confirmar orçamento de 100 registros"));
    const aviso = await screen.findByText(
      "Orçamento de 100 registros confirmado.",
    );
    await waitFor(() => expect(aviso).toHaveFocus());
    expect(botao("Criar prévia")).toBeEnabled();
  });

  it("voltar para editar o plano e revê-lo exige confirmar de novo", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisarPlano(usuario);
    await usuario.click(botao(/^Confirmar orçamento de/));
    await usuario.click(botao("Editar plano"));
    await usuario.click(botao("Revisar plano"));
    await screen.findByRole("heading", { level: 2, name: "Revisão do plano" });
    expect(botao("Criar prévia")).toBeDisabled();
    expect(fonte.criar).not.toHaveBeenCalled();
  });

  it("só a tecla Enter e Espaço nos botões leva ao mesmo caminho (teclado)", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisarPlano(usuario);
    botao(/^Confirmar orçamento de/).focus();
    await usuario.keyboard("{Enter}");
    const criar = botao("Criar prévia");
    expect(criar).toBeEnabled();
    criar.focus();
    await usuario.keyboard(" ");
    await screen.findByRole("heading", { level: 2, name: "Prospecção criada" });
    expect(fonte.criar).toHaveBeenCalledTimes(1);
  });
});

describe("seleção: automática e manual passam pela mesma operação", () => {
  const resultadoDe = (fonte: ReturnType<typeof fonteEspionada>) =>
    fonte.selecionar.mock.results[0].value as Promise<unknown>;

  it("automática: uma chamada a selecionar, com o modo e sem identidades, e a tela diz o que foi criado", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    const id = (await fonte.criar.mock.results[0].value).prospecting_run_id;
    expect(
      screen.getByText(/os 8 candidatos da prévia serão selecionados/),
    ).toBeVisible();
    await usuario.click(botao("Selecionar todos os candidatos"));
    const titulo = await screen.findByRole("heading", {
      level: 2,
      name: "Seleção feita",
    });
    expect(titulo).toHaveFocus();
    expect(fonte.selecionar).toHaveBeenCalledTimes(1);
    expect(fonte.selecionar).toHaveBeenCalledWith(id, { modo: "automatica" });
    expect(screen.getByRole("status")).toHaveTextContent(
      "8 execuções na fila, uma para cada candidato selecionado, no modo automático.",
    );
    expect(
      within(
        screen.getByRole("table", { name: "Execuções criadas" }),
      ).getAllByRole("row"),
    ).toHaveLength(9);
    expect(fonte.base.execucoesCriadas()).toHaveLength(8);
    await resultadoDe(fonte);
  });

  it("a revisão é o único destino e a confirmação não promete leitura real", async () => {
    const usuario = preparar();
    renderProspectar(fonteEspionada());
    await revisar(usuario);
    await usuario.click(botao("Selecionar todos os candidatos"));
    await screen.findByRole("heading", { level: 2, name: "Seleção feita" });
    expect(
      await screen.findByText(/confirmar não inicia leituras reais/i),
    ).toBeVisible();
    expect(screen.getAllByRole("link")).toHaveLength(1);
    expect(
      screen.getByRole("link", { name: "Revisar sites e orçamento" }),
    ).toBeVisible();
    expect(screen.queryByText(/simulad|exemplo/i)).not.toBeInTheDocument();
  });

  it("manual: chama a mesma operação, só com o modo e os escolhidos", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario, { ...PLANO_PADRAO, manual: true });
    const id = (await fonte.criar.mock.results[0].value).prospecting_run_id;
    await usuario.click(
      screen.getByRole("checkbox", { name: /Empresa Exemplo 01/ }),
    );
    await usuario.click(
      screen.getByRole("checkbox", { name: /Empresa Exemplo 04/ }),
    );
    await usuario.click(botao("Selecionar os escolhidos"));
    await screen.findByRole("heading", { level: 2, name: "Seleção feita" });
    expect(fonte.selecionar).toHaveBeenCalledTimes(1);
    const [chamadoId, pedido] = fonte.selecionar.mock.calls[0];
    expect(chamadoId).toBe(id);
    expect(
      screen.getByRole("link", { name: "Revisar sites e orçamento" }),
    ).toHaveAttribute("href", `/prospectar/${id}/investigacao`);
    expect(pedido.modo).toBe("manual");
    expect("identidades" in pedido && pedido.identidades).toHaveLength(2);
    expect(screen.getByRole("status")).toHaveTextContent("2 execuções na fila");
    expect(screen.getByRole("status")).toHaveTextContent("no modo manual");
  });

  it("manual sem ninguém selecionado não envia e diz por quê", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario, { ...PLANO_PADRAO, manual: true });
    expect(botao("Selecionar os escolhidos")).toBeDisabled();
    expect(botao("Selecionar os escolhidos")).toHaveAccessibleDescription(
      "Nenhum candidato selecionado. Escolha ao menos um na prévia.",
    );
    await usuario.click(botao("Selecionar os escolhidos"));
    expect(fonte.selecionar).not.toHaveBeenCalled();
  });

  it("prévia sem candidatos: não há o que selecionar", async () => {
    const usuario = preparar();
    renderProspectar(fonteEspionada());
    await revisar(usuario, { ...PLANO_PADRAO, ufs: "SP" });
    expect(botao("Selecionar todos os candidatos")).toBeDisabled();
    expect(
      screen.getByText("A prévia não tem candidatos para selecionar."),
    ).toBeVisible();
  });

  it("repetir a mesma seleção (criada: false) é sucesso idempotente e diz que nada foi criado de novo", async () => {
    const fonte = fonteEspionada();
    fonte.selecionar.mockImplementationOnce(async (id, pedido) => {
      await fonte.base.selecionar(id, pedido);
      return fonte.base.selecionar(id, pedido);
    });
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    await usuario.click(botao("Selecionar todos os candidatos"));
    await screen.findByRole("heading", { level: 2, name: "Seleção já feita" });
    expect(screen.getByRole("status")).toHaveTextContent(
      "Seleção anterior no modo automático com 8 execuções. Nenhuma execução nova foi criada.",
    );
    expect(screen.getByRole("status")).not.toHaveTextContent(/fila/i);
    const [id] = fonte.selecionar.mock.calls[0];
    expect(
      screen.getByRole("link", { name: "Revisar sites e orçamento" }),
    ).toHaveAttribute("href", `/prospectar/${id}/investigacao`);
    expect(fonte.base.execucoesCriadas()).toHaveLength(8);
  });

  it("outra seleção depois da feita (409) diz como a existente foi feita e não muda nada", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario, { ...PLANO_PADRAO, manual: true });
    const id = (await fonte.criar.mock.results[0].value).prospecting_run_id;
    await fonte.base.selecionar(id, { modo: "automatica" });
    await usuario.click(
      screen.getByRole("checkbox", { name: /Empresa Exemplo 01/ }),
    );
    await usuario.click(botao("Selecionar os escolhidos"));
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("A seleção não foi feita.");
    expect(alerta).toHaveTextContent(MENSAGENS.selecao_ja_feita);
    expect(alerta).toHaveTextContent(
      "Ela foi feita no modo automático, com 8 candidatos.",
    );
    expect(fonte.base.execucoesCriadas()).toHaveLength(8);
    expect(botao("Selecionar os escolhidos")).toHaveFocus();
  });

  it("o 409 sem como ler a seleção existente mostra só a mensagem fixa", async () => {
    const fonte = fonteEspionada();
    fonte.selecionar.mockRejectedValueOnce(new ErroFonte("selecao_ja_feita"));
    fonte.ler.mockRejectedValueOnce(new ErroFonte("sem_resposta"));
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    await usuario.click(botao("Selecionar todos os candidatos"));
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(MENSAGENS.selecao_ja_feita);
    expect(alerta).not.toHaveTextContent("Ela foi feita");
  });

  it.each([
    "selecao_invalida",
    "prospeccao_inexistente",
    "corpo_invalido",
    "prospeccao_indisponivel",
    "sem_resposta",
  ] as const)(
    "o erro %s mostra a sua mensagem fixa e deixa tentar de novo",
    async (codigo) => {
      const fonte = fonteEspionada();
      fonte.selecionar.mockRejectedValueOnce(new ErroFonte(codigo));
      const usuario = preparar();
      renderProspectar(fonte);
      await revisar(usuario);
      await usuario.click(botao("Selecionar todos os candidatos"));
      expect(await screen.findByRole("alert")).toHaveTextContent(
        MENSAGENS[codigo],
      );
      await usuario.click(botao("Selecionar todos os candidatos"));
      await screen.findByRole("heading", { level: 2, name: "Seleção feita" });
    },
  );

  it("depois da seleção, Nova prospecção volta ao formulário vazio", async () => {
    const usuario = preparar();
    renderProspectar(fonteEspionada());
    await revisar(usuario);
    await usuario.click(botao("Selecionar todos os candidatos"));
    await screen.findByRole("heading", { level: 2, name: "Seleção feita" });
    await usuario.click(botao("Nova prospecção"));
    expect(await screen.findByLabelText(/^UFs/)).toHaveValue("");
  });
});

describe("duplicar", () => {
  it("abre o passo da confirmação sem enviar nada; só confirmar duplica, com a meta e o orçamento do plano congelado", async () => {
    const fonte = fonteEspionada();
    // O plano congelado tem outra meta e outro orçamento que o do formulário.
    fonte.criar.mockImplementationOnce(async (plano) =>
      fonte.base.criar(
        { ...plano, meta: 5, orcamento: 50 },
        { meta: 5, orcamento: 50 },
      ),
    );
    const usuario = preparar();
    renderProspectar(fonte);
    await preencher(usuario);
    await usuario.click(botao("Revisar plano"));
    await criarPrevia(usuario);
    await usuario.click(botao("Duplicar prospecção"));
    const passo = screen.getByRole("heading", {
      level: 3,
      name: "Duplicar prospecção",
    });
    expect(passo).toHaveFocus();
    expect(fonte.duplicar).not.toHaveBeenCalled();
    expect(passo.closest("section")).toHaveTextContent("até 50 registros");
    await usuario.click(
      botao("Confirmar orçamento de 50 registros e duplicar"),
    );
    await waitFor(() => expect(fonte.duplicar).toHaveBeenCalledTimes(1));
    expect(fonte.duplicar).toHaveBeenCalledWith("pr-01", {
      meta: 5,
      orcamento: 50,
    });
    expect(await screen.findByText("pr-02")).toBeVisible();
    expect(screen.getByText(/duplicada de/)).toHaveTextContent("pr-01");
    expect(
      await screen.findByRole("table", { name: "Candidatos da prévia" }),
    ).toBeVisible();
  });

  it("a cópia tem a prévia e a seleção próprias: selecionar a cópia não toca a original", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    await usuario.click(botao("Duplicar prospecção"));
    await usuario.click(
      botao(/^Confirmar orçamento de 100 registros e duplicar/),
    );
    await screen.findByText(/duplicada de/);
    await usuario.click(botao("Selecionar todos os candidatos"));
    await screen.findByRole("heading", { level: 2, name: "Seleção feita" });
    expect(fonte.selecionar).toHaveBeenCalledWith("pr-02", {
      modo: "automatica",
    });
    expect((await fonte.base.ler("pr-01")).estado).toBe("previa_pronta");
  });

  it("depois da seleção também dá para duplicar", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    await usuario.click(botao("Selecionar todos os candidatos"));
    await screen.findByRole("heading", { level: 2, name: "Seleção feita" });
    await usuario.click(botao("Duplicar prospecção"));
    await usuario.click(
      botao(/^Confirmar orçamento de 100 registros e duplicar/),
    );
    expect(
      await screen.findByRole("heading", {
        level: 2,
        name: "Prospecção criada",
      }),
    ).toBeVisible();
    expect(fonte.duplicar).toHaveBeenCalledWith("pr-01", {
      meta: 8,
      orcamento: 100,
    });
  });

  it("erro ao duplicar mostra a mensagem fixa e mantém a prospecção; cancelar fecha o passo", async () => {
    const fonte = fonteEspionada();
    fonte.duplicar.mockRejectedValueOnce(
      new ErroFonte("orcamento_nao_confirmado"),
    );
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    await usuario.click(botao("Duplicar prospecção"));
    await usuario.click(
      botao(/^Confirmar orçamento de 100 registros e duplicar/),
    );
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("A prospecção não foi duplicada.");
    expect(alerta).toHaveTextContent(MENSAGENS.orcamento_nao_confirmado);
    expect(
      screen.getByRole("heading", { level: 2, name: "Prospecção criada" }),
    ).toBeVisible();
    await usuario.click(botao("Cancelar"));
    expect(botao("Duplicar prospecção")).toBeVisible();
  });

  it("duplo clique duplica uma vez só", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    await usuario.click(botao("Duplicar prospecção"));
    await usuario.dblClick(
      botao(/^Confirmar orçamento de 100 registros e duplicar/),
    );
    await screen.findByText(/duplicada de/);
    expect(fonte.duplicar).toHaveBeenCalledTimes(1);
    expect(fonte.base.leiturasDaFonte()).toBe(2);
  });
});

describe("selecionar não dispara dois pedidos seguidos", () => {
  it("clique duplo com a resposta pendente dispara uma chamada só", async () => {
    const fonte = fonteEspionada();
    const volta = segurarSelecao(fonte);
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    await usuario.dblClick(botao("Selecionar todos os candidatos"));
    expect(fonte.selecionar).toHaveBeenCalledTimes(1);
    expect(botao(/Selecionando/)).toBeDisabled();
    volta.resolver();
    await screen.findByRole("heading", { level: 2, name: "Seleção feita" });
    expect(fonte.selecionar).toHaveBeenCalledTimes(1);
    expect(fonte.base.execucoesCriadas()).toHaveLength(8);
  });

  it("um gesto de dois cliques com a fonte padrão, que responde na hora, seleciona uma vez só", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    await usuario.dblClick(botao("Selecionar todos os candidatos"));
    await screen.findByRole("heading", { level: 2, name: "Seleção feita" });
    expect(fonte.selecionar).toHaveBeenCalledTimes(1);
    expect(fonte.base.execucoesCriadas()).toHaveLength(8);
  });

  it("dois cliques de gestos separados, mas o segundo já com a fonte respondida, também viram um só", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    const selecionar = botao("Selecionar todos os candidatos");
    await act(async () => {
      fireEvent.click(selecionar, { detail: 1 });
      fireEvent.click(selecionar, { detail: 2 });
    });
    await screen.findByRole("heading", { level: 2, name: "Seleção feita" });
    expect(fonte.selecionar).toHaveBeenCalledTimes(1);
  });

  it("dois cliques antes de a tela redesenhar viram um pedido", async () => {
    const fonte = fonteEspionada();
    const volta = segurarSelecao(fonte);
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario, { ...PLANO_PADRAO, manual: true });
    await usuario.click(
      screen.getByRole("checkbox", { name: /Empresa Exemplo 01/ }),
    );
    const selecionar = botao("Selecionar os escolhidos");
    act(() => {
      fireEvent.click(selecionar);
      fireEvent.click(selecionar);
    });
    await waitFor(() => expect(fonte.selecionar).toHaveBeenCalledTimes(1));
    volta.resolver();
    await screen.findByRole("heading", { level: 2, name: "Seleção feita" });
    expect(fonte.base.execucoesCriadas()).toHaveLength(1);
  });

  it("se o primeiro pedido falha na hora, o segundo clique do mesmo gesto não tenta de novo", async () => {
    const fonte = fonteEspionada();
    fonte.selecionar.mockRejectedValueOnce(new ErroFonte("sem_resposta"));
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    await usuario.dblClick(botao("Selecionar todos os candidatos"));
    await screen.findByText(MENSAGENS.sem_resposta);
    expect(fonte.selecionar).toHaveBeenCalledTimes(1);
    expect(fonte.base.execucoesCriadas()).toHaveLength(0);
  });

  it("depois de selecionar com sucesso, um clique atrasado não seleciona de novo, mesmo que a tela ainda mostre o botão", async () => {
    const fonte = fonteEspionada();
    const criada = await fonte.base.criar(PLANO, { meta: 8, orcamento: 100 });
    const aoSelecionada = vi.fn();
    const usuario = preparar();
    render(
      <ProspeccaoProvider fonte={fonte}>
        <ProspectarSelecao
          prospeccao={criada}
          manual={false}
          selecionados={new Set()}
          aoSelecionada={aoSelecionada}
        />
      </ProspeccaoProvider>,
    );
    const selecionar = botao("Selecionar todos os candidatos");
    await usuario.click(selecionar);
    await waitFor(() => expect(aoSelecionada).toHaveBeenCalledTimes(1));
    await usuario.click(selecionar);
    expect(fonte.selecionar).toHaveBeenCalledTimes(1);
    expect(fonte.base.execucoesCriadas()).toHaveLength(8);
  });

  it("duplo clique em criar a prévia, com a fonte que responde na hora, cria uma só", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisarPlano(usuario);
    await usuario.click(botao(/^Confirmar orçamento de/));
    await usuario.dblClick(botao("Criar prévia"));
    await screen.findByRole("heading", { level: 2, name: "Prospecção criada" });
    expect(fonte.criar).toHaveBeenCalledTimes(1);
    expect(fonte.base.leiturasDaFonte()).toBe(1);
  });
});
