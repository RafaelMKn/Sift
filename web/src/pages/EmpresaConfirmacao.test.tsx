// A confirmação do site na página da empresa (issue 373). Dados sintéticos.
import { act, fireEvent, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Dossie, Gate, GatesDaOferta } from "../empresas/dossie";
import type { Unidade } from "../empresas/tipos";
import {
  DOSSIE_VAZIO,
  detalhe,
  json,
  presente,
  recusa,
  unidade,
} from "../test/empresas";
import { adiavel } from "../test/execucoes";
import { renderComRota, screen, userEvent, within } from "../test/render";
import Empresa from "./Empresa";

afterEach(() => vi.unstubAllGlobals());

const QUANDO = "2026-12-20T10:00:00+00:00";
const ROTA = "/api/confirmacoes-de-site";
const PERGUNTA = "O site não mostra o CNPJ. Este site é desta empresa?";
const DEFASADOS = /gates acima ainda não refletem/;

const UNIDADE_A = unidade("unidade-a", {
  municipio: presente("Vila Teste"),
  uf: presente("SP"),
});
const UNIDADE_B = unidade("unidade-b", {
  municipio: presente("Outra Vila"),
  uf: presente("RJ"),
});

const TRECHO = {
  evidence_id: "ev-a",
  trecho: "Oficina Exemplo em Vila Teste",
  url: "https://oficina.example/sobre",
  lido_em: QUANDO,
};

const pode = (alvo: string) => ({
  alvo_id: alvo,
  dominio: "oficina.example",
  pode_confirmar: true,
  impedimento: null,
  confirmacao: null,
  trechos: [TRECHO],
  trechos_total: 1,
});

const semLeitura = (alvo: string) => ({
  ...pode(alvo),
  dominio: null,
  pode_confirmar: false,
  impedimento: "site_nao_lido",
  trechos: [],
  trechos_total: 0,
});

const GRAVADA = {
  id: "conf-a",
  alvo_id: "unidade-a",
  dominio: "oficina.example",
  evidence_id: "ev-a",
  confirmado_por: "Operação A",
  motivo: "Nome e cidade coincidem",
  em: "2026-12-24T12:00:00+00:00",
  desfeita_em: null,
  desfeita_por: null,
};

const confirmada = (alvo: string) => ({
  ...pode(alvo),
  pode_confirmar: false,
  impedimento: "confirmacao_ja_existe",
  confirmacao: { ...GRAVADA, trecho: TRECHO.trecho, vence_em: null },
});

const gate = (nome: string, resultado: string): Gate => ({
  gate: nome,
  resultado,
  codigo: resultado === "passou" ? "atendido" : "sem_dado",
  acao: null,
});

const daOferta = (
  alvo: string,
  gates: Gate[],
  nome = "Oferta A",
  estado = "pending",
): GatesDaOferta => ({
  oferta_id: nome,
  nome,
  establishment_id: alvo,
  estado,
  motivos_de_stale: [],
  gates,
  bloqueio_ativo: false,
});

const comGates = (...gates: GatesDaOferta[]): Dossie => ({
  ...DOSSIE_VAZIO,
  gates,
});

/** Servidor falso: cada leitura sai do estado, e a escrita o muda. */
function servidor({
  nome = "Oficina Exemplo",
  unidades = [UNIDADE_A, UNIDADE_B],
  empresa = {},
}: {
  nome?: string;
  unidades?: Unidade[];
  empresa?: Parameters<typeof detalhe>[2];
} = {}) {
  const situacoes: Record<string, unknown> = {
    "unidade-a": pode("unidade-a"),
    "unidade-b": semLeitura("unidade-b"),
  };
  const estado = {
    situacoes,
    ler: (alvo: string): Response => json(situacoes[alvo]),
    dossie: (): Response | Promise<Response> => json(DOSSIE_VAZIO),
    briefing: (): Response => json(DOSSIE_VAZIO),
    /** O limite da prospecção, de onde a tela sabe se a leitura está ligada. */
    orcamento: (): Response => json({ leitura_ativa: true }),
  };
  const escritas: [string, unknown][] = [];
  const lidas: string[] = [];
  let dossies = 0;

  function escrever(caminho: string, corpo: unknown) {
    escritas.push([caminho, corpo]);
    const desfaz = caminho.endsWith("/desfazer");
    situacoes["unidade-a"] = desfaz
      ? pode("unidade-a")
      : confirmada("unidade-a");
    return json(GRAVADA);
  }

  vi.stubGlobal("fetch", async (caminho: string, opcoes?: RequestInit) => {
    const url = new URL(caminho, "http://sift.example");
    if (url.pathname === "/api/empresas/a")
      return json(detalhe("a", nome, { unidades, ...empresa }));
    if (url.pathname === "/api/empresas/a/dossie") {
      dossies += 1;
      return estado.dossie();
    }
    if (url.pathname.endsWith("/briefing")) return estado.briefing();
    if (url.pathname === "/api/prospeccoes/prosp-a/investigacao")
      return estado.orcamento();
    if (!url.pathname.startsWith(ROTA))
      throw new Error(`Rota não prevista: ${url.pathname}`);
    if (opcoes?.method === "POST")
      return escrever(url.pathname, JSON.parse(String(opcoes.body)));
    const alvo = url.searchParams.get("alvo_id") ?? "";
    lidas.push(alvo);
    return estado.ler(alvo);
  });
  return { estado, escritas, lidas, dossies: () => dossies };
}

async function abrir() {
  renderComRota(<Empresa />, {
    rota: "/empresas/a",
    caminho: "/empresas/:id",
  });
  // O bloco "Gates" é o que mais demora para aparecer numa máquina carregada.
  return within(
    await screen.findByRole("region", { name: "Gates" }, { timeout: 5000 }),
  );
}

async function bloco(nome: string) {
  return within(await screen.findByRole("region", { name: nome }));
}

type Bloco = Awaited<ReturnType<typeof bloco>>;

function preencher(area: Bloco) {
  const opcao = area.queryByRole("radio");
  if (opcao) fireEvent.click(opcao);
  for (const [rotulo, valor] of [
    ["Seu nome", "Operação A"],
    ["Motivo", "Nome e cidade coincidem"],
  ])
    fireEvent.change(area.getByRole("textbox", { name: rotulo }), {
      target: { value: valor },
    });
}

const faltando = (area: Bloco) => {
  const titulo = area.getByRole("heading", { name: "O que ainda falta" });
  return within(titulo.parentElement as HTMLElement)
    .getAllByRole("listitem")
    .map((item) => item.textContent);
};

it("cada unidade tem o seu bloco nos gates, com o cadastro dela", async () => {
  const falso = servidor();
  const gates = await abrir();
  const a = await bloco("Identidade do site · Unidade 1");
  expect(await a.findByText(PERGUNTA)).toBeVisible();
  for (const texto of ["Oficina Exemplo", "Vila Teste", "SP"])
    expect(a.getByText(texto)).toBeVisible();
  expect(a.queryByText(/residencial/)).toBeNull();
  const b = await bloco("Identidade do site · Unidade 2");
  expect(await b.findByRole("status")).toHaveTextContent(
    "O site ainda não foi lido.",
  );
  expect(b.queryByRole("textbox")).toBeNull();
  expect(
    gates.getAllByRole("region", { name: /Identidade do site/ }),
  ).toHaveLength(2);
  expect(falso.lidas).toEqual(["unidade-a", "unidade-b"]);
});

it("empresário individual: cadastro sem o endereço, com o aviso", async () => {
  servidor({
    nome: "Pessoa Exemplo ***.***.***-**",
    unidades: [unidade("unidade-a")],
    empresa: { uf: presente("SP") },
  });
  await abrir();
  const a = await bloco("Identidade do site");
  expect(
    await a.findByText("Não mostramos o endereço porque pode ser residencial."),
  ).toBeVisible();
  // Com uma unidade só, o que a unidade não tem vem da empresa.
  expect(a.getByText("SP")).toBeVisible();
  expect(a.getByText("Município não informado")).toBeVisible();
});

it("com várias unidades, uma não herda o cadastro das outras", async () => {
  servidor({
    unidades: [unidade("unidade-a"), UNIDADE_B],
    empresa: { uf: presente("RJ"), municipio: presente("Outra Vila") },
  });
  await abrir();
  const a = await bloco("Identidade do site · Unidade 1");
  expect(await a.findByText("Município não informado")).toBeVisible();
  expect(a.getByText("UF não informada")).toBeVisible();
});

it("confirmar relê o dossiê e diz o que falta nesta unidade", async () => {
  const falso = servidor();
  falso.estado.dossie = () =>
    json(
      comGates(
        daOferta("unidade-a", [
          gate("identidade", "desconhecido"),
          gate("contato", "falhou"),
          gate("fit", "passou"),
        ]),
        daOferta("unidade-b", [gate("icp", "falhou")]),
      ),
    );
  await abrir();
  const a = await bloco("Identidade do site · Unidade 1");
  await a.findByText(PERGUNTA);
  expect(a.queryByText("O que ainda falta")).toBeNull();
  expect(a.queryByText(DEFASADOS)).toBeNull();
  preencher(a);
  fireEvent.click(a.getByRole("button", { name: "Confirmar site" }));
  const recado = await a.findByText("Confirmação registrada.");
  await waitFor(() => expect(recado).toHaveFocus());
  expect(
    a.getByRole("heading", { name: /Site confirmado por Operação A em/ }),
  ).toBeVisible();
  expect(faltando(a)).toEqual(["Contato"]);
  expect(a.getByText(DEFASADOS)).toBeVisible();
  expect(falso.escritas).toEqual([
    [
      ROTA,
      {
        alvo_id: "unidade-a",
        evidence_id: "ev-a",
        nome: "Operação A",
        motivo: "Nome e cidade coincidem",
      },
    ],
  ]);
  expect(falso.dossies()).toBe(2);
  expect(screen.queryByText(/CNPJ (foi )?encontrado/i)).toBeNull();
});

it("com a leitura de sites desligada, o aviso de atraso não manda recarregar", async () => {
  const falso = servidor();
  falso.estado.situacoes["unidade-a"] = confirmada("unidade-a");
  falso.estado.orcamento = () => json({ leitura_ativa: false });
  falso.estado.dossie = () =>
    json({
      ...comGates(daOferta("unidade-a", [gate("identidade", "falhou")])),
      investigacoes: [
        {
          numero: 1,
          investigation_run_id: "inv-1",
          original_id: "inv-1",
          prospecting_run_id: "prosp-a",
          tipo: "prospeccao",
          estado: "concluida",
          data: QUANDO,
          descartes: [],
        },
      ],
      investigacoes_total: 1,
    });
  await abrir();
  const a = await bloco("Identidade do site · Unidade 1");
  const aviso = await a.findByText(DEFASADOS);
  await waitFor(() =>
    expect(aviso).toHaveTextContent(/depois que a leitura de sites for ligada/),
  );
  expect(aviso).not.toHaveTextContent(/ecarregue/);
});

it("duas ofertas e bloqueio novo aparecem no que falta; desfazer relê", async () => {
  const falso = servidor();
  falso.estado.situacoes["unidade-a"] = confirmada("unidade-a");
  falso.estado.dossie = () =>
    json(
      comGates(
        daOferta("unidade-a", [
          gate("identidade", "passou"),
          gate("contato", "falhou"),
        ]),
        daOferta(
          "unidade-a",
          [gate("identidade", "passou"), gate("bloqueios", "passou")],
          "Oferta B",
          "blocked",
        ),
      ),
    );
  await abrir();
  const a = await bloco("Identidade do site · Unidade 1");
  await a.findByRole("button", { name: "Desfazer confirmação" });
  expect(faltando(a)).toEqual(["Contato (Oferta A)", "Bloqueios (Oferta B)"]);
  expect(a.queryByText(DEFASADOS)).toBeNull();
  preencher(a);
  fireEvent.click(a.getByRole("button", { name: "Desfazer confirmação" }));
  const recado = await a.findByText("Confirmação desfeita.");
  await waitFor(() => expect(recado).toHaveFocus());
  expect(falso.escritas[0][0]).toBe(`${ROTA}/conf-a/desfazer`);
  expect(falso.dossies()).toBe(2);
  expect(a.queryByText("O que ainda falta")).toBeNull();
  // Os gates gravados ainda dizem que a identidade passou.
  expect(a.getByText(DEFASADOS)).toBeVisible();
});

it("bloqueio ativo num Lead pendente aparece no que ainda falta", async () => {
  const falso = servidor();
  falso.estado.situacoes["unidade-a"] = confirmada("unidade-a");
  const oferta = daOferta("unidade-a", [
    gate("identidade", "passou"),
    gate("bloqueios", "passou"),
  ]);
  falso.estado.dossie = () =>
    json(comGates({ ...oferta, bloqueio_ativo: true }));
  await abrir();
  const a = await bloco("Identidade do site · Unidade 1");
  await a.findByRole("button", { name: "Desfazer confirmação" });
  expect(faltando(a)).toEqual(["Bloqueios"]);
});

it("releitura do dossiê que falha avisa nos gates e não apaga a tela", async () => {
  const falso = servidor();
  falso.estado.dossie = () =>
    falso.dossies() === 2
      ? recusa(503, "banco_ocupado", "O banco está ocupado.")
      : json(DOSSIE_VAZIO);
  const gates = await abrir();
  const a = await bloco("Identidade do site · Unidade 1");
  await a.findByText(PERGUNTA);
  preencher(a);
  fireEvent.click(a.getByRole("button", { name: "Confirmar site" }));
  expect(await gates.findByRole("alert")).toHaveTextContent(
    "O dossiê não foi atualizado. O banco está ocupado.",
  );
  expect(await a.findByText("Confirmação registrada.")).toBeVisible();
  await userEvent
    .setup()
    .click(gates.getByRole("button", { name: "Carregar o dossiê de novo" }));
  expect(screen.getByRole("heading", { name: "Gates" })).toHaveFocus();
  await waitFor(() => expect(gates.queryByRole("alert")).toBeNull());
  expect(falso.dossies()).toBe(3);
  expect(falso.escritas).toHaveLength(1);
});

const comBriefing = (versao: number): Dossie => ({
  ...DOSSIE_VAZIO,
  edicao_habilitada: true,
  ofertas: [
    {
      oferta_id: "oferta-a",
      nome: "Oferta A",
      establishment_id: "unidade-a",
      analises: [
        {
          oportunidade_id: "op-a",
          criada_em: QUANDO,
          estado: "pendente",
          motivos: [],
          fit_estado: "sem_dados",
          fit_nota: null,
          fit_evidencias: [],
          fit_criterios: [],
          condicoes: [],
          contraindicacoes: [],
          briefing: {
            versao,
            criado_em: QUANDO,
            fatos: [],
            hipoteses: [],
            perguntas: [],
            edicoes: [],
          },
        },
      ],
    },
  ],
});

/** Preenche e envia uma nova versão do briefing. */
function gravarBriefing(area: Bloco) {
  for (const [rotulo, valor] of [
    ["Autor", "Operação A"],
    ["Motivo", "Ajuste"],
    ["Texto", "Novo texto"],
  ])
    fireEvent.change(area.getByRole("textbox", { name: rotulo }), {
      target: { value: valor },
    });
  fireEvent.click(area.getByRole("button", { name: "Gravar nova versão" }));
}

it("edição gravada durante a releitura do dossiê não some da tela", async () => {
  const falso = servidor();
  const atrasada = adiavel<Response>();
  falso.estado.dossie = () => {
    if (falso.dossies() === 1) return json(comBriefing(1));
    if (falso.dossies() === 2) return atrasada.promessa;
    return json(comBriefing(2));
  };
  falso.estado.briefing = () => json(comBriefing(2));
  await abrir();
  const a = await bloco("Identidade do site · Unidade 1");
  await a.findByText(PERGUNTA);
  preencher(a);
  fireEvent.click(a.getByRole("button", { name: "Confirmar site" }));
  await waitFor(() => expect(falso.dossies()).toBe(2));
  const briefing = await bloco("Oportunidades e briefing");
  gravarBriefing(briefing);
  expect(
    await briefing.findByRole("heading", { name: "Briefing · versão 2" }),
  ).toBeVisible();
  // A resposta velha chega depois e não vale mais.
  await act(async () => atrasada.resolver(json(comBriefing(1))));
  expect(
    briefing.getByRole("heading", { name: "Briefing · versão 2" }),
  ).toBeVisible();
  expect(falso.dossies()).toBe(3);
});

it("a releitura depois de uma edição volta a valer", async () => {
  const falso = servidor();
  falso.estado.dossie = () => json(comBriefing(falso.dossies() === 1 ? 1 : 3));
  falso.estado.briefing = () => json(comBriefing(2));
  await abrir();
  const a = await bloco("Identidade do site · Unidade 1");
  await a.findByText(PERGUNTA);
  const briefing = await bloco("Oportunidades e briefing");
  gravarBriefing(briefing);
  expect(
    await briefing.findByRole("heading", { name: "Briefing · versão 2" }),
  ).toBeVisible();
  preencher(a);
  fireEvent.click(a.getByRole("button", { name: "Confirmar site" }));
  expect(
    await briefing.findByRole("heading", { name: "Briefing · versão 3" }),
  ).toBeVisible();
});

it("falha na leitura de uma unidade fica no bloco dela", async () => {
  const falso = servidor();
  falso.estado.ler = (alvo) =>
    alvo === "unidade-a"
      ? recusa(503, "banco_ocupado", "O banco está ocupado.")
      : json(semLeitura(alvo));
  const gates = await abrir();
  const a = await bloco("Identidade do site · Unidade 1");
  expect(await a.findByRole("alert")).toHaveTextContent(
    "O banco está ocupado.",
  );
  const b = await bloco("Identidade do site · Unidade 2");
  expect(await b.findByRole("status")).toHaveTextContent(/não foi lido/);
  expect(gates.getAllByRole("alert")).toHaveLength(1);
});

it("empresa sem unidade não tem bloco nem pede confirmação", async () => {
  const falso = servidor({ unidades: [] });
  const gates = await abrir();
  expect(
    gates.getByText("Nenhuma qualificação gravada para esta empresa."),
  ).toBeVisible();
  expect(
    screen.queryByRole("region", { name: /Identidade do site/ }),
  ).toBeNull();
  expect(falso.lidas).toEqual([]);
});
