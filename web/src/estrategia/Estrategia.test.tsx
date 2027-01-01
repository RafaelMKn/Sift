import { act, fireEvent } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MSG_FORMATO, MSG_SEM_REDE } from "../empresas/fonte";
import { renderComRota, screen, userEvent, within } from "../test/render";
import Estrategia from "./Estrategia";
import type { Estrategia as Dados, Previa } from "./fonte";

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
  pesos: { ativa: null, rascunhos: [], ativacoes: [] },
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

/** Uma versão em uso e um rascunho de cada tipo. */
const TODAS = { icp: 1, politica: 1, pesos: 1 };
const TRES: Dados = {
  ...COM_RASCUNHO,
  icp: {
    ...COM_RASCUNHO.icp,
    rascunhos: [
      {
        versao: 2,
        obrigatorios: ["uf:um_de:SP"],
        impeditivos: [],
        opcionais: [],
      },
    ],
  },
  pesos: {
    ativa: { versao: 1, ...PESOS },
    rascunhos: [{ versao: 2, ...PESOS, fit: 35, cobertura: 20 }],
    ativacoes: [],
  },
};

const json = (corpo: unknown, status = 200) =>
  new Response(JSON.stringify(corpo), { status });
const recusa = (status: number, codigo: string, mensagem: string) =>
  json({ detail: { codigo, mensagem } }, status);

const SEM_PREVIA: Previa = {
  versao: 2,
  versoes: { icp: 1, politica: 1, pesos: null },
  total_de_pares: 0,
  estados: [],
  posicoes: [],
  rankings: [],
};
/** As versões em uso, como o servidor as manda junto da prévia. */
const versoesDe = (estado: Dados) => ({
  icp: estado.icp.ativa?.versao ?? null,
  politica: estado.politica.ativa?.versao ?? null,
  pesos: estado.pesos.ativa?.versao ?? null,
});
/** Só quando o teste precisa de uma prévia diferente da vazia e atual. */
let previa: (() => Response) | null = null;
afterEach(() => {
  previa = null;
});

/** Sem histórico de vendas: a página pede, e estes testes não são sobre ele. */
const SEM_HISTORICO = {
  historico: null,
  parametros: {
    versao: "h1",
    hipotese: true,
    minimo_amostra: 10,
    topo: 20,
    maximo_de_linhas: 2000,
    limite_de_tokens: 75000,
  },
  catalogo_ligado: true,
  ia_configurada: false,
};

/** Responde a leitura com o estado atual e cada envio com o próximo da fila. */
function servir(estado: () => Dados, ...envios: Array<() => Response>) {
  const pedido = vi.fn(async (_url: string, init?: RequestInit) => {
    if (_url === "/api/icp/historico") return json(SEM_HISTORICO);
    if (init?.method !== "POST")
      return _url.includes("/previa")
        ? (previa?.() ??
            json({
              ...SEM_PREVIA,
              versao: Number(_url.split("versao=")[1]),
              versoes: versoesDe(estado()),
            }))
        : json(estado());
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
        {
          versao: 2,
          versao_ativa: 1,
          autor: "Pessoa Sintética",
          versoes_da_previa: { icp: 1, politica: 1, pesos: null },
        },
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

  it("recusada pelo servidor, pede outra prévia sem fechar a confirmação", async () => {
    const envios = servir(
      () => COM_RASCUNHO,
      () => recusa(409, "estrategia_mudou", "Outra versão entrou em uso."),
    );
    abrir();
    await userEvent.click(
      await screen.findByRole("button", {
        name: "Ativar a versão 2 do limiar",
      }),
    );
    expect(await screen.findByText(/Não há o que comparar/)).toBeVisible();
    await userEvent.type(screen.getByLabelText(/Seu nome/), "Pessoa");
    await userEvent.click(botao("Confirmar ativação"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Outra versão entrou em uso.",
    );
    expect(botao("Gerar a prévia de novo")).toHaveFocus();
    expect(botao("Confirmar ativação")).toHaveAttribute(
      "aria-disabled",
      "true",
    );
    await userEvent.click(botao("Confirmar ativação"));
    expect(envios()).toHaveLength(1);
    await userEvent.click(botao("Gerar a prévia de novo"));
    expect(await screen.findByText(/Não há o que comparar/)).toBeVisible();
    expect(screen.getByLabelText(/Seu nome/)).toHaveValue("Pessoa");
  });

  it("sem prévia, fecha a confirmação quando outra versão entrou em uso", async () => {
    previa = () => recusa(500, "estrategia_falhou", "Falhou.");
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
    // A confirmação saiu da tela: o foco vai para o aviso, e o Tab segue dali (L-127).
    expect(screen.getByRole("alert")).toHaveFocus();
    await userEvent.tab();
    expect(botao("Ativar a versão 2 do limiar")).toHaveFocus();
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

  const DE_1_A_10 = Array.from({ length: 10 }, (_, i) => i + 1);

  it.each([1, 3, 7, 10])(
    "a política com limiar %i abre com ele marcado",
    async (limiar) => {
      servir(() => ({
        ...VAZIA,
        limiares: DE_1_A_10,
        politica: {
          ativa: { versao: 1, limiar_de_fit: limiar },
          rascunhos: [],
          ativacoes: [],
        },
      }));
      abrir();
      expect(
        await screen.findByRole("radio", { name: String(limiar) }),
      ).toBeChecked();
      expect(screen.getAllByRole("radio", { checked: true })).toHaveLength(1);
    },
  );

  it.each(DE_1_A_10)(
    "grava o limiar %i, que volta marcado ao recarregar",
    async (limiar) => {
      const versao = { versao: 1, limiar_de_fit: limiar };
      let atual: Dados = { ...VAZIA, limiares: DE_1_A_10 };
      const envios = servir(
        () => atual,
        () => {
          atual = {
            ...atual,
            politica: { ativa: null, rascunhos: [versao], ativacoes: [] },
          };
          return json({ ...versao, criada: true });
        },
        () => {
          atual = {
            ...atual,
            politica: { ativa: versao, rascunhos: [], ativacoes: [] },
          };
          return json(atual);
        },
      );
      const tela = abrir();
      await userEvent.click(
        await screen.findByRole("radio", { name: String(limiar) }),
      );
      await userEvent.click(salvarLimiar());
      await userEvent.click(
        await screen.findByRole("button", {
          name: "Ativar a versão 1 do limiar",
        }),
      );
      await userEvent.type(screen.getByLabelText(/Seu nome/), "Pessoa");
      await userEvent.click(botao("Confirmar ativação"));
      expect(
        await screen.findByText(`Limiar ${limiar} ativado.`),
      ).toBeVisible();
      expect(envios()[0]).toEqual([
        "/api/estrategia/politica/rascunho",
        { limiar_de_fit: limiar },
      ]);

      tela.unmount();
      abrir();
      expect(
        await screen.findByRole("radio", { name: String(limiar) }),
      ).toBeChecked();
    },
  );

  it("grava a nota escolhida, e não a que está em uso", async () => {
    const envios = servir(
      () => ({
        ...VAZIA,
        limiares: DE_1_A_10,
        politica: {
          ativa: { versao: 1, limiar_de_fit: 7 },
          rascunhos: [],
          ativacoes: [],
        },
      }),
      () => json({ versao: 2, limiar_de_fit: 4, criada: true }),
    );
    abrir();

    await userEvent.click(await screen.findByRole("radio", { name: "4" }));
    expect(screen.getByRole("radio", { name: "4" })).toBeChecked();
    await userEvent.click(salvarLimiar());

    expect(
      await screen.findByText("Rascunho com limiar 4 salvo. Nada mudou ainda."),
    ).toBeVisible();
    expect(envios()).toEqual([
      ["/api/estrategia/politica/rascunho", { limiar_de_fit: 4 }],
    ]);
  });

  it("explica a nota mínima com o exemplo de 10 critérios", async () => {
    servir(() => VAZIA);
    abrir();
    expect(
      await screen.findByText(/Fit é a nota, de 0 a 10/),
    ).toHaveTextContent(
      "Só fica pronta para abordagem a empresa que alcança esta nota. Com 10 critérios, nota 5 pede 5 atendidos.",
    );
    expect(screen.queryByRole("radio", { checked: true })).toBeNull();
  });
});

describe("pesos", () => {
  const salvarPesos = () =>
    regiao("Pesos da ordem da fila").getByRole("button", {
      name: "Salvar rascunho",
    });
  const OUTROS = { ...PESOS, fit: 35, cobertura: 20 };
  const COM_PESOS: Dados = {
    ...VAZIA,
    pesos: {
      ativa: null,
      rascunhos: [{ versao: 2, ...OUTROS }],
      ativacoes: [],
    },
  };

  it("recusa na tela o que não soma 100, sem enviar", async () => {
    const envios = servir(() => VAZIA);
    abrir();
    await userEvent.clear(
      await screen.findByRole("spinbutton", { name: "Fit" }),
    );
    await userEvent.click(salvarPesos());
    expect(screen.getByRole("alert")).toHaveTextContent("somar 100");
    await userEvent.type(peso("Fit"), "39");
    expect(screen.getByText("Soma: 99 de 100")).toBeVisible();
    await userEvent.click(salvarPesos());
    expect(screen.getByRole("alert")).toHaveTextContent("somar 100");
    expect(envios()).toEqual([]);
    expect(screen.getByText(/não é\s+chance de compra/)).toBeVisible();
  });

  it("salva o rascunho sem ativar nada", async () => {
    let atual = VAZIA;
    const envios = servir(
      () => atual,
      () => {
        atual = COM_PESOS;
        return json({ versao: 2, ...OUTROS, criada: true });
      },
    );
    abrir();
    await userEvent.clear(
      await screen.findByRole("spinbutton", { name: "Fit" }),
    );
    await userEvent.type(peso("Fit"), "35");
    await userEvent.clear(peso("Cobertura"));
    await userEvent.type(peso("Cobertura"), "20");
    await userEvent.click(salvarPesos());
    expect(
      await screen.findByRole("button", {
        name: "Ativar a versão 2 dos pesos",
      }),
    ).toBeVisible();
    expect(envios()).toEqual([["/api/estrategia/pesos/rascunho", OUTROS]]);
  });

  it("o Enter segurado que abre a confirmação não ativa os pesos", async () => {
    const envios = servir(
      () => COM_PESOS,
      () => json(COM_PESOS),
    );
    abrir();
    const ativar = await screen.findByRole("button", {
      name: "Ativar a versão 2 dos pesos",
    });
    ativar.focus();
    await userEvent.keyboard("{Enter>8/}");
    expect(botao("Confirmar ativação")).toHaveFocus();
    expect(envios()).toEqual([]);
  });

  it("o segundo clique do duplo clique não ativa os pesos", async () => {
    const envios = servir(
      () => COM_PESOS,
      () => json(COM_PESOS),
    );
    abrir();
    await userEvent.click(
      await screen.findByRole("button", {
        name: "Ativar a versão 2 dos pesos",
      }),
    );
    fireEvent.click(botao("Confirmar ativação"), { detail: 2 });
    // A ativação confere a prévia antes de enviar: espera essa volta.
    await act(() => new Promise((ok) => setTimeout(ok)));
    expect(envios()).toEqual([]);
    await userEvent.click(botao("Confirmar ativação"));
    expect(
      await screen.findByText("Pesos na versão 2 ativados."),
    ).toHaveFocus();
    expect(envios()).toHaveLength(1);
  });

  it("ativa depois da confirmação, sem pedir nem enviar nome", async () => {
    const envios = servir(
      () => COM_PESOS,
      () => json(COM_PESOS),
    );
    abrir();
    await userEvent.click(
      await screen.findByRole("button", {
        name: "Ativar a versão 2 dos pesos",
      }),
    );
    expect(envios()).toEqual([]);
    expect(screen.queryByLabelText(/Seu nome/)).toBeNull();
    expect(botao("Confirmar ativação")).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(
      await screen.findByText("Pesos na versão 2 ativados."),
    ).toHaveFocus();
    expect(envios()).toEqual([
      [
        "/api/estrategia/pesos/ativacao",
        {
          versao: 2,
          versao_ativa: null,
          versoes_da_previa: expect.objectContaining({ pesos: null }),
        },
      ],
    ]);
  });
});

describe("prévia antes de ativar", () => {
  const par = (alvo_id: string, estado_atual: string, estado_novo: string) => ({
    alvo_tipo: "company",
    alvo_id,
    oferta_id: "oferta",
    estado_atual,
    estado_novo,
  });
  const abrirConfirmacao = async (nome: string) => {
    abrir();
    await userEvent.click(await screen.findByRole("button", { name: nome }));
    return within(await screen.findByRole("form"));
  };
  const doLimiar = () => abrirConfirmacao("Ativar a versão 2 do limiar");

  it("mostra o nome da empresa e o da oferta, e o identificador só quando faltam", async () => {
    previa = () =>
      json({
        ...SEM_PREVIA,
        total_de_pares: 2,
        estados: [
          {
            ...par("com-nome", "ineligible", "actionable"),
            nome_da_empresa: "Aurora Sintética",
            nome_da_oferta: "Consultoria Sintética",
          },
          {
            ...par("sem-nome", "ineligible", "actionable"),
            nome_da_empresa: null,
            nome_da_oferta: null,
          },
        ],
      });
    servir(() => COM_RASCUNHO);
    const form = await doLimiar();
    const lista = await form.findByRole("list", {
      name: "Passam a ser acionáveis",
    });
    expect(
      within(lista)
        .getAllByRole("listitem")
        .map((li) => li.textContent),
    ).toEqual([
      "Aurora Sintética, oferta Consultoria Sintética: de não passa para acionável",
      "Empresa sem-nome, oferta oferta: de não passa para acionável",
    ]);
  });

  it("nos pesos marca quem foi bloqueado depois, mudando de lugar ou não", async () => {
    const posicao = (alvo_id: string, nova: number, bloqueado: boolean) => ({
      alvo_tipo: "company",
      alvo_id,
      oferta_id: "oferta",
      posicao_atual: 1,
      nota_atual: "70.00",
      posicao_nova: nova,
      nota_nova: "70.00",
      bloqueado,
    });
    previa = () =>
      json({
        ...SEM_PREVIA,
        versoes: TODAS,
        total_de_pares: 3,
        posicoes: [
          posicao("moveu", 2, true),
          posicao("parada", 1, true),
          posicao("livre", 1, false),
        ],
        rankings: [],
      });
    servir(() => TRES);
    const form = await abrirConfirmacao("Ativar a versão 2 dos pesos");
    const itens = async (nome: string) =>
      within(await form.findByRole("list", { name: nome }))
        .getAllByRole("listitem")
        .map((li) => li.textContent);
    expect(await itens("Mudam de posição ou nota")).toEqual([
      "Empresa moveu, oferta oferta: de 1º (nota 70,00) para 2º (nota 70,00) · bloqueado",
    ]);
    expect(await itens("Bloqueados sem mudar de lugar")).toEqual([
      "Empresa parada, oferta oferta: 1º (nota 70,00) · bloqueado",
    ]);
  });

  const BOTOES = {
    politica: "Ativar a versão 2 do limiar",
    icp: "Ativar a versão 2 do cliente ideal",
    pesos: "Ativar a versão 2 dos pesos",
  } as const;
  const TIPOS = ["politica", "icp", "pesos"] as const;
  const COMBINACOES = TIPOS.flatMap((aberto) =>
    TIPOS.map((outro) => [aberto, outro] as const),
  );
  /** O estado depois que outra aba ativou uma versão de `tipo`. */
  const comOutraVersao = (tipo: (typeof TIPOS)[number]): Dados => {
    const novo = structuredClone(TRES);
    const ativa = novo[tipo].ativa;
    if (ativa) ativa.versao = 3;
    return novo;
  };
  const confirmar = async (form: ReturnType<typeof within>) => {
    const nome = form.queryByLabelText(/Seu nome/);
    if (nome) await userEvent.type(nome, "Pessoa Sintética");
    await userEvent.click(
      form.getByRole("button", { name: "Confirmar ativação" }),
    );
  };

  it.each(COMBINACOES)(
    "confirmação de %s aberta: mudança de %s na outra aba invalida a prévia",
    async (aberto, outro) => {
      let atual = TRES;
      const envios = servir(() => atual);
      const form = await abrirConfirmacao(BOTOES[aberto]);
      expect(await form.findByText(/Não há o que comparar/)).toBeVisible();

      atual = comOutraVersao(outro);
      window.dispatchEvent(new Event("focus"));

      expect(await form.findByText(/O que está em uso mudou/)).toBeVisible();
      expect(
        form.getByRole("button", { name: "Confirmar ativação" }),
      ).toHaveAttribute("aria-disabled", "true");
      await confirmar(form);
      expect(envios()).toEqual([]);

      await userEvent.click(
        form.getByRole("button", { name: "Gerar a prévia de novo" }),
      );
      expect(await form.findByText(/Não há o que comparar/)).toBeVisible();
      expect(form.queryByText(/O que está em uso mudou/)).toBeNull();
    },
  );

  it.each(TIPOS)(
    "confirmação de %s aberta: sem mudança a prévia continua valendo",
    async (aberto) => {
      previa = () => json({ ...SEM_PREVIA, versoes: TODAS });
      const envios = servir(
        () => TRES,
        () => json(TRES),
      );
      const form = await abrirConfirmacao(BOTOES[aberto]);
      expect(await form.findByText(/Não há o que comparar/)).toBeVisible();
      window.dispatchEvent(new Event("focus"));
      await confirmar(form);
      await screen.findByText(/ativad[oa]s?\.$/);
      expect(envios()).toHaveLength(1);
    },
  );

  it("confere de novo na hora de confirmar, mesmo sem a janela ganhar foco", async () => {
    let atual = TRES;
    previa = () => json({ ...SEM_PREVIA, versoes: TODAS });
    const envios = servir(() => atual);
    const form = await doLimiar();
    expect(await form.findByText(/Não há o que comparar/)).toBeVisible();
    atual = comOutraVersao("icp");
    await confirmar(form);
    expect(await form.findByText(/O que está em uso mudou/)).toBeVisible();
    expect(
      form.getByRole("button", { name: "Gerar a prévia de novo" }),
    ).toHaveFocus();
    expect(envios()).toEqual([]);
  });

  it("ativar outra configuração na mesma tela também invalida a prévia aberta", async () => {
    let atual = TRES;
    previa = () => json({ ...SEM_PREVIA, versoes: TODAS });
    servir(
      () => atual,
      () => {
        atual = comOutraVersao("pesos");
        return json(atual);
      },
    );
    const limiar = await doLimiar();
    expect(await limiar.findByText(/Não há o que comparar/)).toBeVisible();
    await userEvent.click(botao("Ativar a versão 2 dos pesos"));
    const pesos = within(
      screen.getByRole("form", { name: /dos pesos/ }),
    ).getByRole("button", { name: "Confirmar ativação" });
    await userEvent.click(pesos);
    expect(await limiar.findByText(/O que está em uso mudou/)).toBeVisible();
  });

  it("separa quem passa a ser e quem deixa de ser acionável", async () => {
    previa = () =>
      json({
        ...SEM_PREVIA,
        total_de_pares: 51,
        estados: [
          par("entra", "ineligible", "actionable"),
          par("sai", "actionable", "ineligible"),
          par("fica", "actionable", "actionable"),
        ],
      });
    servir(() => COM_RASCUNHO);
    const form = await doLimiar();
    expect(await form.findByText(/Comparadas 3 de 51/)).toBeVisible();
    const itens = (nome: string) =>
      within(form.getByRole("list", { name: nome }))
        .getAllByRole("listitem")
        .map((li) => li.textContent);
    expect(itens("Passam a ser acionáveis")).toEqual([
      "Empresa entra, oferta oferta: de não passa para acionável",
    ]);
    expect(itens("Deixam de ser acionáveis")).toEqual([
      "Empresa sai, oferta oferta: de acionável para não passa",
    ]);
  });

  it("sem empresa qualificada diz que não há o que comparar, sem zero", async () => {
    servir(() => COM_RASCUNHO);
    const form = await doLimiar();
    expect(await form.findByText(/Não há o que comparar/)).toBeVisible();
    expect(form.queryByText(/acionáveis/)).toBeNull();
  });

  it("não mostra a prévia de outra versão em uso", async () => {
    previa = () =>
      json({
        ...SEM_PREVIA,
        versoes: { icp: 1, politica: 3, pesos: null },
        total_de_pares: 1,
        estados: [par("entra", "ineligible", "actionable")],
      });
    servir(() => COM_RASCUNHO);
    const form = await doLimiar();
    expect(await form.findByText(/O que está em uso mudou/)).toBeVisible();
    expect(form.queryByRole("list")).toBeNull();
  });

  it("diz quando a prévia não pôde ser calculada", async () => {
    previa = () => recusa(503, "banco_ocupado", "O banco está ocupado.");
    servir(() => COM_RASCUNHO);
    const form = await doLimiar();
    expect(
      await form.findByText(/Não foi possível calcular a prévia/),
    ).toHaveTextContent("O banco está ocupado.");
  });

  it("nos pesos mostra posição e nota que mudam", async () => {
    previa = () =>
      json({
        ...SEM_PREVIA,
        total_de_pares: 1,
        posicoes: [
          {
            alvo_tipo: "company",
            alvo_id: "sobe",
            oferta_id: "oferta",
            posicao_atual: 2,
            nota_atual: "70.00",
            posicao_nova: 1,
            nota_nova: "82.50",
          },
        ],
        rankings: [{ oferta_id: "outra", situacao: "desatualizado" }],
      });
    servir(() => ({
      ...VAZIA,
      pesos: {
        ativa: null,
        rascunhos: [{ versao: 2, ...PESOS, fit: 35, cobertura: 20 }],
        ativacoes: [],
      },
    }));
    const form = await abrirConfirmacao("Ativar a versão 2 dos pesos");
    expect(
      await form.findByText(
        "Empresa sobe, oferta oferta: de 2º (nota 70,00) para 1º (nota 82,50)",
      ),
    ).toBeVisible();
    expect(form.getByText(/desatualizada na oferta outra/)).toBeVisible();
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

  it("diz cada critério em palavras, antes do código gravado", async () => {
    const longo = "municipio_codigo:um_de:9001,9002,9003";
    const listas = { impeditivos: [], opcionais: [] };
    servir(() => ({
      ...VAZIA,
      icp: {
        ativa: {
          ...listas,
          versao: 1,
          obrigatorios: ["uf:um_de:RJ", "campo_novo:um_de:x"],
        },
        rascunhos: [{ ...listas, versao: 2, obrigatorios: [longo] }],
        ativacoes: [],
      },
    }));
    abrir();
    const bloco = await screen.findByRole("region", { name: "Cliente ideal" });
    const item = (criterio: string) =>
      within(bloco).getByText(criterio, { selector: "code" }).parentElement;
    expect(item("uf:um_de:RJ")).toHaveTextContent(/^Estado: RJ uf:um_de:RJ$/);
    // No rascunho também.
    expect(item(longo)).toHaveTextContent(
      `Município (código): 9001, 9002 ou 9003 ${longo}`,
    );
    // Fora da forma: só como está gravado.
    expect(item("campo_novo:um_de:x")?.textContent).toBe("campo_novo:um_de:x");
  });

  it("a ajuda diz o que é cada operador e cada campo, com exemplo", async () => {
    servir(() => VAZIA);
    abrir();
    const bloco = await screen.findByRole("region", { name: "Cliente ideal" });
    const itens = (name: string) =>
      within(within(bloco).getByRole("list", { name }))
        .getAllByRole("listitem")
        .map((li) => li.textContent);
    expect(itens("Operadores")).toEqual([
      "um_de: é um destes; separe os valores com vírgula. Exemplo: uf:um_de:ES,RJ,SP",
      "comeca_com: começa com. Exemplo: cnae_principal:comeca_com:86",
      "presente: tem o dado informado, sem valor. Exemplo: email:presente",
    ]);
    expect(itens("Campos")).toEqual([
      "uf: estado, pela sigla. Exemplo: uf:um_de:RJ,SP",
      "municipio_codigo: município, pelo código. Exemplo: municipio_codigo:um_de:6001",
      "cnae_principal: atividade principal, o CNAE sem ponto. Exemplo: cnae_principal:um_de:8630503",
      "tipo_negocio: tipo de negócio (ecommerce, b2b_servicos, clinica, saas ou outro); não vale nos obrigatórios. Exemplo: tipo_negocio:um_de:ecommerce,saas",
      "perfil_social: rede social, como rede/nome. Exemplo: perfil_social:um_de:instagram/loja",
      "telefone: telefone; use presente ou o começo (país e DDD). Exemplo: telefone:comeca_com:5521",
      "email: e-mail; use presente ou o começo (a parte antes do @). Exemplo: email:comeca_com:contato@",
    ]);
    expect(
      within(bloco).getByLabelText(/^Obrigatórios/),
    ).toHaveAccessibleDescription(/campo:operador:valor/);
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
        {
          versao: 1,
          versao_ativa: null,
          autor: "Pessoa",
          versoes_da_previa: expect.objectContaining({ icp: null }),
        },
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
