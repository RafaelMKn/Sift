import { afterEach, describe, expect, it, vi } from "vitest";
import { MSG_FORMATO, MSG_SEM_REDE } from "../empresas/fonte";
import { renderComRota, screen, userEvent, within } from "../test/render";
import Estrategia from "./Estrategia";
import type { Estrategia as Dados } from "./fonte";

afterEach(() => vi.unstubAllGlobals());

const PESOS = {
  fit: 40,
  icp_opcional: 25,
  forca_da_oportunidade: 20,
  cobertura: 15,
};
const VAZIA: Dados = {
  politica: { ativa: null, rascunhos: [], ativacoes: [] },
  icp: { ativa: null, rascunhos: [], ativacoes: [] },
  limiares: [1, 3, 7, 10],
  pesos_iniciais: PESOS,
};
const COM_RASCUNHO: Dados = {
  ...VAZIA,
  politica: {
    ativa: { versao: 1, limiar_de_fit: 7 },
    rascunhos: [{ versao: 2, limiar_de_fit: 3 }],
    ativacoes: [
      {
        versao: 1,
        limiar_de_fit: 7,
        autor: "Pessoa Sintética",
        em: "2026-12-26T12:00:00Z",
      },
    ],
  },
  icp: {
    ativa: {
      versao: 1,
      obrigatorios: ["uf:um_de:RJ"],
      impeditivos: [],
      opcionais: [],
    },
    rascunhos: [],
    ativacoes: [{ versao: 1, autor: "sistema", em: "2026-12-26T12:00:00Z" }],
  },
};

const json = (corpo: unknown, status = 200) =>
  new Response(JSON.stringify(corpo), { status });
const recusa = (status: number, codigo: string, mensagem: string) =>
  json({ detail: { codigo, mensagem } }, status);

/** Responde a leitura com o estado atual e cada envio com o próximo da fila. */
function servir(estado: () => Dados, ...envios: Array<() => Response>) {
  const pedido = vi.fn(async (_url: string, init?: RequestInit) => {
    if (init?.method !== "POST") return json(estado());
    const proximo = envios.shift();
    if (!proximo) throw new Error("envio não esperado");
    return proximo();
  });
  vi.stubGlobal("fetch", pedido);
  return () =>
    pedido.mock.calls
      .filter(([, init]) => init?.method === "POST")
      .map(([url, init]) => [url, JSON.parse(String(init?.body))]);
}

const abrir = () => renderComRota(<Estrategia />);
const botao = (name: string) => screen.getByRole("button", { name });
const regiao = (name: string) => within(screen.getByRole("region", { name }));
const salvarLimiar = () =>
  regiao("Limiar de Fit").getByRole("button", { name: "Salvar rascunho" });
const peso = (name: string) => screen.getByRole("spinbutton", { name });

describe("limiar de Fit", () => {
  it("salva rascunho sem ativar nada", async () => {
    let atual = VAZIA;
    const envios = servir(
      () => atual,
      () => {
        atual = COM_RASCUNHO;
        return json({ versao: 2, limiar_de_fit: 3, criada: true });
      },
    );
    abrir();
    expect(
      await screen.findByText("Nenhum limiar ativado ainda."),
    ).toBeVisible();
    expect(salvarLimiar()).toBeDisabled();
    await userEvent.click(screen.getByRole("radio", { name: "3" }));
    await userEvent.click(salvarLimiar());
    expect(
      await screen.findByRole("button", {
        name: "Ativar a versão 2 do limiar",
      }),
    ).toBeVisible();
    expect(envios()).toEqual([
      ["/api/estrategia/politica/rascunho", { limiar_de_fit: 3 }],
    ]);
  });

  it("só ativa depois da confirmação com nome, uma vez", async () => {
    const envios = servir(
      () => COM_RASCUNHO,
      () => json(COM_RASCUNHO),
    );
    abrir();
    await userEvent.click(
      await screen.findByRole("button", {
        name: "Ativar a versão 2 do limiar",
      }),
    );
    expect(envios()).toEqual([]);
    const nome = screen.getByLabelText(/Seu nome/);
    expect(nome).toHaveFocus();
    expect(botao("Confirmar ativação")).toBeDisabled();
    await userEvent.type(nome, "  Pessoa Sintética ");
    await userEvent.dblClick(botao("Confirmar ativação"));
    expect(await screen.findByText("Limiar 3 ativado.")).toHaveFocus();
    expect(envios()).toEqual([
      [
        "/api/estrategia/politica/ativacao",
        { versao: 2, versao_ativa: 1, autor: "Pessoa Sintética" },
      ],
    ]);
  });

  it("cancelar não envia e devolve o foco", async () => {
    const envios = servir(() => COM_RASCUNHO);
    abrir();
    await userEvent.click(
      await screen.findByRole("button", {
        name: "Ativar a versão 2 do limiar",
      }),
    );
    await userEvent.click(botao("Cancelar"));
    expect(botao("Ativar a versão 2 do limiar")).toHaveFocus();
    expect(screen.queryByLabelText(/Seu nome/)).toBeNull();
    expect(envios()).toEqual([]);
  });

  it("fecha a confirmação quando outra versão entrou em uso", async () => {
    servir(
      () => COM_RASCUNHO,
      () => recusa(409, "estrategia_mudou", "Outra versão entrou em uso."),
    );
    abrir();
    await userEvent.click(
      await screen.findByRole("button", {
        name: "Ativar a versão 2 do limiar",
      }),
    );
    await userEvent.type(screen.getByLabelText(/Seu nome/), "Pessoa");
    await userEvent.click(botao("Confirmar ativação"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Outra versão entrou em uso.",
    );
    expect(screen.queryByLabelText(/Seu nome/)).toBeNull();
  });

  it("mantém a confirmação quando a gravação falha", async () => {
    servir(
      () => COM_RASCUNHO,
      () => recusa(503, "banco_ocupado", "O banco está ocupado."),
    );
    abrir();
    await userEvent.click(
      await screen.findByRole("button", {
        name: "Ativar a versão 2 do limiar",
      }),
    );
    await userEvent.type(screen.getByLabelText(/Seu nome/), "Pessoa");
    await userEvent.click(botao("Confirmar ativação"));
    expect(await screen.findByRole("alert")).toHaveTextContent("ocupado");
    expect(screen.getByLabelText(/Seu nome/)).toHaveValue("Pessoa");
  });
});

describe("pesos", () => {
  it("recusa na tela o que não soma 100, sem enviar", async () => {
    const envios = servir(() => VAZIA);
    abrir();
    await userEvent.clear(
      await screen.findByRole("spinbutton", { name: "Fit" }),
    );
    await userEvent.click(botao("Conferir pesos"));
    expect(screen.getByRole("alert")).toHaveTextContent("somar 100");
    await userEvent.type(peso("Fit"), "39");
    expect(screen.getByText("Soma: 99 de 100")).toBeVisible();
    await userEvent.click(botao("Conferir pesos"));
    expect(screen.getByRole("alert")).toHaveTextContent("somar 100");
    expect(envios()).toEqual([]);
  });

  it("confere no servidor e avisa que ainda não salva", async () => {
    const envios = servir(
      () => VAZIA,
      () => json(PESOS),
    );
    abrir();
    await userEvent.click(
      await screen.findByRole("button", { name: "Conferir pesos" }),
    );
    expect(
      await screen.findByText(/Ainda não é possível salvar/),
    ).toBeVisible();
    expect(envios()).toEqual([["/api/estrategia/pesos/conferencia", PESOS]]);
    expect(screen.getByText(/não é\s+chance de compra/)).toBeVisible();
  });
});

describe("cliente ideal e falhas de leitura", () => {
  it("mostra os critérios em uso", async () => {
    servir(() => COM_RASCUNHO);
    abrir();
    const bloco = await screen.findByRole("region", { name: "Cliente ideal" });
    expect(
      within(bloco).getByText("uf:um_de:RJ", { selector: "code" }),
    ).toBeVisible();
    expect(within(bloco).getAllByText("Nenhum.")).toHaveLength(2);
    expect(within(bloco).getByLabelText(/^Obrigatórios/)).toHaveValue(
      "uf:um_de:RJ",
    );
  });

  it("salva o rascunho do cliente ideal, ativa e mostra o aviso", async () => {
    let atual = VAZIA;
    const nova = {
      versao: 1,
      obrigatorios: ["uf:um_de:SP"],
      impeditivos: [],
      opcionais: ["email:presente"],
    };
    const envios = servir(
      () => atual,
      () => {
        atual = {
          ...VAZIA,
          icp: { ativa: null, rascunhos: [nova], ativacoes: [] },
        };
        return json({ ...nova, criada: true });
      },
      () => json(atual),
    );
    abrir();
    const bloco = await screen.findByRole("region", { name: "Cliente ideal" });
    const salvar = within(bloco).getByRole("button", {
      name: "Salvar rascunho",
    });
    expect(salvar).toBeDisabled();
    await userEvent.type(
      within(bloco).getByLabelText(/^Obrigatórios/),
      "  uf:um_de:SP {Enter}{Enter}",
    );
    await userEvent.type(
      within(bloco).getByLabelText(/^Opcionais/),
      "email:presente",
    );
    await userEvent.click(salvar);
    await userEvent.click(
      await within(bloco).findByRole("button", {
        name: "Ativar a versão 1 do cliente ideal",
      }),
    );
    await userEvent.type(screen.getByLabelText(/Seu nome/), "Pessoa");
    await userEvent.click(botao("Confirmar ativação"));
    expect(
      await screen.findByText("Cliente ideal na versão 1 ativado."),
    ).toHaveFocus();
    expect(envios()).toEqual([
      [
        "/api/estrategia/icp/rascunho",
        {
          obrigatorios: ["uf:um_de:SP"],
          impeditivos: [],
          opcionais: ["email:presente"],
        },
      ],
      [
        "/api/estrategia/icp/ativacao",
        { versao: 1, versao_ativa: null, autor: "Pessoa" },
      ],
    ]);
  });

  it("mostra a recusa de tipo_negocio obrigatório e mantém o texto", async () => {
    servir(
      () => VAZIA,
      () => recusa(422, "tipo_negocio_obrigatorio", "Use cnae_principal."),
    );
    abrir();
    const bloco = await screen.findByRole("region", { name: "Cliente ideal" });
    const campo = within(bloco).getByLabelText(/^Obrigatórios/);
    await userEvent.type(campo, "tipo_negocio:presente");
    await userEvent.click(
      within(bloco).getByRole("button", { name: "Salvar rascunho" }),
    );
    expect(await within(bloco).findByRole("alert")).toHaveTextContent(
      "Use cnae_principal.",
    );
    expect(campo).toHaveValue("tipo_negocio:presente");
  });

  it("mostra a recusa de formato junto do campo e some ao editar", async () => {
    const mensagem =
      "O critério 1 dos impeditivos tem um valor fora do formato.";
    servir(
      () => VAZIA,
      () =>
        json(
          {
            detail: {
              codigo: "criterio_invalido",
              mensagem,
              campo: "impeditivos",
            },
          },
          422,
        ),
    );
    abrir();
    const bloco = await screen.findByRole("region", { name: "Cliente ideal" });
    await userEvent.type(
      within(bloco).getByLabelText(/^Obrigatórios/),
      "email:presente",
    );
    const campo = within(bloco).getByLabelText(/^Impeditivos/);
    await userEvent.type(campo, "uf:um_de:sp");
    await userEvent.click(
      within(bloco).getByRole("button", { name: "Salvar rascunho" }),
    );
    const alerta = await within(bloco).findByRole("alert");
    expect(alerta).toHaveTextContent(mensagem);
    expect(within(bloco).getAllByRole("alert")).toHaveLength(1);
    expect(campo).toHaveAttribute("aria-invalid", "true");
    expect(campo).toHaveAccessibleDescription(new RegExp(mensagem));
    expect(campo.closest(".est-grupo")).toContainElement(alerta);
    expect(campo).toHaveFocus();
    expect(campo).toHaveValue("uf:um_de:sp");
    await userEvent.type(campo, "x");
    expect(within(bloco).queryByRole("alert")).toBeNull();
    expect(campo).not.toHaveAttribute("aria-invalid");
  });

  it.each([
    ["sem rede", () => Promise.reject(new TypeError()), MSG_SEM_REDE],
    ["corpo estranho", async () => new Response("x"), MSG_FORMATO],
    [
      "erro sem mensagem",
      async () => new Response("", { status: 502 }),
      "O servidor respondeu com erro (502).",
    ],
  ])("%s: mostra o erro e deixa tentar de novo", async (_n, falha, texto) => {
    vi.stubGlobal("fetch", vi.fn(falha));
    abrir();
    expect(await screen.findByRole("alert")).toHaveTextContent(texto);
    servir(() => VAZIA);
    await userEvent.click(botao("Tentar de novo"));
    expect(
      await screen.findByRole("heading", { name: "Limiar de Fit" }),
    ).toBeVisible();
  });
});
