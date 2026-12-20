import { act, fireEvent, render, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ProspeccaoProvider } from "../prospeccao/contexto";
import { ErroFonte } from "../prospeccao/fonte";
import type { QueryPlan } from "../prospeccao/tipos";
import {
  adiavel,
  fonteEspionada,
  identidadesDaPagina,
  linhasDaPrevia,
  PLANO_PADRAO,
  preencher,
  renderProspectar,
  revisar,
  segurarInicio,
  tabelaDaPrevia,
} from "../test/prospeccao";
import { screen, userEvent, within } from "../test/render";
import { ProspectarInicio } from "./ProspectarInicio";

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

async function confirmar(usuario = preparar()) {
  await usuario.click(botao(/^Confirmar orçamento/));
  await screen.findByText(/Orçamento de .* confirmado\./);
}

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
    expect(screen.getByText("Dados de exemplo")).toBeVisible();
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
    expect(fonte.criarPlano).not.toHaveBeenCalled();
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
    expect(fonte.criarPlano).not.toHaveBeenCalled();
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
    expect(fonte.criarPlano).not.toHaveBeenCalled();
  });

  it("campo em branco de ICP e oferta vira ausente", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await preencher(usuario, { ufs: "RJ", meta: "8", orcamento: "100" });
    await usuario.click(botao("Revisar plano"));
    await screen.findByRole("heading", { level: 2, name: "Revisão do plano" });
    expect(fonte.criarPlano).toHaveBeenCalledWith(
      expect.objectContaining({
        ufs: ["RJ"],
        icp: null,
        oferta: null,
        escopo: "ambas",
      }),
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

describe("estado de erro e carregamento ao criar o plano", () => {
  it("erro da fonte aparece com o motivo e deixa tentar de novo, sem perder o que foi digitado", async () => {
    const fonte = fonteEspionada();
    fonte.criarPlano.mockRejectedValueOnce(
      new ErroFonte("indisponivel", "Fonte fora do ar."),
    );
    const usuario = preparar();
    renderProspectar(fonte);
    await preencher(usuario);
    await usuario.click(botao("Revisar plano"));
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("Não foi possível criar o plano.");
    expect(alerta).toHaveTextContent("Fonte fora do ar.");
    expect(screen.getByLabelText(/^UFs/)).toHaveValue("RJ");
    await usuario.click(botao("Revisar plano"));
    expect(
      await screen.findByRole("heading", {
        level: 2,
        name: "Revisão do plano",
      }),
    ).toBeVisible();
    expect(fonte.criarPlano).toHaveBeenCalledTimes(2);
  });

  it("enquanto o plano é criado o botão mostra o andamento e um segundo envio não sai", async () => {
    const fonte = fonteEspionada();
    const espera = adiavel<Awaited<ReturnType<typeof fonte.base.criarPlano>>>();
    fonte.criarPlano.mockReturnValueOnce(espera.promessa);
    const usuario = preparar();
    renderProspectar(fonte);
    await preencher(usuario);
    const enviar = botao("Revisar plano");
    act(() => {
      fireEvent.click(enviar);
      fireEvent.click(enviar);
    });
    expect(
      await screen.findByRole("button", { name: "Criando o plano…" }),
    ).toBeVisible();
    expect(fonte.criarPlano).toHaveBeenCalledTimes(1);
    espera.resolver(
      await fonte.base.criarPlano({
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
      }),
    );
    await screen.findByRole("heading", { level: 2, name: "Revisão do plano" });
  });
});

describe("revisão do plano e prévia", () => {
  it("mostra o plano normalizado, a meta como alvo e o orçamento, com o foco no título", async () => {
    const usuario = preparar();
    renderProspectar(fonteEspionada());
    await revisar(usuario, {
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
    fonte.lerPrevia.mockRejectedValueOnce(
      new ErroFonte("indisponivel", "Prévia fora do ar."),
    );
    const usuario = preparar();
    renderProspectar(fonte);
    await preencher(usuario);
    await usuario.click(botao("Revisar plano"));
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("Não foi possível carregar a prévia.");
    expect(alerta).toHaveTextContent("Prévia fora do ar.");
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
    fonte.lerPrevia.mockRejectedValueOnce(
      new ErroFonte("cursor_invalido", "O cursor é de outro plano."),
    );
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
    fonte.lerPrevia.mockRejectedValueOnce(
      new ErroFonte("indisponivel", "Prévia fora do ar."),
    );
    await usuario.click(botao("Próxima página"));
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("Prévia fora do ar.");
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
    fonte.lerPrevia.mockRejectedValueOnce(
      new ErroFonte("indisponivel", "Prévia fora do ar."),
    );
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
    await preencher(usuario);
    await usuario.click(botao("Revisar plano"));
    expect(await screen.findByText("Carregando a prévia…")).toBeVisible();
    espera.resolver(
      await fonte.base.lerPrevia(
        (await fonte.criarPlano.mock.results[0].value).plano_sha256,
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

describe("orçamento confirmado antes de iniciar", () => {
  it("sem confirmar, iniciar fica desligado e a fonte não é chamada", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    const iniciar = botao("Iniciar prospecção");
    expect(iniciar).toBeDisabled();
    expect(
      screen.getByText("Confirme o orçamento para poder iniciar."),
    ).toBeVisible();
    await usuario.click(iniciar);
    fireEvent.click(iniciar);
    expect(fonte.iniciar).not.toHaveBeenCalled();
    expect(fonte.confirmarOrcamento).not.toHaveBeenCalled();
  });

  it("o passo diz o orçamento e a meta como alvo; confirmar habilita iniciar e leva o foco ao aviso", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    const passo = screen.getByRole("region", { name: "Orçamento e início" });
    expect(passo).toHaveTextContent("até 100 registros das fontes");
    expect(passo).toHaveTextContent("chegar a 8 candidatos");
    expect(passo).toHaveTextContent("A meta é um alvo, não uma promessa");
    await usuario.click(botao("Confirmar orçamento de 100 registros"));
    const status = await screen.findByText(
      "Orçamento de 100 registros confirmado.",
    );
    expect(status).toHaveFocus();
    expect(fonte.confirmarOrcamento).toHaveBeenCalledWith(
      expect.any(String),
      100,
    );
    expect(botao("Iniciar prospecção")).toBeEnabled();
  });

  it("falha ao confirmar mostra o motivo e devolve o foco ao botão", async () => {
    const fonte = fonteEspionada();
    fonte.confirmarOrcamento.mockRejectedValueOnce(
      new ErroFonte("indisponivel", "Sem resposta."),
    );
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    await usuario.click(botao(/^Confirmar orçamento/));
    const alerta = await screen.findByText(
      /Não foi possível confirmar: Sem resposta\./,
    );
    expect(alerta).toBeVisible();
    await waitFor(() => expect(botao(/^Confirmar orçamento/)).toHaveFocus());
    expect(botao("Iniciar prospecção")).toBeDisabled();
  });

  it("voltar para editar e rever o plano exige confirmar de novo", async () => {
    const usuario = preparar();
    renderProspectar(fonteEspionada());
    await revisar(usuario);
    await confirmar(usuario);
    await usuario.click(botao("Editar plano"));
    await usuario.click(botao("Revisar plano"));
    await screen.findByRole("heading", { level: 2, name: "Revisão do plano" });
    expect(botao("Iniciar prospecção")).toBeDisabled();
  });
});

describe("iniciar: automático e manual passam pela mesma operação", () => {
  it("automático: uma chamada a iniciar, com a seleção automática e a confirmação do orçamento", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    await confirmar(usuario);
    await usuario.click(botao("Iniciar prospecção"));
    await screen.findByRole("heading", {
      level: 2,
      name: "Início simulado da prospecção",
    });
    expect(fonte.iniciar).toHaveBeenCalledTimes(1);
    expect(fonte.selecionar).not.toHaveBeenCalled();
    const [pedido] = fonte.iniciar.mock.calls[0];
    expect(pedido.selecao).toEqual({ modo: "automatica" });
    expect(pedido.confirmacao).toEqual({
      plano_sha256: pedido.plano_sha256,
      meta: 8,
      orcamento: 100,
    });
  });

  it("manual: valida a seleção na fonte e chama a mesma iniciar, só com os escolhidos", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario, { ...PLANO_PADRAO, manual: true });
    await confirmar(usuario);
    for (const n of ["01", "02"])
      await usuario.click(
        screen.getByRole("checkbox", {
          name: new RegExp(`Empresa Exemplo ${n}`),
        }),
      );
    await usuario.click(botao("Iniciar prospecção"));
    await screen.findByRole("heading", {
      level: 2,
      name: "Início simulado da prospecção",
    });
    expect(fonte.selecionar).toHaveBeenCalledTimes(1);
    expect(fonte.iniciar).toHaveBeenCalledTimes(1);
    const [pedido] = fonte.iniciar.mock.calls[0];
    expect(pedido.selecao.modo).toBe("manual");
    expect(pedido.selecao).toEqual({
      modo: "manual",
      identidades: fonte.selecionar.mock.calls[0][1],
    });
    expect(
      (pedido.selecao as { identidades: string[] }).identidades,
    ).toHaveLength(2);
    // Mesma forma de pedido nos dois modos: só a seleção muda.
    const { selecao: _s, ...resto } = pedido;
    expect(Object.keys(resto).sort()).toEqual(["confirmacao", "plano_sha256"]);
  });

  it("manual sem ninguém selecionado não inicia e diz por quê", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario, { ...PLANO_PADRAO, manual: true });
    await confirmar(usuario);
    const iniciar = botao("Iniciar prospecção");
    expect(iniciar).toBeDisabled();
    expect(iniciar).toHaveAccessibleDescription(
      /Nenhum candidato selecionado\. Escolha ao menos um/,
    );
    await usuario.click(iniciar);
    expect(fonte.iniciar).not.toHaveBeenCalled();
  });

  it("depois de iniciar, diz que o início é simulado, sem fila nem atalho para execuções, e deixa começar outra do zero", async () => {
    const usuario = preparar();
    renderProspectar(fonteEspionada());
    await revisar(usuario);
    await confirmar(usuario);
    await usuario.click(botao("Iniciar prospecção"));
    const titulo = await screen.findByRole("heading", {
      level: 2,
      name: "Início simulado da prospecção",
    });
    expect(titulo).toHaveFocus();
    const aviso = screen.getByRole("status");
    expect(aviso).toHaveTextContent("pr-01");
    expect(aviso).toHaveTextContent("é simulado, com dados de exemplo");
    expect(aviso).toHaveTextContent("Nenhuma execução foi criada");
    // O monitor não mostra o registro: nada de fila nem de atalho (L-082).
    expect(document.body).not.toHaveTextContent(/entrou na fila|na fila/);
    expect(
      screen.queryByRole("link", { name: /execuções/i }),
    ).not.toBeInTheDocument();
    await usuario.click(botao("Nova prospecção"));
    expect(screen.getByLabelText(/^UFs/)).toHaveValue("");
    expect(
      screen.getByRole("heading", { level: 2, name: "Plano da prospecção" }),
    ).toHaveFocus();
  });

  it("erro ao iniciar mostra o motivo, mantém a confirmação e deixa tentar de novo", async () => {
    const fonte = fonteEspionada();
    fonte.iniciar.mockRejectedValueOnce(
      new ErroFonte("indisponivel", "Fila cheia."),
    );
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    await confirmar(usuario);
    await usuario.click(botao("Iniciar prospecção"));
    expect(
      await screen.findByText(/Não foi possível iniciar: Fila cheia\./),
    ).toBeVisible();
    await waitFor(() => expect(botao("Iniciar prospecção")).toHaveFocus());
    await usuario.click(botao("Iniciar prospecção"));
    await screen.findByRole("heading", {
      level: 2,
      name: "Início simulado da prospecção",
    });
    expect(fonte.iniciar).toHaveBeenCalledTimes(2);
    expect(fonte.base.iniciadas()).toHaveLength(1);
  });

  it("se a fonte recusa a confirmação, a tela pede para confirmar de novo", async () => {
    const fonte = fonteEspionada();
    fonte.iniciar.mockRejectedValueOnce(
      new ErroFonte(
        "orcamento_nao_confirmado",
        "Confirme o orçamento do plano antes de iniciar.",
      ),
    );
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    await confirmar(usuario);
    await usuario.click(botao("Iniciar prospecção"));
    await screen.findByText(/Confirme o orçamento do plano antes de iniciar\./);
    expect(botao(/^Confirmar orçamento/)).toBeEnabled();
    expect(botao("Iniciar prospecção")).toBeDisabled();
  });
});

describe("iniciar não dispara dois pedidos seguidos", () => {
  it("clique duplo com a resposta pendente dispara uma chamada só", async () => {
    const fonte = fonteEspionada();
    const volta = segurarInicio(fonte);
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    await confirmar(usuario);
    await usuario.dblClick(botao("Iniciar prospecção"));
    expect(fonte.iniciar).toHaveBeenCalledTimes(1);
    expect(botao(/Iniciando/)).toBeDisabled();
    volta.resolver();
    await screen.findByRole("heading", {
      level: 2,
      name: "Início simulado da prospecção",
    });
    expect(fonte.iniciar).toHaveBeenCalledTimes(1);
    expect(fonte.base.iniciadas()).toHaveLength(1);
  });

  it("um gesto de dois cliques com a fonte padrão, que responde na hora, inicia uma só prospecção", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    await confirmar(usuario);
    await usuario.dblClick(botao("Iniciar prospecção"));
    await screen.findByRole("heading", {
      level: 2,
      name: "Início simulado da prospecção",
    });
    expect(fonte.base.iniciadas().map((i) => i.prospecting_run_id)).toEqual([
      "pr-01",
    ]);
    expect(fonte.iniciar).toHaveBeenCalledTimes(1);
  });

  it("dois cliques de gestos separados, mas o segundo já com a fonte respondida, também viram um só", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    await confirmar(usuario);
    const iniciar = botao("Iniciar prospecção");
    await act(async () => {
      fireEvent.click(iniciar, { detail: 1 });
      fireEvent.click(iniciar, { detail: 2 });
    });
    await screen.findByRole("heading", {
      level: 2,
      name: "Início simulado da prospecção",
    });
    expect(fonte.iniciar).toHaveBeenCalledTimes(1);
    expect(fonte.base.iniciadas()).toHaveLength(1);
  });

  it("dois cliques antes de a tela redesenhar viram um pedido (manual inclui a seleção uma vez)", async () => {
    const fonte = fonteEspionada();
    const volta = segurarInicio(fonte);
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario, { ...PLANO_PADRAO, manual: true });
    await confirmar(usuario);
    await usuario.click(
      screen.getByRole("checkbox", { name: /Empresa Exemplo 01/ }),
    );
    const iniciar = botao("Iniciar prospecção");
    act(() => {
      fireEvent.click(iniciar);
      fireEvent.click(iniciar);
    });
    await waitFor(() => expect(fonte.iniciar).toHaveBeenCalledTimes(1));
    expect(fonte.selecionar).toHaveBeenCalledTimes(1);
    volta.resolver();
    await screen.findByRole("heading", {
      level: 2,
      name: "Início simulado da prospecção",
    });
    expect(fonte.base.iniciadas()).toHaveLength(1);
  });

  it("se o primeiro pedido falha na hora, o segundo clique do mesmo gesto não tenta de novo", async () => {
    const fonte = fonteEspionada();
    fonte.iniciar.mockRejectedValueOnce(
      new ErroFonte("indisponivel", "Fila cheia."),
    );
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    await confirmar(usuario);
    await usuario.dblClick(botao("Iniciar prospecção"));
    await screen.findByText(/Não foi possível iniciar: Fila cheia\./);
    expect(fonte.iniciar).toHaveBeenCalledTimes(1);
    expect(fonte.base.iniciadas()).toHaveLength(0);
  });

  it("depois de iniciar com sucesso, um clique atrasado não inicia outra prospecção, mesmo que a tela ainda mostre o botão", async () => {
    const fonte = fonteEspionada();
    const plano = (await fonte.base.criarPlano(PLANO)).plano_sha256;
    const aoIniciada = vi.fn();
    const usuario = preparar();
    render(
      <ProspeccaoProvider fonte={fonte}>
        <ProspectarInicio
          sha={plano}
          plano={PLANO}
          manual={false}
          selecionados={new Set()}
          aoIniciada={aoIniciada}
        />
      </ProspeccaoProvider>,
    );
    await confirmar(usuario);
    const iniciar = botao("Iniciar prospecção");
    await usuario.click(iniciar);
    await waitFor(() => expect(aoIniciada).toHaveBeenCalledTimes(1));
    await usuario.click(iniciar);
    expect(fonte.iniciar).toHaveBeenCalledTimes(1);
    expect(fonte.base.iniciadas()).toHaveLength(1);
  });

  it("duplo clique em confirmar o orçamento também sai uma vez", async () => {
    const fonte = fonteEspionada();
    const usuario = preparar();
    renderProspectar(fonte);
    await revisar(usuario);
    await usuario.dblClick(botao(/^Confirmar orçamento/));
    await screen.findByText(/Orçamento de .* confirmado\./);
    expect(fonte.confirmarOrcamento).toHaveBeenCalledTimes(1);
  });
});
