import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render, waitFor } from "@testing-library/react";
import { StrictMode } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { ProspeccaoProvider } from "../prospeccao/contexto";
import { fonteEspionada, revisar } from "../test/prospeccao";
import { screen, userEvent } from "../test/render";
import {
  criarServidorDaInvestigacao,
  LIMITES_DE_3,
  ROTA_DA_LISTA,
} from "../test/servidorDaInvestigacao";
import { resposta } from "../test/servidorDeTarefas";

const raiz = resolve("src");
/** Os arquivos da própria tela, que ligam uma página dela à outra. */
const DA_TELA = [
  "App.tsx",
  "execucoes/investigacao.ts",
  "pages/ExecucoesDetalhe.tsx",
  "pages/Investigacao.tsx",
  "pages/InvestigacaoDaEmpresa.tsx",
];
const daTela = (arquivo: string) =>
  DA_TELA.includes(arquivo) || arquivo.startsWith("prospeccao/investigacao/");

const fontes = () =>
  readdirSync(raiz, { recursive: true, encoding: "utf8" })
    .map((a) => a.replaceAll("\\", "/"))
    .filter(
      (a) => /\.tsx?$/.test(a) && !/\.test\./.test(a) && !a.startsWith("test/"),
    );

/** O texto e o destino de tudo o que a pessoa pode acionar. */
const acionaveis = () =>
  [...document.querySelectorAll("a, button, [role=link], [role=button]")].map(
    (e) =>
      `${e.textContent} ${e.getAttribute("aria-label")} ${e.getAttribute("href")}`,
  );

let servidor: ReturnType<typeof criarServidorDaInvestigacao>;
beforeEach(() => {
  servidor = criarServidorDaInvestigacao(undefined, { limites: LIMITES_DE_3 });
  vi.stubGlobal("fetch", (entrada: string, init?: RequestInit) =>
    /^\/api\/(prospeccoes|tarefas\/)/.test(entrada)
      ? servidor.fetch(entrada, init)
      : Promise.resolve(resposta(503, { detail: "fora deste teste" })),
  );
});
afterEach(() => vi.unstubAllGlobals());

const abrir = (rota: string, fonte = fonteEspionada()) =>
  render(
    <ProspeccaoProvider fonte={fonte}>
      <MemoryRouter initialEntries={[rota]}>
        <App />
      </MemoryRouter>
    </ProspeccaoProvider>,
  );

const entradas = () =>
  acionaveis().filter((t) => /investiga|Revisar sites e orçamento/i.test(t));

describe("entrada só pela seleção com execuções", () => {
  it.each([
    "/",
    "/consulta",
    "/prospectar",
    "/empresas",
    "/empresas/1",
    "/fit",
    "/config",
    "/execucoes",
    "/execucoes/nenhuma",
    "/lojas/1",
    "/nao-existe",
  ])("%s não tem link nem botão para a investigação", async (rota) => {
    abrir(rota);
    await waitFor(() => expect(acionaveis().length).toBeGreaterThan(5));
    await screen.findAllByRole("heading");
    expect(entradas()).toEqual([]);
  });

  it("da prévia sem acesso à seleção com um único link da própria prospecção", async () => {
    const fonte = fonteEspionada();
    abrir("/prospectar", fonte);
    const usuario = userEvent.setup();
    await revisar(usuario);
    expect(entradas()).toEqual([]);
    await usuario.click(screen.getByRole("button", { name: /^Selecionar/ }));
    await screen.findByRole("heading", { name: "Seleção feita" });
    const [id] = fonte.selecionar.mock.calls[0];
    expect(entradas()).toHaveLength(1);
    const link = screen.getByRole("link", {
      name: "Revisar sites e orçamento",
    });
    expect(link).toHaveAttribute("href", `/prospectar/${id}/investigacao`);
    await usuario.tab();
    expect(link).toHaveFocus();
    // A tela só lê se a leitura de sites está ligada; nada é enviado.
    expect(servidor.chamadas.map((c) => c.metodo)).toEqual(["GET"]);
  });

  it("resultado sem execuções mantém só as ações de prospecção", async () => {
    const fonte = fonteEspionada();
    fonte.selecionar.mockImplementationOnce(async (id, pedido) => ({
      ...(await fonte.base.selecionar(id, pedido)),
      execucoes: [],
    }));
    abrir("/prospectar", fonte);
    const usuario = userEvent.setup();
    await revisar(usuario);
    await usuario.click(screen.getByRole("button", { name: /^Selecionar/ }));
    await screen.findByRole("heading", { name: "Seleção feita" });
    expect(entradas()).toEqual([]);
    expect(
      screen.getByRole("button", { name: "Duplicar prospecção" }),
    ).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Nova prospecção" }),
    ).toBeVisible();
  });

  it("fora da própria tela, só a seleção e a atualização pedida no dossiê apontam para a investigação", () => {
    const lista = fontes();
    expect(lista).toEqual(expect.arrayContaining(DA_TELA));
    const citam = lista.filter((a) =>
      /\/prospectar\/[^"'`\s]*investigacao|rotaDaEmpresa/.test(
        readFileSync(resolve(raiz, a), "utf8"),
      ),
    );
    // O dossiê só mostra o link depois que a pessoa pede a atualização (issue 492).
    expect(citam.filter((a) => !daTela(a)).sort()).toEqual([
      "empresas/acoes/fonte.ts",
      "pages/ProspectarSelecionada.tsx",
    ]);
    expect(citam).toContain("App.tsx");
  });
});

describe("o endereço existe", () => {
  it.each([
    ["a lista", ROTA_DA_LISTA, "Limite e gasto"],
    ["a empresa", `${ROTA_DA_LISTA}/inv-01`, "Empresa Exemplo 01"],
  ])("quem o digita abre %s", async (_, rota, titulo) => {
    render(
      <StrictMode>
        <MemoryRouter initialEntries={[rota]}>
          <App />
        </MemoryRouter>
      </StrictMode>,
    );
    await screen.findByRole("heading", { name: titulo });
  });
});
