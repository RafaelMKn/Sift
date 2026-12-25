// Enquanto as rotas da investigação não existem no servidor (issue 325), a tela não tem ponto de
// entrada: nenhum menu, link ou botão do app leva até ela (issue 357). Quem ligar a entrada troca
// este teste no mesmo PR.
import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render, waitFor } from "@testing-library/react";
import { StrictMode } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { ProspeccaoProvider } from "../prospeccao/contexto";
import { criarFonteDeFixtures } from "../prospeccao/fixtures";
import { revisar } from "../test/prospeccao";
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

const abrir = (rota: string) =>
  render(
    <ProspeccaoProvider fonte={criarFonteDeFixtures()}>
      <MemoryRouter initialEntries={[rota]}>
        <App />
      </MemoryRouter>
    </ProspeccaoProvider>,
  );

describe("sem ponto de entrada visível", () => {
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
    expect(acionaveis().filter((t) => /investiga/i.test(t))).toEqual([]);
  });

  it("a seleção feita em Prospectar também não leva à tela", async () => {
    abrir("/prospectar");
    const usuario = userEvent.setup();
    await revisar(usuario);
    await usuario.click(screen.getByRole("button", { name: /^Selecionar/ }));
    await screen.findByRole("heading", { name: "Seleção feita" });
    expect(acionaveis().filter((t) => /investiga/i.test(t))).toEqual([]);
  });

  it("no código, só a própria tela cita o endereço dela", () => {
    const lista = fontes();
    expect(lista).toEqual(expect.arrayContaining(DA_TELA));
    const citam = lista.filter((a) =>
      /\/prospectar\/[^"'`\s]*investigacao|rotaDaEmpresa/.test(
        readFileSync(resolve(raiz, a), "utf8"),
      ),
    );
    expect(citam.filter((a) => !daTela(a))).toEqual([]);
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
