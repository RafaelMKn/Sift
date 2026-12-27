import { act, render, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  AUSENTE,
  conflito,
  DESATUALIZADO,
  detalhe,
  GRAVADO_EM,
  json,
  LIDO_EM,
  leitura,
  pagina,
  presente,
  RESTRITO,
  recusa,
  resumo,
  servir,
  unidade,
} from "../test/empresas";
import { adiavel } from "../test/execucoes";
import { renderComRota, screen, userEvent, within } from "../test/render";
import Empresa from "./Empresa";
import Empresas from "./Empresas";

afterEach(() => vi.unstubAllGlobals());

const abrir = (id = "a") =>
  renderComRota(<Empresa />, {
    rota: `/empresas/${id}`,
    caminho: "/empresas/:id",
  });

const regiao = async (name: string | RegExp) =>
  within(await screen.findByRole("region", { name }));

describe("carregando, erro e empresa que não existe", () => {
  it("diz que está carregando e troca pela página", async () => {
    const espera = adiavel<Response>();
    servir(() => espera.promessa);
    abrir();
    expect(screen.getByRole("status")).toHaveTextContent(
      "Carregando a empresa…",
    );
    await act(async () => espera.resolver(json(detalhe("a", "Exemplo"))));
    expect(
      screen.getByRole("heading", { level: 1, name: "Exemplo" }),
    ).toBeVisible();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("no erro, mostra o motivo, tenta de novo e leva o foco ao título", async () => {
    const usuario = userEvent.setup();
    servir((_, vez) =>
      vez === 1
        ? recusa(500, "leitura_falhou", "Não foi possível ler a base.")
        : json(detalhe("a", "Exemplo")),
    );
    abrir();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Não foi possível ler a base.",
    );
    screen.getByRole("button", { name: "Tentar de novo" }).focus();
    await usuario.keyboard("{Enter}");
    expect(
      await screen.findByRole("heading", { level: 1, name: "Exemplo" }),
    ).toHaveFocus();
  });

  it("404 diz que não existe, sem erro nem nome, e volta para a lista", async () => {
    servir(() => recusa(404, "empresa_inexistente", "Empresa não encontrada."));
    abrir("de-outro-workspace");
    expect(
      await screen.findByRole("heading", { name: "Empresa não encontrada" }),
    ).toBeVisible();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("de-outro-workspace");
    expect(
      screen.getByRole("link", { name: "Ver as empresas" }),
    ).toHaveAttribute("href", "/empresas");
  });
});

it("mostra a identidade com a fonte e a data de cada valor", async () => {
  servir(() =>
    json(
      detalhe("a", "Exemplo", {
        razao_social: presente("EXEMPLO LTDA"),
        cnpj_raiz: presente("15740317", { fonte: null, lido_em: null }),
        cnae_principal: presente("4781400"),
        uf: RESTRITO,
        municipio: conflito(["Campinas", "rfb"], ["Santos", "osm"]),
        situacao: DESATUALIZADO,
        origens: ["osm", "rfb"],
      }),
    ),
  );
  abrir();
  const identidade = await regiao("Identidade");
  const valor = (rotulo: string) =>
    identidade.getByText(rotulo, { selector: "dt" }).nextElementSibling;
  expect(valor("Razão social")).toHaveTextContent(
    "EXEMPLO LTDAReceita Federal · lido em 18/12/2026",
  );
  expect(valor("Nome fantasia")).toHaveTextContent(/^Não informado$/);
  expect(valor("CNPJ raiz")).toHaveTextContent(
    "15.740.317Fonte não registrada · gravado em 19/12/2026",
  );
  expect(valor("CNAE principal")).toHaveTextContent("4781-4/00");
  expect(valor("UF")).toHaveTextContent(
    "RestritoA fonte não permite mostrar o valor.OpenStreetMap",
  );
  expect(valor("Município")).toHaveTextContent(
    /^ConflitanteCampinas.*Santos.*$/,
  );
  expect(valor("Situação cadastral")).toHaveTextContent("AtivaDesatualizado");
  expect(
    identidade.getByText(
      "Origem das leituras: OpenStreetMap, Receita Federal.",
    ),
  ).toBeVisible();
});

describe("test_issue_313_aviso_de_endereco_residencial", () => {
  const aviso = "Não mostramos o endereço porque pode ser residencial.";
  const mascarado = "Exemplo ***.***.***-**";
  const matriz = unidade("u1", {
    municipio: presente("Campinas"),
    uf: presente("SP"),
  });

  it.each([
    ["nome", mascarado, AUSENTE, [matriz]],
    [
      "segunda leitura da razão social",
      "Exemplo",
      conflito(["Exemplo", "osm"], [mascarado, "rfb"]),
      [matriz],
    ],
    [
      "ambos e duas unidades",
      mascarado,
      presente(mascarado),
      [matriz, unidade("u2")],
    ],
  ])(
    "avisa uma vez em Identidade com máscara em %s",
    async (_, nome, razao, unidades) => {
      servir(() =>
        json(
          detalhe("a", nome, {
            razao_social: razao,
            unidades,
            total_de_unidades: unidades.length,
          }),
        ),
      );
      abrir();
      expect((await regiao("Identidade")).getByText(aviso)).toBeVisible();
      expect(screen.getAllByText(aviso)).toHaveLength(1);
      const secao = await regiao(`Unidades (${unidades.length})`);
      expect(secao.getByText("Campinas")).toBeVisible();
      expect(secao.getByText("SP")).toBeVisible();
      for (const campo of secao.getAllByText("Endereço")) {
        expect(campo.nextElementSibling).toHaveTextContent(/^Não informado$/);
      }
    },
  );

  it.each([
    ["ausência comum", "Exemplo", [matriz]],
    ["máscara incompleta", "Exemplo ***.***.***-*", [matriz]],
    ["empresa sem unidades", mascarado, []],
    [
      "endereço restrito pela fonte",
      mascarado,
      [unidade("u1", { endereco: RESTRITO })],
    ],
  ])("não avisa em caso de %s", async (_, nome, unidades) => {
    servir(() =>
      json(
        detalhe("a", nome, { unidades, total_de_unidades: unidades.length }),
      ),
    );
    abrir();
    await regiao("Identidade");
    expect(screen.queryByText(aviso)).not.toBeInTheDocument();
  });

  it.each(["Exemplo", mascarado])(
    "preserva o endereço visível de %s sem aviso",
    async (nome) => {
      const endereco = "Rua Exemplo, 10";
      servir(() =>
        json(
          detalhe("a", nome, {
            unidades: [matriz, unidade("u2", { endereco: presente(endereco) })],
            total_de_unidades: 2,
          }),
        ),
      );
      abrir();
      expect((await regiao("Unidades (2)")).getByText(endereco)).toBeVisible();
      expect(screen.queryByText(aviso)).not.toBeInTheDocument();
    },
  );
});

it("liga apelido e contato à empresa ou à unidade e mascara o CPF como veio", async () => {
  const nome = "Fulana ***.***.***-**";
  servir(() =>
    json(
      detalhe("a", nome, {
        unidades: [
          unidade("u1", { cnpj: presente("15740317000131") }),
          unidade("u2"),
        ],
        apelidos: [
          {
            nome,
            origem: "razao_social",
            gravado_em: GRAVADO_EM,
            establishment_id: null,
          },
          {
            nome: "Loja Exemplo",
            origem: "nome_fantasia",
            gravado_em: GRAVADO_EM,
            establishment_id: "u2",
          },
        ],
        contatos: [
          {
            campo: "telefone",
            estado: "presente",
            leitura: leitura("(11) 5555-0101", {
              fonte: "https://www.example.com/contato",
            }),
            establishment_id: "u1",
            bloqueado: false,
          },
          {
            campo: "email",
            estado: "restrito",
            leitura: { ...leitura(""), valor: null },
            establishment_id: null,
            bloqueado: false,
          },
        ],
        recursos: [
          {
            tipo: "url_canonica",
            valor: "https://www.example.com/",
            fonte: "rfb",
            lido_em: LIDO_EM,
            gravado_em: GRAVADO_EM,
          },
          {
            tipo: "dominio",
            valor: "example.com",
            fonte: "rfb",
            lido_em: null,
            gravado_em: GRAVADO_EM,
          },
        ],
      }),
    ),
  );
  abrir();
  expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent(
    nome,
  );
  const itens = async (nomeDaRegiao: string) =>
    (await regiao(nomeDaRegiao))
      .getAllByRole("listitem")
      .map((li) => li.textContent);
  const unidades = await regiao("Unidades (2)");
  expect(unidades.getByText("15.740.317/0001-31")).toBeVisible();
  expect(await itens("Apelidos (2)")).toEqual([
    `Empresa${nome}Razão social · gravado em 19/12/2026`,
    "Unidade 2Loja ExemploNome fantasia · gravado em 19/12/2026",
  ]);
  const contatos = await itens("Contatos (2)");
  expect(contatos[0]).toContain("Telefone · Unidade 1(11) 5555-0101");
  expect(contatos[1]).toContain(
    "E-mail · EmpresaRestritoA fonte não permite mostrar o valor.",
  );
  expect(
    (await regiao("Contatos (2)")).getByRole("link", {
      name: /www\.example\.com\/contato/,
    }),
  ).toHaveAttribute("href", "https://www.example.com/contato");
  const recursos = await regiao("Recursos (2)");
  expect(recursos.getAllByRole("link")).toHaveLength(1);
  expect(recursos.getByRole("link")).toHaveAttribute("rel", "noreferrer");
  expect(await itens("Recursos (2)")).toEqual([
    expect.stringContaining("Páginahttps://www.example.com/"),
    "Domínioexample.comReceita Federal · gravado em 19/12/2026",
  ]);
});

it("um valor que não é http nem https nunca vira link", async () => {
  servir(() =>
    json(
      detalhe("a", "Exemplo", {
        contatos: [
          {
            campo: "canal_de_atendimento",
            estado: "presente",
            leitura: leitura("javascript:alert(1)", {
              fonte: "javascript:alert(2)",
            }),
            establishment_id: null,
            bloqueado: false,
          },
        ],
      }),
    ),
  );
  abrir();
  const contatos = await regiao("Contatos (1)");
  expect(contatos.getByText("javascript:alert(1)")).toBeVisible();
  expect(contatos.queryByRole("link")).not.toBeInTheDocument();
});

it("sem nada gravado, cada seção diz isso, sem número, nota nem exemplo", async () => {
  servir(() => json(detalhe("a", "Exemplo", { origens: [] })));
  abrir();
  expect(
    (await regiao("Identidade")).getByText(
      "Nenhuma leitura de fonte gravada para esta empresa.",
    ),
  ).toBeVisible();
  for (const [titulo, texto] of [
    ["Unidades", "Nenhuma unidade gravada."],
    ["Contatos", "Nenhum contato gravado."],
    ["Apelidos", "Nenhum apelido gravado."],
    ["Recursos", "Nenhum site ou perfil gravado."],
  ])
    expect((await regiao(titulo)).getByText(texto)).toBeVisible();
  for (const [titulo, texto] of [
    ["Afirmações por rubrica", "Nenhuma afirmação gravada."],
    [
      "Oportunidades e briefing",
      "Nenhuma oportunidade gravada para esta empresa.",
    ],
    ["Linha do tempo da investigação", "Nenhuma investigação registrada."],
    ["Gates", "Nenhuma qualificação gravada para esta empresa."],
    ["Reputação", "Indisponível."],
  ])
    expect((await regiao(titulo)).getAllByText(texto)[0]).toBeVisible();
});

it("com duas unidades, cada situação e UF diz de quem é; com um valor só, não", async () => {
  const duas = (a: string, b: string) => ({
    estado: "presente" as const,
    leituras: [leitura(a), leitura(b)],
  });
  servir(() =>
    json(
      detalhe("a", "Exemplo", {
        situacao: duas("ativa", "baixada"),
        uf: duas("SP", "RJ"),
        municipio: presente("Campinas"),
        unidades: [
          unidade("u1", { situacao: presente("ativa"), uf: presente("SP") }),
          unidade("u2", {
            situacao: presente("baixada"),
            uf: presente("sp"),
            municipio: presente("Campinas"),
          }),
        ],
      }),
    ),
  );
  abrir();
  const identidade = await regiao("Identidade");
  const donos = identidade
    .getAllByText(/^(Unidade \d(, Unidade \d)?|Empresa)$/)
    .map((e) => e.textContent);
  // Situação: ativa (1), baixada (2). UF: SP nas duas, RJ só na empresa.
  expect(donos).toEqual([
    "Unidade 1",
    "Unidade 2",
    "Unidade 1, Unidade 2",
    "Empresa",
  ]);
});

it("abre com o foco no título e o nome mascarado na aba, e devolve a aba ao sair", async () => {
  document.title = "Sift";
  servir(() => json(detalhe("a", "Exemplo ***.***.***-**")));
  const { unmount } = abrir();
  const titulo = await screen.findByRole("heading", { level: 1 });
  // O foco vem num efeito, depois que o título aparece.
  await waitFor(() => expect(titulo).toHaveFocus());
  expect(document.title).toBe("Exemplo ***.***.***-** · Sift");
  unmount();
  expect(document.title).toBe("Sift");
});

function Endereco() {
  return <p data-testid="endereco">{useLocation().search}</p>;
}

it("abre pela lista e volta com os mesmos filtros", async () => {
  const usuario = userEvent.setup();
  servir((url) =>
    json(
      url.pathname === "/api/empresas"
        ? pagina([resumo("a/1", "Exemplo")])
        : detalhe("a/1", "Exemplo"),
    ),
  );
  render(
    <MemoryRouter initialEntries={["/empresas?q=exemplo&uf=SP"]}>
      <Routes>
        <Route path="/empresas" element={<Empresas />} />
        <Route path="/empresas/:id" element={<Empresa />} />
      </Routes>
      <Endereco />
    </MemoryRouter>,
  );
  await usuario.click(await screen.findByRole("link", { name: "Exemplo" }));
  await screen.findByRole("heading", { level: 1, name: "Exemplo" });
  await usuario.click(
    within(screen.getByRole("navigation", { name: "Localização" })).getByRole(
      "link",
      { name: "Empresas" },
    ),
  );
  await screen.findByRole("table", { name: "Empresas da base" });
  expect(screen.getByTestId("endereco")).toHaveTextContent("?q=exemplo&uf=SP");
});
