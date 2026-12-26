import { act } from "@testing-library/react";
import { useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { PaginaDeEmpresas } from "../empresas/tipos";
import {
  AUSENTE,
  conflito,
  DESATUALIZADO,
  json,
  pagina,
  presente,
  RESTRITO,
  recusa,
  resumo,
  servir,
} from "../test/empresas";
import { adiavel } from "../test/execucoes";
import { renderComRota, screen, userEvent, within } from "../test/render";
import Empresas from "./Empresas";

afterEach(() => vi.unstubAllGlobals());

const A = resumo("a", "Ábaco Sintético");
const B = resumo("b", "Bruma Exemplo");
const C = resumo("c", "Cacto Exemplo");

function Endereco() {
  return <p data-testid="endereco">{useLocation().search}</p>;
}

function abrir(rota = "/empresas", strict = false) {
  return renderComRota(
    <>
      <Empresas />
      <Endereco />
    </>,
    { rota, strict },
  );
}

const tabela = () => screen.findByRole("table", { name: "Empresas da base" });
const nomes = async () =>
  within(await tabela())
    .getAllByRole("link")
    .map((l) => l.textContent);
const botao = (name: string) => screen.getByRole("button", { name });
const filtro = (name: string) =>
  within(screen.getByRole("form", { name: "Filtrar empresas" })).getByLabelText(
    name,
  );
const celula = async (linha: RegExp, coluna: number) => {
  const l = within(await tabela()).getByRole("row", { name: linha });
  return within(l).getAllByRole("cell")[coluna];
};

describe("carregando, vazio e erro", () => {
  it("diz que está carregando e troca pela lista", async () => {
    const espera = adiavel<Response>();
    servir(() => espera.promessa);
    abrir();
    expect(screen.getByRole("status")).toHaveTextContent(
      "Carregando empresas…",
    );
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    await act(async () => espera.resolver(json(pagina([A]))));
    expect(await nomes()).toEqual(["Ábaco Sintético"]);
    expect(screen.queryByText("Carregando empresas…")).not.toBeInTheDocument();
  });

  it("base vazia não é filtro sem resultado", async () => {
    servir(() => json(pagina([])));
    abrir();
    expect(
      await screen.findByRole("heading", {
        name: "Nenhuma empresa na base ainda",
      }),
    ).toBeVisible();
    expect(screen.getByRole("link", { name: "Ver a Fila" })).toHaveAttribute(
      "href",
      "/",
    );
    expect(
      screen.queryByRole("button", { name: /ver todas/ }),
    ).not.toBeInTheDocument();
  });

  it("filtro sem resultado oferece limpar, e o foco vai para a lista", async () => {
    const usuario = userEvent.setup();
    servir((url) =>
      json(
        url.searchParams.has("q")
          ? pagina([], { total_na_base: 2 })
          : pagina([A, B]),
      ),
    );
    abrir("/empresas?q=nada");
    expect(
      await screen.findByRole("heading", {
        name: "Nenhuma empresa com esses filtros",
      }),
    ).toBeVisible();
    await usuario.click(botao("Limpar filtros e ver todas"));
    expect(await nomes()).toEqual(["Ábaco Sintético", "Bruma Exemplo"]);
    expect(screen.getByTestId("endereco")).toBeEmptyDOMElement();
    expect(filtro("Nome, apelido ou CNPJ")).toHaveValue("");
    expect(screen.getByRole("link", { name: "Ábaco Sintético" })).toHaveFocus();
  });

  it("no erro, mostra o motivo e tenta de novo pelo teclado", async () => {
    const usuario = userEvent.setup();
    servir((_, vez) =>
      vez === 3
        ? json(pagina([A]))
        : recusa(503, "banco_ocupado", "O banco está ocupado."),
    );
    abrir();
    const aviso = await screen.findByRole("alert");
    expect(aviso).toHaveTextContent("Não foi possível carregar as empresas.");
    expect(aviso).toHaveTextContent("O banco está ocupado.");
    expect(
      screen.queryByRole("heading", { name: /Nenhuma empresa/ }),
    ).not.toBeInTheDocument();
    botao("Tentar de novo").focus();
    await usuario.keyboard("{Enter}");
    // Falhou outra vez: o foco volta ao botão, e não ao começo da página.
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(botao("Tentar de novo")).toHaveFocus();
    await usuario.keyboard("{Enter}");
    expect(await nomes()).toEqual(["Ábaco Sintético"]);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ábaco Sintético" })).toHaveFocus();
  });
});

describe("filtros", () => {
  it("filtra pelo teclado, conta e guarda os filtros no endereço", async () => {
    const usuario = userEvent.setup();
    const pedidas = servir((url) =>
      json(
        url.searchParams.get("uf") === "SP"
          ? pagina([B], { total: 1, total_na_base: 3 })
          : pagina([A, B, C]),
      ),
    );
    abrir();
    expect(await screen.findByText("3 empresas na base.")).toBeVisible();
    await usuario.type(filtro("Nome, apelido ou CNPJ"), "bruma");
    // Digitar e escolher não relê a lista: só enviar.
    await usuario.selectOptions(filtro("UF"), "SP");
    expect(pedidas).toHaveLength(1);
    filtro("Nome, apelido ou CNPJ").focus();
    await usuario.keyboard("{Enter}");
    expect(
      await screen.findByText("1 empresa de 3 com esses filtros."),
    ).toBeVisible();
    expect(await nomes()).toEqual(["Bruma Exemplo"]);
    expect(pedidas[1].search).toBe("?q=bruma&uf=SP&tamanho=25");
    expect(screen.getByTestId("endereco")).toHaveTextContent("?q=bruma&uf=SP");
    expect(filtro("Nome, apelido ou CNPJ")).toHaveFocus();
  });

  it("os cinco filtros têm rótulo e vão com o valor que a rota espera", async () => {
    const usuario = userEvent.setup();
    const pedidas = servir(() => json(pagina([A])));
    abrir();
    await tabela();
    await usuario.selectOptions(filtro("Município"), "Niterói");
    await usuario.selectOptions(filtro("Situação cadastral"), "Baixada");
    await usuario.selectOptions(filtro("Origem"), "OpenStreetMap");
    await usuario.click(botao("Filtrar"));
    await tabela();
    expect(Object.fromEntries(pedidas[1].searchParams)).toEqual({
      municipio: "Niterói",
      situacao: "baixada",
      origem: "osm",
      tamanho: "25",
    });
  });

  it("abre com os filtros do endereço, mesmo um valor que a base não tem", async () => {
    const pedidas = servir(() => json(pagina([], { total_na_base: 2 })));
    abrir("/empresas?uf=AC&municipio=niteroi&outro=1");
    await screen.findByRole("heading", {
      name: "Nenhuma empresa com esses filtros",
    });
    expect(pedidas[0].search).toBe("?uf=AC&municipio=niteroi&tamanho=25");
    expect(filtro("UF")).toHaveValue("AC");
    expect(filtro("Município")).toHaveValue("Niterói");
  });

  it("filtrar de novo sem mudar nada relê a lista", async () => {
    const usuario = userEvent.setup();
    const pedidas = servir((_, vez) => json(pagina(vez === 1 ? [A] : [A, B])));
    abrir();
    await tabela();
    await usuario.click(botao("Filtrar"));
    expect(await screen.findByText("2 empresas na base.")).toBeVisible();
    expect(pedidas).toHaveLength(2);
  });

  it("descarta a resposta atrasada do filtro anterior", async () => {
    const usuario = userEvent.setup();
    const lenta = adiavel<Response>();
    servir((url) =>
      url.searchParams.get("q") === "lenta"
        ? lenta.promessa
        : json(pagina([C], { total_na_base: 3 })),
    );
    abrir("/empresas?q=lenta");
    await usuario.clear(filtro("Nome, apelido ou CNPJ"));
    await usuario.type(filtro("Nome, apelido ou CNPJ"), "cacto{Enter}");
    expect(await nomes()).toEqual(["Cacto Exemplo"]);
    await act(async () => lenta.resolver(json(pagina([A, B]))));
    expect(await nomes()).toEqual(["Cacto Exemplo"]);
    expect(screen.getByText("1 empresa de 3 com esses filtros.")).toBeVisible();
  });

  it("a falha atrasada do filtro anterior não aparece sobre a lista atual", async () => {
    const usuario = userEvent.setup();
    const lenta = adiavel<Response>();
    servir((url) =>
      url.searchParams.get("q") === "lenta"
        ? lenta.promessa
        : json(pagina([C], { total_na_base: 3 })),
    );
    abrir("/empresas?q=lenta");
    await usuario.clear(filtro("Nome, apelido ou CNPJ"));
    await usuario.type(filtro("Nome, apelido ou CNPJ"), "cacto{Enter}");
    expect(await nomes()).toEqual(["Cacto Exemplo"]);
    await act(async () =>
      lenta.resolver(recusa(500, "leitura_falhou", "Falha do pedido antigo.")),
    );
    expect(await nomes()).toEqual(["Cacto Exemplo"]);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("mostra a recusa do servidor a um filtro inválido do endereço", async () => {
    servir(() => recusa(422, "filtro_invalido", "`uf` precisa ser a sigla."));
    abrir("/empresas?uf=ZZ");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "`uf` precisa ser a sigla.",
    );
  });
});

describe("mais de uma página", () => {
  const primeira = pagina([A], { proximo: "a", total: 3, total_na_base: 3 });
  const segunda = pagina([B], { proximo: "b", total: 3, total_na_base: 3 });
  const ultima = pagina([C], { total: 3, total_na_base: 3 });
  const PAGINAS: Record<string, PaginaDeEmpresas> = { a: segunda, b: ultima };
  const porCursor = (url: URL) =>
    json(PAGINAS[url.searchParams.get("apos") ?? ""] ?? primeira);

  it("carrega até o fim sem repetir e leva o foco para a primeira nova", async () => {
    const usuario = userEvent.setup();
    const pedidas = servir(porCursor);
    abrir();
    expect(
      await screen.findByText("3 empresas na base. Mostrando 1."),
    ).toBeVisible();
    botao("Carregar mais").focus();
    await usuario.keyboard("{Enter}");
    expect(
      await screen.findByText("3 empresas na base. Mostrando 2."),
    ).toBeVisible();
    expect(botao("Carregar mais")).toHaveFocus();
    await usuario.keyboard("{Enter}");
    expect(await screen.findByText("3 empresas na base.")).toBeVisible();
    expect(await nomes()).toEqual([
      "Ábaco Sintético",
      "Bruma Exemplo",
      "Cacto Exemplo",
    ]);
    expect(pedidas.map((u) => u.searchParams.get("apos"))).toEqual([
      null,
      "a",
      "b",
    ]);
    expect(
      screen.queryByRole("button", { name: "Carregar mais" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Cacto Exemplo" })).toHaveFocus();
  });

  it("a mesma empresa em duas páginas aparece uma vez, e um clique a mais não repete o pedido", async () => {
    const usuario = userEvent.setup();
    const espera = adiavel<Response>();
    const pedidas = servir((url) =>
      url.searchParams.has("apos") ? espera.promessa : json(primeira),
    );
    abrir();
    await tabela();
    await usuario.dblClick(botao("Carregar mais"));
    expect(botao("Carregando…")).toHaveAttribute("aria-disabled", "true");
    await usuario.click(botao("Carregando…"));
    await act(async () =>
      espera.resolver(json(pagina([A, B, C], { total: 3 }))),
    );
    expect(await nomes()).toEqual([
      "Ábaco Sintético",
      "Bruma Exemplo",
      "Cacto Exemplo",
    ]);
    expect(pedidas).toHaveLength(2);
  });

  it("a falha mantém a lista e tenta a mesma página de novo", async () => {
    const usuario = userEvent.setup();
    const pedidas = servir((url, vez) =>
      vez === 2 ? Promise.reject(new TypeError("rede")) : porCursor(url),
    );
    abrir();
    await tabela();
    await usuario.click(botao("Carregar mais"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Não foi possível carregar mais empresas.",
    );
    expect(await nomes()).toEqual(["Ábaco Sintético"]);
    await usuario.click(botao("Tentar de novo"));
    expect(
      await screen.findByText("3 empresas na base. Mostrando 2."),
    ).toBeVisible();
    expect(pedidas[2].searchParams.get("apos")).toBe("a");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Bruma Exemplo" })).toHaveFocus();
  });

  it("um cursor que a base não reconhece recomeça da primeira página", async () => {
    const usuario = userEvent.setup();
    const pedidas = servir((_, vez) =>
      vez === 2
        ? recusa(422, "cursor_invalido", "O cursor não é desta base.")
        : json(primeira),
    );
    abrir();
    await tabela();
    await usuario.click(botao("Carregar mais"));
    await usuario.click(
      await screen.findByRole("button", { name: "Recomeçar a lista" }),
    );
    expect(await nomes()).toEqual(["Ábaco Sintético"]);
    expect(pedidas[2].searchParams.has("apos")).toBe(false);
  });

  it("avisa quando entrou empresa antes do que já foi carregado", async () => {
    const usuario = userEvent.setup();
    servir((_, vez) => {
      if (vez === 1)
        return json(pagina([B], { proximo: "b", total: 2, total_na_base: 2 }));
      if (vez === 2) return json(pagina([C], { total: 3, total_na_base: 3 }));
      return json(pagina([A, B, C]));
    });
    abrir();
    await tabela();
    await usuario.click(botao("Carregar mais"));
    expect(
      await screen.findByText("3 empresas na base. Mostrando 2."),
    ).toBeVisible();
    await usuario.click(botao("Recomeçar a lista"));
    expect(await screen.findByText("3 empresas na base.")).toBeVisible();
    expect(await nomes()).toHaveLength(3);
    expect(
      screen.queryByRole("button", { name: "Recomeçar a lista" }),
    ).not.toBeInTheDocument();
  });
});

describe("cada valor", () => {
  it("mostra a fonte e a data, e o nome com CPF chega e fica mascarado", async () => {
    const nome = "Fulana Exemplo ***.***.***-**";
    servir(() =>
      json(
        pagina([
          resumo("a", nome, {
            cnpj_raiz: presente("15740317", { fonte: null, lido_em: null }),
            uf: presente("SP"),
            municipio: presente("6001", { fonte: "osm" }),
            origens: ["migracao_beta", "rfb"],
            total_de_unidades: 2,
          }),
        ]),
      ),
    );
    abrir();
    const linha = within(await tabela()).getByRole("row", { name: /Fulana/ });
    expect(within(linha).getByRole("rowheader")).toHaveTextContent(
      `${nome}Receita Federal · lido em 18/12/20262 unidades · Origem: Migração do Beta, Receita Federal`,
    );
    expect(
      within(linha)
        .getAllByRole("cell")
        .map((c) => c.textContent),
    ).toEqual([
      "15.740.317Fonte não registrada · gravado em 19/12/2026",
      "Código 6001OpenStreetMap · lido em 18/12/2026",
      "SPReceita Federal · lido em 18/12/2026",
      "Não informado",
    ]);
  });

  it("ausente, restrito, conflitante e desatualizado têm textos distintos", async () => {
    servir(() =>
      json(
        pagina([
          resumo("a", "Exemplo", {
            cnpj_raiz: AUSENTE,
            uf: RESTRITO,
            municipio: conflito(["Campinas", "rfb"], ["Santos", "osm"]),
            situacao: DESATUALIZADO,
            origens: [],
          }),
        ]),
      ),
    );
    abrir();
    expect(await celula(/Exemplo/, 0)).toHaveTextContent(/^Não informado$/);
    expect(await celula(/Exemplo/, 2)).toHaveTextContent(
      "RestritoA fonte não permite mostrar o valor.OpenStreetMap · lido em 18/12/2026",
    );
    expect(await celula(/Exemplo/, 1)).toHaveTextContent(
      "ConflitanteCampinasReceita Federal · lido em 18/12/2026SantosOpenStreetMap · lido em 18/12/2026",
    );
    expect(await celula(/Exemplo/, 3)).toHaveTextContent(
      "AtivaDesatualizadoReceita Federal · lido em 01/10/2026",
    );
    expect(within(await tabela()).getByRole("rowheader")).toHaveTextContent(
      "0 unidades · Origem: não registrada",
    );
  });

  it("com muitos valores, a lista mostra três e diz quantos faltam", async () => {
    const uf = {
      estado: "presente" as const,
      leituras: ["SP", "RJ", "MG", "BA", "CE"].flatMap(
        (v) => presente(v).leituras,
      ),
    };
    servir(() => json(pagina([resumo("a", "Exemplo", { uf })])));
    abrir();
    const c = await celula(/Exemplo/, 2);
    expect(c).toHaveTextContent("e mais 2 na página da empresa");
    expect(c).not.toHaveTextContent("BA");
  });
});

it("em StrictMode a lista aparece uma vez", async () => {
  servir(() => json(pagina([A, B])));
  abrir("/empresas", true);
  expect(await nomes()).toEqual(["Ábaco Sintético", "Bruma Exemplo"]);
});
