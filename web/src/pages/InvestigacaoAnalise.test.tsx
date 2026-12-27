// O passo da análise e a atualização até o fim (issue 512), na tela de uma empresa e na lista.
// Cliente HTTP real, servidor falso com o contrato e relógio simulado; só dados sintéticos.
import { fireEvent, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { abrirInvestigacao, botao, passar, rotaDe } from "../test/investigacao";
import { screen, userEvent, within } from "../test/render";
import {
  analiseFalsa,
  criarServidorDaInvestigacao,
  type EmpresaFalsa,
  empresa,
  LIMITES_DE_3,
  ROTA_DO_PEDIDO,
  type ServidorDaInvestigacao,
} from "../test/servidorDaInvestigacao";
import { resposta } from "../test/servidorDeTarefas";

const MINUTO = 60_000;
/** O servidor falso diz que as execuções terminadas acabaram às 10h30. */
const AGORA = "2026-01-10T10:31:00Z";
const DESLIGADA =
  "Sem análise: a leitura de sites está desligada neste servidor.";
const NAO_APARECEU =
  "A análise ainda não apareceu. A tela parou de conferir sozinha.";
const ESPERANDO =
  "A investigação terminou. Esperando a análise começar; pode demorar quando há outras na fila.";
const RECARREGAR = "Recarregar a análise";

const PENDENTE = analiseFalsa("rodando", {
  situacao_do_site: "sem_cnpj",
  passos: [
    { passo: "preparar_analise", estado: "concluido", codigo: null },
    { passo: "avaliar_fit", estado: "falhou", codigo: "avaliar_fit_falhou" },
  ],
  ofertas: [
    {
      oferta_id: "oferta-sintetica",
      estado: "pendente",
      motivos: ["sem_sinal", "sem_pergunta"],
      codigo_da_ia: "sem_dados",
    },
  ],
});

const concluida = (extra: Partial<EmpresaFalsa> = {}): EmpresaFalsa =>
  empresa(1, {
    estado: "concluida",
    sites: ["empresa-01.example.com"],
    ...extra,
  });

const com = (itens: EmpresaFalsa[], leituraAtiva = true) =>
  criarServidorDaInvestigacao(itens, {
    limites: LIMITES_DE_3,
    leituraAtiva,
  });

const relogio = () => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
  vi.setSystemTime(new Date(AGORA));
};

async function abrirEmpresa(
  servidor: ServidorDaInvestigacao,
  intervaloPadraoMs = MINUTO,
) {
  relogio();
  abrirInvestigacao(servidor, { rota: rotaDe("inv-01"), intervaloPadraoMs });
  await passar(0);
}

async function abrirLista(servidor: ServidorDaInvestigacao) {
  relogio();
  abrirInvestigacao(servidor, { intervaloPadraoMs: MINUTO });
  await passar(0);
  await passar(0);
}

const bloco = () => within(screen.getByRole("region", { name: "Análise" }));
const resumo = () => bloco().getByRole("status");
const recarregar = () => screen.queryByRole("button", { name: RECARREGAR });
const leituras = (servidor: ServidorDaInvestigacao) =>
  servidor.chamadas.filter((c) => c.caminho === "/api/tarefas/inv-01").length;

/** Avança minuto a minuto e diz quantas leituras a tela fez no caminho. */
async function lidasEm(minutos: number, contar: () => number): Promise<number> {
  const antes = contar();
  for (let i = 0; i < minutos; i += 1) await passar(MINUTO);
  return contar() - antes;
}

afterEach(() => vi.useRealTimers());

describe("o bloco da análise na tela da empresa", () => {
  it("mostra o último passo, os passos encerrados e o motivo da pendência, sem códigos", async () => {
    await abrirEmpresa(com([concluida({ analise: PENDENTE })]));
    expect(resumo()).toHaveTextContent(
      "Análise em andamento. Último passo: Calcular o Fit (falhou).",
    );
    expect(
      bloco()
        .getAllByRole("listitem")
        .map((li) => li.textContent),
    ).toEqual(
      expect.arrayContaining([
        "Preparar a análise: feito.",
        "Calcular o Fit: falhou. Não foi possível calcular o Fit. A análise segue sem a nota.",
        "Nenhum sinal foi encontrado nas fontes desta empresa.",
        "Falta uma pergunta para confirmar a necessidade com a empresa.",
      ]),
    );
    expect(
      bloco().getByRole("heading", { level: 3, name: "Oportunidade" }),
    ).toBeVisible();
    expect(bloco().getByText("Pendente")).toBeVisible();
    expect(bloco().getByText(/^O site não mostra CNPJ\./)).toBeVisible();
    expect(
      bloco().getByText(
        "O site não tinha informação suficiente para avaliar o Fit.",
      ),
    ).toBeVisible();
    expect(document.body).not.toHaveTextContent(
      /sem_sinal|sem_pergunta|sem_dados|sem_cnpj|avaliar_fit|oferta-sintetica|ana-sintetica/,
    );
    expect(recarregar()).toBeNull();
  });

  it("antes do fim, diz quando a análise começa e não pergunta pelo leitor", async () => {
    const servidor = com([concluida({ estado: "rodando" })]);
    await abrirEmpresa(servidor);
    expect(resumo()).toHaveTextContent(
      "A análise começa quando a investigação terminar.",
    );
    expect(await lidasEm(3, () => leituras(servidor))).toBe(3);
    expect(
      servidor.chamadas.filter((c) => c.caminho === ROTA_DO_PEDIDO),
    ).toEqual([]);
  });

  it("consulta até a análise terminar e então para", async () => {
    const servidor = com([concluida({ analise: PENDENTE })]);
    await abrirEmpresa(servidor);
    expect(await lidasEm(10, () => leituras(servidor))).toBe(10);
    servidor.mudar(1, { analise: analiseFalsa("concluida") });
    await passar(MINUTO);
    expect(resumo()).toHaveTextContent("Análise concluída.");
    expect(await lidasEm(10, () => leituras(servidor))).toBe(0);
  });

  it.each<[string, Partial<EmpresaFalsa>, string]>([
    [
      "investigação cancelada",
      { estado: "cancelada" },
      "Sem análise: só uma investigação concluída é analisada.",
    ],
    [
      "investigação que falhou",
      { estado: "falhou" },
      "Sem análise: só uma investigação concluída é analisada.",
    ],
    [
      "análise concluída",
      { analise: analiseFalsa("concluida") },
      "Análise concluída.",
    ],
    [
      "análise que falhou",
      { analise: analiseFalsa("falhou") },
      "A análise falhou.",
    ],
    [
      "análise cancelada",
      { analise: analiseFalsa("cancelada") },
      "A análise foi cancelada.",
    ],
  ])("%s: para de consultar na hora", async (_, extra, texto) => {
    const servidor = com([concluida(extra)]);
    await abrirEmpresa(servidor);
    expect(resumo()).toHaveTextContent(texto);
    expect(await lidasEm(10, () => leituras(servidor))).toBe(0);
    expect(recarregar()).toBeNull();
  });

  it("sem análise cinco minutos depois do fim, para com o texto e o botão", async () => {
    const servidor = com([concluida()]);
    await abrirEmpresa(servidor);
    expect(resumo()).toHaveTextContent(ESPERANDO);
    expect(await lidasEm(3, () => leituras(servidor))).toBe(3);
    expect(resumo()).toHaveTextContent(ESPERANDO);
    expect(recarregar()).toBeNull();
    await passar(MINUTO);
    expect(resumo()).toHaveTextContent(NAO_APARECEU);
    expect(recarregar()).toBeVisible();
    expect(await lidasEm(10, () => leituras(servidor))).toBe(0);
  });

  it("com a leitura ligada, pergunta pelo leitor uma vez só", async () => {
    const servidor = com([concluida()]);
    await abrirEmpresa(servidor);
    expect(await lidasEm(3, () => leituras(servidor))).toBe(3);
    expect(
      servidor.chamadas.filter((c) => c.caminho === ROTA_DO_PEDIDO),
    ).toHaveLength(1);
  });

  it("a análise que aparece nesse intervalo é mostrada e segue sendo consultada", async () => {
    const servidor = com([concluida()]);
    await abrirEmpresa(servidor);
    await passar(2 * MINUTO);
    servidor.mudar(1, { analise: PENDENTE });
    await passar(MINUTO);
    expect(resumo()).toHaveTextContent(/^Análise em andamento\./);
    expect(await lidasEm(10, () => leituras(servidor))).toBe(10);
  });

  it("vendo a investigação terminar, espera cinco minutos mesmo com a data antiga", async () => {
    const servidor = com([concluida({ estado: "rodando" })]);
    await abrirEmpresa(servidor);
    servidor.mudar(1, {
      estado: "concluida",
      tarefa: { terminada_em: "2026-01-10T08:00:00Z" },
    });
    await passar(MINUTO);
    expect(resumo()).toHaveTextContent(ESPERANDO);
    expect(await lidasEm(4, () => leituras(servidor))).toBe(4);
    expect(resumo()).toHaveTextContent(ESPERANDO);
    await passar(MINUTO);
    expect(resumo()).toHaveTextContent(NAO_APARECEU);
    expect(await lidasEm(10, () => leituras(servidor))).toBe(0);
  });

  it("com a leitura de sites desligada, para na hora com o texto e o botão", async () => {
    const servidor = com([concluida()], false);
    await abrirEmpresa(servidor);
    expect(resumo()).toHaveTextContent(DESLIGADA);
    expect(recarregar()).toBeVisible();
    expect(await lidasEm(10, () => leituras(servidor))).toBe(0);
  });

  it("se não der para saber do leitor, não mostra erro e vale a espera de cinco minutos", async () => {
    const servidor = com([concluida()], false);
    servidor.interceptar((_, caminho) =>
      caminho === ROTA_DO_PEDIDO
        ? resposta(500, { detail: "falha sintética" })
        : undefined,
    );
    await abrirEmpresa(servidor);
    expect(resumo()).toHaveTextContent(ESPERANDO);
    expect(screen.queryByRole("alert")).toBeNull();
    await passar(4 * MINUTO);
    expect(resumo()).toHaveTextContent(NAO_APARECEU);
  });

  it("recarregar traz a análise, volta a consultar e leva o foco ao título do bloco", async () => {
    const servidor = com([concluida()]);
    await abrirEmpresa(servidor);
    await passar(4 * MINUTO);
    servidor.mudar(1, { analise: PENDENTE });
    botao(RECARREGAR).focus();
    fireEvent.click(botao(RECARREGAR));
    await passar(0);
    expect(resumo()).toHaveTextContent(/^Análise em andamento\./);
    expect(recarregar()).toBeNull();
    expect(
      screen.getByRole("heading", { level: 2, name: "Análise" }),
    ).toHaveFocus();
    expect(await lidasEm(3, () => leituras(servidor))).toBe(3);
  });

  it("recarregar sem novidade mantém o foco no botão", async () => {
    const servidor = com([concluida()]);
    await abrirEmpresa(servidor);
    await passar(4 * MINUTO);
    botao(RECARREGAR).focus();
    const antes = leituras(servidor);
    fireEvent.click(botao(RECARREGAR));
    await passar(0);
    expect(leituras(servidor)).toBe(antes + 1);
    expect(resumo()).toHaveTextContent(NAO_APARECEU);
    expect(botao(RECARREGAR)).toHaveFocus();
  });

  it("a consulta repetida não tira o foco nem repete o que não mudou", async () => {
    const servidor = com([concluida({ analise: PENDENTE })]);
    await abrirEmpresa(servidor);
    const volta = screen.getByRole("link", { name: "← Todas as empresas" });
    volta.focus();
    const regioes = screen.getAllByRole("status");
    const mudancas: MutationRecord[] = [];
    const vigia = new MutationObserver((r) => mudancas.push(...r));
    for (const regiao of regioes)
      vigia.observe(regiao, {
        attributes: true,
        characterData: true,
        childList: true,
        subtree: true,
      });
    expect(await lidasEm(3, () => leituras(servidor))).toBe(3);
    mudancas.push(...vigia.takeRecords());
    expect(mudancas).toEqual([]);
    expect(screen.getAllByRole("status")).toEqual(regioes);
    expect(volta).toHaveFocus();
    // Controle: o que muda de fato é anunciado pela mesma região.
    servidor.mudar(1, { analise: analiseFalsa("concluida") });
    await passar(MINUTO);
    mudancas.push(...vigia.takeRecords());
    expect(mudancas).not.toEqual([]);
    expect(screen.getAllByRole("status")).toEqual(regioes);
    expect(volta).toHaveFocus();
    vigia.disconnect();
  });

  it("o botão de recarregar é alcançado e acionado pelo teclado", async () => {
    const servidor = com([concluida()], false);
    abrirInvestigacao(servidor, { rota: rotaDe("inv-01") });
    await screen.findByRole("button", { name: RECARREGAR });
    const usuario = userEvent.setup();
    botao("Atualizar agora").focus();
    await usuario.tab();
    expect(botao(RECARREGAR)).toHaveFocus();
    await usuario.keyboard("{Enter}");
    await waitFor(() => expect(leituras(servidor)).toBe(2));
    expect(botao(RECARREGAR)).toHaveFocus();
  });

  it("mais de uma oferta é numerada, e o que veio incompleto não quebra a tela", async () => {
    const analise = analiseFalsa("concluida", {
      situacao_do_alvo: "ambiguo",
      ofertas: [
        { oferta_id: "a", estado: "fundamentada", motivos: ["completa"] },
        {
          estado: "estado_novo",
          motivos: ["motivo_novo", "outro_motivo_novo"],
        },
      ],
      passos: [{ passo: "passo_novo", estado: "novo", codigo: "codigo_novo" }],
    });
    await abrirEmpresa(com([concluida({ analise })]));
    expect(
      bloco()
        .getAllByRole("heading", { level: 3 })
        .map((h) => h.textContent),
    ).toEqual([
      "Passos encerrados",
      "Oportunidade 1 de 2",
      "Oportunidade 2 de 2",
    ]);
    expect(bloco().getByText(/^Há mais de uma empresa/)).toBeVisible();
    expect(bloco().getByText("Situação não reconhecida")).toBeVisible();
    // Dois motivos desconhecidos aparecem como um texto neutro só.
    expect(bloco().getByText("Motivo não reconhecido.")).toBeVisible();
    expect(
      bloco().getByText(
        "Um passo que esta tela não reconhece: situação não reconhecida. Motivo não reconhecido.",
      ),
    ).toBeVisible();
    expect(document.body).not.toHaveTextContent(
      /_novo|undefined|null|NaN|\[object/,
    );
  });
});

describe("a lista de empresas", () => {
  const empresas = (...analises: unknown[]) =>
    analises.map((analise, i) =>
      empresa(i + 1, {
        estado: "concluida",
        sites: [`empresa-0${i + 1}.example.com`],
        analise,
      }),
    );
  const contagem = () => screen.getByText(/^Terminada: 2\./);
  const lidas = (servidor: ServidorDaInvestigacao) => () =>
    servidor.leiturasDaLista().length;

  it("consulta até as análises terminarem e então para", async () => {
    const servidor = com(empresas(PENDENTE, analiseFalsa("concluida")));
    await abrirLista(servidor);
    expect(await lidasEm(10, lidas(servidor))).toBe(10);
    servidor.mudar(1, { analise: analiseFalsa("concluida") });
    await passar(MINUTO);
    expect(await lidasEm(10, lidas(servidor))).toBe(0);
    expect(contagem()).toHaveTextContent(/^Terminada: 2\.$/);
    expect(recarregar()).toBeNull();
  });

  it("sem análise depois de cinco minutos, para, diz quantas faltam e recarrega", async () => {
    const servidor = com(empresas(null, analiseFalsa("concluida")));
    await abrirLista(servidor);
    expect(await lidasEm(3, lidas(servidor))).toBe(3);
    expect(recarregar()).toBeNull();
    await passar(MINUTO);
    expect(contagem()).toHaveTextContent(
      "Terminada: 2. A análise de 1 empresa ainda não apareceu. A tela parou de conferir sozinha.",
    );
    expect(contagem()).toHaveAttribute("role", "status");
    expect(await lidasEm(10, lidas(servidor))).toBe(0);
    servidor.mudar(1, { analise: analiseFalsa("concluida") });
    botao(RECARREGAR).focus();
    fireEvent.click(botao(RECARREGAR));
    await passar(0);
    await passar(0);
    expect(contagem()).toHaveTextContent(/^Terminada: 2\.$/);
    expect(recarregar()).toBeNull();
    expect(screen.getByRole("heading", { name: "Empresas" })).toHaveFocus();
  });

  it("com a leitura de sites desligada, para na hora e diz por quê", async () => {
    const servidor = com(empresas(null, null), false);
    await abrirLista(servidor);
    expect(contagem()).toHaveTextContent(`Terminada: 2. ${DESLIGADA}`);
    expect(recarregar()).toBeVisible();
    expect(await lidasEm(10, lidas(servidor))).toBe(0);
  });

  it("tudo encerrado sem conclusão para sem aviso", async () => {
    const servidor = com([
      empresa(1, { estado: "cancelada" }),
      empresa(2, { estado: "falhou" }),
    ]);
    await abrirLista(servidor);
    expect(await lidasEm(10, lidas(servidor))).toBe(0);
    expect(screen.queryByText(/análise/i)).toBeNull();
    expect(recarregar()).toBeNull();
  });
});
