// A investigação de uma empresa (issue 357, critérios 3, 4 e 5): situação, meta, gasto e controles.
// Cliente HTTP real, servidor falso com o contrato da issue 325.
import { fireEvent } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { adiavel } from "../test/execucoes";
import {
  abrirInvestigacao,
  acharTitulo,
  botao,
  passar,
  relogioFalso,
  rotaDe,
} from "../test/investigacao";
import { screen, userEvent, within } from "../test/render";
import {
  criarServidorDaInvestigacao,
  type EmpresaFalsa,
  empresa,
  LIMITES_DE_3,
  type ServidorDaInvestigacao,
  SITE_FORA_DO_AR,
} from "../test/servidorDaInvestigacao";
import { resposta } from "../test/servidorDeTarefas";

const MIB = 1024 * 1024;
const NOME = "Empresa Exemplo 01";
const com = (extra: Partial<EmpresaFalsa>) =>
  criarServidorDaInvestigacao(
    [
      empresa(1, { sites: ["empresa-01.example.com"], ...extra }),
      empresa(2, { gasto: { acoes: 4 } }),
    ],
    { limites: LIMITES_DE_3 },
  );

async function abrir(servidor: ServidorDaInvestigacao) {
  abrirInvestigacao(servidor, { rota: rotaDe("inv-01") });
  await acharTitulo("Meta");
}

async function abrirComRelogio(servidor: ServidorDaInvestigacao) {
  relogioFalso();
  abrirInvestigacao(servidor, {
    rota: rotaDe("inv-01"),
    intervaloPadraoMs: 1000,
  });
  await passar(0);
}

const situacao = () =>
  screen
    .getAllByRole("status")
    .find((s) => s.classList.contains("iv-situacao")) as HTMLElement;
const CONTROLES = ["Pausar", "Retomar", "Cancelar investigação"] as const;
const naTela = (c: (typeof CONTROLES)[number]) =>
  screen.queryByRole<HTMLButtonElement>("button", { name: c });
const ligados = () => CONTROLES.filter((c) => naTela(c)?.disabled === false);

afterEach(() => vi.useRealTimers());

describe("o que a tela mostra", () => {
  it("nome, lugar, situação, meta, e o gasto desta empresa ao lado do total", async () => {
    await abrir(
      com({
        estado: "rodando",
        atingida: false,
        gasto: { acoes: 2, bytes: 3 * MIB },
      }),
    );
    expect(screen.getByRole("heading", { level: 1, name: NOME })).toHaveFocus();
    expect(screen.getByText("Município Sintético Alfa, RJ")).toBeVisible();
    expect(situacao()).toHaveTextContent(
      "Em andamentoO Sift está investigando esta empresa.",
    );
    const meta = within(screen.getByRole("region", { name: "Meta" }));
    expect(
      meta.getByText("Encontrar o CNPJ da empresa no site dela"),
    ).toBeVisible();
    expect(meta.getByText("Ainda não atingida")).toBeVisible();
    const limite = within(
      screen.getByRole("region", { name: "Limite e gasto" }),
    );
    expect(limite.getByText("Gasto: 6 de 24")).toBeVisible();
    expect(limite.getByText("Gasto com esta empresa: 2.")).toBeVisible();
    expect(limite.getByText("Gasto com esta empresa: 3 MB.")).toBeVisible();
    expect(limite.getByText("Não medido")).toBeVisible();
    expect(document.body).not.toHaveTextContent(/inv-01|prosp-1|cnpj\b/);
    expect(
      screen.getByRole("link", { name: "← Todas as empresas" }),
    ).toHaveAttribute("href", "/prospectar/prosp-1/investigacao");
  });

  it.each<[string, Partial<EmpresaFalsa>, number]>([
    ["sem o bloco", { bloco: undefined }, 2],
    ["bloco vazio", { bloco: {} }, 2],
    [
      "sem as datas",
      { tarefa: { criada_em: undefined, iniciada_em: undefined } },
      1,
    ],
    ["sem o tipo", { tarefa: { tipo: undefined } }, 0],
  ])("%s: continua de pé, com os controles", async (_, extra, faltam) => {
    await abrir(com({ estado: "rodando", ...extra }));
    expect(situacao()).toHaveTextContent(/^Em andamento/);
    expect(screen.queryAllByText("Não informado")).toHaveLength(faltam);
    expect(ligados()).toEqual(["Pausar", "Cancelar investigação"]);
    expect(document.body).not.toHaveTextContent(/undefined|null|NaN|\[object/);
  });

  it("contador ausente num gasto parcial não vira zero", async () => {
    await abrir(
      com({
        estado: "rodando",
        bloco: { orcamento: { acoes: { limite: 10, gasto: 0 } } },
      }),
    );
    expect(screen.getByText("Gasto: 0 de 10")).toBeVisible();
    expect(
      screen.getByText("Em uso agora: não informado. Restante: não informado."),
    ).toBeVisible();
  });

  it("estado novo não oferece controle e não mostra o código", async () => {
    await abrir(com({ estado: "hibernando" }));
    expect(situacao()).toHaveTextContent(/^Situação não reconhecida/);
    expect(screen.queryByRole("group", { name: /^Controles/ })).toBeNull();
    expect(document.body).not.toHaveTextContent("hibernando");
  });

  it("parada não é reprovação: o motivo aparece em texto simples", async () => {
    await abrir(
      com({
        estado: "concluida",
        atingida: false,
        parada: { codigo: "orcamento", natureza: "limite" },
      }),
    );
    expect(situacao()).toHaveTextContent(
      "TerminadaO limite confirmado acabou antes da meta.",
    );
    expect(screen.getByText("Não atingida")).toBeVisible();
    expect(document.body).not.toHaveTextContent(/reprovad/i);
    expect(ligados()).toEqual([]);
  });

  it("investigação de outro Workspace ou inexistente tem texto próprio, sem o id", async () => {
    abrirInvestigacao(com({}), { rota: rotaDe("inv-99") });
    await acharTitulo("Investigação não encontrada");
    expect(screen.queryByRole("group")).toBeNull();
    expect(document.body).not.toHaveTextContent("inv-99");
  });

  it("falha ao carregar e ao atualizar têm saída, e a última situação fica", async () => {
    const servidor = com({ estado: "rodando" });
    const falhar = () =>
      servidor.interceptar(() => resposta(500, { detail: "TEXTO-INTERNO" }));
    falhar();
    abrirInvestigacao(servidor, { rota: rotaDe("inv-01") });
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Não foi possível carregar esta investigação.",
    );
    servidor.interceptar(undefined);
    await userEvent.click(botao("Tentar de novo"));
    await acharTitulo("Meta");
    falhar();
    await userEvent.click(botao("Atualizar agora"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Mostrando a última situação carregada.",
    );
    expect(situacao()).toHaveTextContent(/^Em andamento/);
    expect(document.body).not.toHaveTextContent("TEXTO-INTERNO");
  });
});

describe("pausar, retomar e cancelar", () => {
  it.each([
    ["na_fila", ["Pausar", "Cancelar investigação"]],
    ["rodando", ["Pausar", "Cancelar investigação"]],
    ["pausando", ["Cancelar investigação"]],
    ["pausada", ["Retomar", "Cancelar investigação"]],
    ["cancelando", []],
    ["cancelada", []],
    ["concluida", []],
    ["falhou", []],
  ])("%s liga só os controles que valem", async (estado, esperados) => {
    await abrir(com({ estado }));
    expect(ligados()).toEqual(esperados);
    const terminou = ["cancelada", "concluida", "falhou"].includes(estado);
    expect(CONTROLES.filter((c) => !naTela(c))).toEqual(
      terminou ? ["Retomar"] : [],
    );
    expect(screen.queryByRole("button", { name: /Duplicar/ })).toBeNull();
  });

  it("site que não respondeu: diz para tentar mais tarde, sem 'Retomar'", async () => {
    await abrir(com(SITE_FORA_DO_AR));
    expect(situacao()).toHaveTextContent(
      "TerminadaO site não respondeu. Isto não reprova a empresa. Você pode tentar de novo mais tarde.",
    );
    expect(screen.getByText("Não atingida")).toBeVisible();
    expect(screen.queryByRole("button", { name: /Retomar/ })).toBeNull();
    expect(document.body).not.toHaveTextContent(
      /retomar|site_nao_respondeu|precisa_de_acao|empresa-01\.example/i,
    );
  });

  it.each(["fonte_indisponivel", "nome_nao_resolvido", "reserva_expirada"])(
    "a mesma natureza numa pausada (%s) continua com 'Retomar', que funciona",
    async (codigo) => {
      const servidor = com({
        estado: "pausada",
        atingida: false,
        parada: { codigo, natureza: SITE_FORA_DO_AR.parada.natureza },
      });
      await abrir(servidor);
      expect(situacao()).toHaveTextContent(
        "PausadaO site não respondeu. Você pode retomar.",
      );
      await userEvent.click(botao("Retomar"));
      expect(await screen.findByText("Na fila")).toBeVisible();
      expect(servidor.pedidos("retomar")).toBe(1);
    },
  );

  it.each([true, false])(
    "409 com GET separado, terminou = %s: mantém o foco no teclado",
    async (terminou) => {
      const servidor = com({ estado: "pausada" });
      const leitura = adiavel<undefined>();
      await abrir(servidor);
      servidor.interceptar((metodo) =>
        metodo === "POST" ? resposta(409, {}) : leitura.promessa,
      );
      const usuario = userEvent.setup();
      botao("Retomar").focus();
      await usuario.keyboard("{Enter}");
      expect(await screen.findByText(/A situação mudou antes/)).toBeVisible();
      expect(botao("Retomar")).toHaveFocus();
      if (terminou) servidor.mudar(1, SITE_FORA_DO_AR);
      else
        servidor.mudar(1, {
          parada: { codigo: "pausada", natureza: "pedido" },
        });
      leitura.resolver(undefined);
      await screen.findByText(
        terminou ? /^O site não respondeu/ : "Pausada por você.",
      );
      expect(situacao()).toHaveTextContent(terminou ? "Terminada" : "Pausada");
      expect(servidor.pedidos("retomar")).toBe(1);
      if (!terminou) return expect(botao("Retomar")).toHaveFocus();
      expect(naTela("Retomar")).toBeNull();
      expect(
        screen.getByRole("group", { name: "Controles da investigação" }),
      ).toHaveFocus();
    },
  );

  it("terminou enquanto a pessoa retomava: 'Retomar' some e o foco não se perde", async () => {
    const servidor = com({ estado: "pausada" });
    await abrir(servidor);
    servidor.mudar(1, SITE_FORA_DO_AR);
    await userEvent.click(botao("Retomar"));
    expect(await screen.findByText(/^O site não respondeu/)).toBeVisible();
    expect(screen.queryByRole("button", { name: /Retomar/ })).toBeNull();
    expect(
      screen.getByRole("group", { name: "Controles da investigação" }),
    ).toHaveFocus();
  });

  it("pausar mostra a espera, sai uma vez e a pausa pode ser retomada", async () => {
    const servidor = com({ estado: "na_fila" });
    const espera = adiavel<undefined>();
    await abrir(servidor);
    servidor.interceptar((metodo) =>
      metodo === "POST" ? espera.promessa : undefined,
    );
    await userEvent.dblClick(botao("Pausar"));
    expect(botao("Pausar…")).toBeDisabled();
    espera.resolver(undefined);
    expect(await screen.findByText("Pausada por você.")).toBeVisible();
    expect(servidor.pedidos("pausar")).toBe(1);
    await userEvent.click(botao("Retomar"));
    expect(await screen.findByText("Na fila")).toBeVisible();
    expect(servidor.pedidos("retomar")).toBe(1);
  });

  it("cancelar pede confirmação; manter não envia, confirmar envia uma vez", async () => {
    const servidor = com({ estado: "rodando" });
    await abrir(servidor);
    await userEvent.click(botao("Cancelar investigação"));
    expect(
      screen.getByRole("group", {
        name: "Cancelar esta investigação? Não há como desfazer.",
      }),
    ).toBeVisible();
    expect(servidor.pedidos("cancelar")).toBe(0);
    await userEvent.click(botao("Manter investigação"));
    expect(servidor.pedidos("cancelar")).toBe(0);
    await userEvent.click(botao("Cancelar investigação"));
    await userEvent.dblClick(botao("Confirmar cancelamento"));
    expect(await screen.findByText("Cancelando")).toBeVisible();
    expect(servidor.pedidos("cancelar")).toBe(1);
  });

  it("terminou com a confirmação do cancelamento aberta: fecha e nada sai", async () => {
    const servidor = com({ estado: "rodando" });
    await abrirComRelogio(servidor);
    fireEvent.click(botao("Cancelar investigação"));
    servidor.mudar(1, {
      estado: "concluida",
      parada: { codigo: "meta_atingida", natureza: "fim_normal" },
    });
    await passar(1000);
    expect(
      screen.queryByRole("button", { name: "Confirmar cancelamento" }),
    ).toBeNull();
    expect(
      screen.getByText(/O estado da investigação mudou e a confirmação/),
    ).toBeVisible();
    expect(servidor.pedidos("cancelar")).toBe(0);
  });

  it("recusa do servidor vira frase, sem o texto interno, e a situação é relida", async () => {
    const servidor = com({ estado: "rodando" });
    await abrir(servidor);
    servidor.mudar(1, { estado: "cancelando" });
    await userEvent.click(botao("Pausar"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Não foi possível pausar: A situação mudou antes do pedido.",
    );
    expect(await screen.findByText("Cancelando")).toBeVisible();
    expect(document.body).not.toHaveTextContent("estado interno");
  });

  it("cancelar uma pausada não sugere mais retomar", async () => {
    const servidor = com({ estado: "pausada" });
    servidor.mudar(1, {
      parada: { codigo: "fonte_indisponivel", natureza: "precisa_de_acao" },
    });
    await abrir(servidor);
    expect(situacao()).toHaveTextContent(/Você pode retomar/);
    servidor.mudar(1, { estado: "cancelada" });
    await userEvent.click(botao("Atualizar agora"));
    expect(await screen.findByText("Cancelada por você.")).toBeVisible();
    expect(situacao()).not.toHaveTextContent(/retomar/);
  });
});

describe("endereço da execução", () => {
  it("a investigação aberta por /execucoes vai para a tela dela, sem códigos", async () => {
    const servidor = com({
      estado: "concluida",
      parada: { codigo: "sem_pistas", natureza: "fim_normal" },
    });
    abrirInvestigacao(servidor, { rota: "/execucoes/inv-01" });
    await acharTitulo("Meta");
    expect(document.body).not.toHaveTextContent("sem_pistas");
  });

  it("uma tarefa que não é investigação continua no monitor", async () => {
    const servidor = com({
      estado: "rodando",
      tarefa: { tipo: "lote", investigacao: undefined },
    });
    abrirInvestigacao(servidor, { rota: "/execucoes/inv-01" });
    await acharTitulo("Execução inv-01");
    await acharTitulo("Motivo de parada");
    expect(screen.queryByRole("heading", { name: "Meta" })).toBeNull();
  });
});
