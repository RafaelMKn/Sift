import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ConfirmacaoSite } from "./ConfirmacaoSite";
import type { LeituraSite, Props } from "./identidade";

const contexto = {
  workspace_id: "ws-a",
  company_id: "empresa-a",
  establishment_id: "unidade-a",
};
const trecho = {
  ...contexto,
  evidence_id: "ev-a",
  trecho: "Oficina Exemplo em Vila Teste",
  fonte: "https://oficina.example/sobre",
  lido_em: "2026-12-23T00:00:00Z",
};
const inicial: LeituraSite = {
  ...contexto,
  nome: "Oficina Exemplo",
  municipio: "Vila Teste",
  uf: "SP",
  enderecoProtegido: true,
  temCnpj: true,
  dominio: "oficina.example",
  situacao_do_site: "sem_cnpj",
  acao_adicional: "confirmar_site",
  trechos: [trecho],
  confirmacao: null,
  situacao: "Pendente",
  impedimentos: [],
};
const registro = {
  id: "conf-a",
  confirmado_por: "Operação A",
  motivo: "Nome e cidade coincidem",
  em: "2026-12-24T00:00:00Z",
  trecho: trecho.trecho,
  dominio: inicial.dominio,
};
const confirmada = {
  ...inicial,
  acao_adicional: null,
  confirmacao: registro,
  situacao: "Pronta",
};
const nome = () => screen.getByRole("textbox", { name: "Seu nome" });
const motivo = () => screen.getByRole("textbox", { name: "Motivo" });
const radio = () => screen.getByRole("radio");
const enviar = () =>
  screen.getByRole("button", { name: /Confirmar site|Desfazer confirmação/ });
const digitar = (campo: HTMLElement, value: string) =>
  fireEvent.change(campo, { target: { value } });

function pendencia<T>() {
  let resolve!: (valor: T) => void;
  const promise = new Promise<T>((resolver) => {
    resolve = resolver;
  });
  return { resolve, promise };
}

const gravada = {
  id: registro.id,
  alvo_id: contexto.establishment_id,
  dominio: registro.dominio,
  evidence_id: trecho.evidence_id,
  confirmado_por: registro.confirmado_por,
  motivo: registro.motivo,
  em: registro.em,
  desfeita_em: null,
  desfeita_por: null,
};
const resposta = (status = 200, corpo: unknown = gravada) =>
  new Response(JSON.stringify(corpo), { status });
const recusa = (status: number, mensagem: string) =>
  resposta(status, { detail: { codigo: "sintetico", mensagem } });

/** O que saiu pela rede: rota e corpo de cada pedido. */
const pedidos = (rede: ReturnType<typeof vi.fn<typeof fetch>>) =>
  rede.mock.calls.map(([rota, envio]) => [
    rota,
    JSON.parse(String(envio?.body)),
  ]);

afterEach(() => vi.unstubAllGlobals());

function montar(leitura: LeituraSite = inicial) {
  const rede = vi.fn<typeof fetch>().mockImplementation(async () => resposta());
  vi.stubGlobal("fetch", rede);
  const reler = vi
    .fn<Props["reler"]>()
    .mockResolvedValue(leitura.confirmacao ? inicial : confirmada);
  const tela = (valor: LeituraSite) => (
    <ConfirmacaoSite leitura={valor} reler={reler} />
  );
  const { rerender } = render(tela(leitura));
  return {
    rede,
    reler,
    atualizar: (valor: LeituraSite) => rerender(tela(valor)),
  };
}
function preencher() {
  const opcao = screen.queryByRole("radio");
  if (opcao) fireEvent.click(opcao);
  digitar(nome(), "  Equipe teste ");
  digitar(motivo(), "  Conferência local  ");
}

it("compara cadastro protegido e fonte já lida, sem carregar o site", () => {
  const rede = vi.spyOn(globalThis, "fetch");
  try {
    montar();
    expect(
      screen.getByText("O site não mostra o CNPJ. Este site é desta empresa?"),
    ).toBeVisible();
    for (const texto of [
      "Oficina Exemplo",
      "Vila Teste",
      "SP",
      "Não mostramos o endereço porque pode ser residencial.",
      "23/12/2026",
    ])
      expect(screen.getByText(texto)).toBeVisible();
    expect(radio()).toHaveAccessibleName(trecho.trecho);
    const link = screen.getByRole("link");
    expect(link).toHaveAttribute("href", trecho.fonte);
    expect(link).toHaveAttribute("rel", expect.stringContaining("noreferrer"));
    expect(rede).not.toHaveBeenCalled();
  } finally {
    rede.mockRestore();
  }
});

it.each<[Partial<LeituraSite>, RegExp]>([
  [{ situacao_do_site: "divergente" }, /mostra outro CNPJ/],
  [{ situacao_do_site: null }, /site ainda não foi lido/],
  [{ temCnpj: false }, /empresa não tem CNPJ/],
  [{ situacao_do_site: "varias_unidades" }, /outras unidades/],
  [{ acao_adicional: null }, /confirmação não está disponível/i],
  [{ situacao_do_site: "confirmada" }, /não precisa de confirmação/i],
])("não oferece confirmação para %o", (mudanca, mensagem) => {
  montar({ ...inicial, ...mudanca });
  expect(screen.getByText(mensagem)).toBeVisible();
  expect(screen.queryByRole("button")).toBeNull();
  expect(screen.queryByRole("textbox")).toBeNull();
});

it("recusa trechos alheios, vazios ou sem fonte segura", () => {
  const trechos = [
    { workspace_id: "ws-b" },
    { company_id: "empresa-b" },
    { establishment_id: "unidade-b" },
    { fonte: "https://outraoficina.example/" },
    { fonte: "javascript:void(0)" },
    { fonte: "https://x@oficina.example/" },
    { trecho: " " },
    { evidence_id: " " },
    { lido_em: "" },
  ].map((mudanca) => ({ ...trecho, ...mudanca }));
  montar({ ...inicial, trechos });
  expect(screen.getByText(/Nenhum trecho/)).toBeVisible();
  expect(screen.queryByRole("radio")).toBeNull();
  expect(screen.queryByRole("link")).toBeNull();
  expect(screen.queryByText(trecho.trecho)).toBeNull();
  expect(enviar()).toBeDisabled();
});

const CONFIRMAR = "/api/confirmacoes-de-site";
const DESFAZER = `${CONFIRMAR}/conf-a/desfazer`;
const pessoa = { nome: "Equipe teste", motivo: "Conferência local" };

describe.each([false, true])("desfazer = %s", (desfaz) => {
  it("valida os campos aparados, exige trecho só ao confirmar e não duplica o envio", async () => {
    const { rede, reler } = montar(desfaz ? confirmada : inicial);
    const pendente = pendencia<Response>();
    rede.mockReturnValue(pendente.promise);
    const limite = "🌱".repeat(200);
    const texto = "a".repeat(2000);
    digitar(nome(), limite);
    digitar(motivo(), texto);
    if (!desfaz) {
      expect(enviar()).toBeDisabled();
      fireEvent.click(radio());
    }
    for (const [campo, valor] of [
      [nome(), limite],
      [motivo(), texto],
    ] as const) {
      for (const invalido of ["", "  ", `${valor}x`]) {
        digitar(campo, invalido);
        expect(enviar()).toBeDisabled();
        fireEvent.submit(campo.closest("form") as HTMLFormElement);
        expect(rede).not.toHaveBeenCalled();
      }
      digitar(campo, `  ${valor}  `);
      expect(enviar()).toBeEnabled();
    }
    await userEvent.setup().dblClick(enviar());
    fireEvent.submit(nome().closest("form") as HTMLFormElement);
    expect(pedidos(rede)).toEqual([
      desfaz
        ? [DESFAZER, { nome: limite, motivo: texto }]
        : [
            CONFIRMAR,
            {
              alvo_id: "unidade-a",
              evidence_id: "ev-a",
              nome: limite,
              motivo: texto,
            },
          ],
    ]);
    expect(enviar()).toBeDisabled();
    expect(reler).not.toHaveBeenCalled();
    await act(async () => pendente.resolve(resposta()));
    expect(
      await screen.findByText(/Situação da empresa: (Pronta|Pendente)/),
    ).toHaveFocus();
    expect(reler).toHaveBeenCalledTimes(1);
    expect(nome()).toHaveValue("");
  });
  it("mantém o texto na falha de rede sem repetir dados do erro", async () => {
    const { rede, reler } = montar(desfaz ? confirmada : inicial);
    rede.mockRejectedValue(new Error("marcador privado"));
    preencher();
    fireEvent.click(enviar());
    expect(await screen.findByText(/conexão/)).toHaveFocus();
    expect(screen.queryByText(/marcador privado/)).toBeNull();
    expect(nome()).toHaveValue("  Equipe teste ");
    expect(motivo()).toHaveValue("  Conferência local  ");
    expect(enviar()).toBeEnabled();
    expect(reler).not.toHaveBeenCalled();
  });
  it("mostra a recusa do servidor e mantém o texto, sem reler", async () => {
    const { rede, reler } = montar(desfaz ? confirmada : inicial);
    rede.mockImplementation(async () => recusa(503, "O banco está ocupado."));
    preencher();
    fireEvent.click(enviar());
    expect(await screen.findByText("O banco está ocupado.")).toHaveFocus();
    expect(motivo()).toHaveValue("  Conferência local  ");
    expect(enviar()).toBeEnabled();
    expect(reler).not.toHaveBeenCalled();
  });
  it("gravou mas não releu: não reenvia e pede para atualizar", async () => {
    const { rede, reler } = montar(desfaz ? confirmada : inicial);
    reler.mockRejectedValueOnce(new Error());
    preencher();
    fireEvent.click(enviar());
    expect(
      await screen.findByText(/Não foi possível atualizar a situação/),
    ).toHaveTextContent(desfaz ? /desfeita/ : /registrada/);
    expect(enviar()).toBeDisabled();
    expect(nome()).toHaveValue("");
    expect(screen.queryByLabelText("Motivo anterior")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Atualizar situação" }));
    expect(await screen.findByText(/Situação atualizada/)).toHaveFocus();
    expect(rede).toHaveBeenCalledTimes(1);
    expect(reler).toHaveBeenCalledTimes(2);
  });
});

it("confirma por teclado, mostra o que veio e desfaz com aviso e novos dados", async () => {
  const { rede, reler } = montar();
  const usuario = userEvent.setup();
  await usuario.tab();
  expect(radio()).toHaveFocus();
  await usuario.keyboard(" ");
  await usuario.tab();
  expect(screen.getByRole("link")).toHaveFocus();
  await usuario.tab();
  expect(nome()).toHaveFocus();
  await usuario.keyboard("x");
  await usuario.tab();
  await usuario.keyboard("y");
  await usuario.tab();
  await usuario.keyboard("{Enter}{Enter}");
  expect(
    await screen.findByRole("heading", {
      name: "Site confirmado por Operação A em 24/12/2026",
    }),
  ).toBeVisible();
  expect(pedidos(rede)).toEqual([
    [
      CONFIRMAR,
      { alvo_id: "unidade-a", evidence_id: "ev-a", nome: "x", motivo: "y" },
    ],
  ]);
  expect(screen.getByText(registro.motivo)).toBeVisible();
  expect(screen.getByText(registro.trecho)).toBeVisible();
  expect(screen.queryByText(/CNPJ (foi )?encontrado/i)).toBeNull();
  expect(screen.getByText("Pronta")).toBeVisible();
  expect(screen.getByText(/deixa de estar pronta/)).toBeVisible();
  expect(enviar()).toBeDisabled();
  preencher();
  reler.mockResolvedValue(inicial);
  await usuario.click(enviar());
  expect(await screen.findByText("Pendente")).toBeVisible();
  expect(pedidos(rede)[1]).toEqual([DESFAZER, pessoa]);
  expect(radio()).not.toBeChecked();
  expect(screen.getByRole("status")).toHaveTextContent(/desfeita/);
});

it("com outro impedimento, não deduz prontidão da confirmação", async () => {
  const { reler } = montar();
  reler.mockResolvedValue({
    ...confirmada,
    situacao: "Pendente",
    impedimentos: ["Contato sem aprovação"],
  });
  preencher();
  fireEvent.click(enviar());
  expect(await screen.findByText("Contato sem aprovação")).toBeVisible();
  expect(screen.getByText("Pendente")).toBeVisible();
  expect(screen.queryByText("Pronta")).toBeNull();
});

it.each([
  [409, true],
  [409, false],
  [404, false],
])(
  "%i relê uma vez e só mantém a seleção ainda válida (%s)",
  async (status, valido) => {
    const { rede, reler } = montar();
    rede.mockImplementation(async () => recusa(status, "Recusa sintética."));
    reler.mockResolvedValue({
      ...inicial,
      trechos: [valido ? trecho : { ...trecho, trecho: "Outro texto" }],
    });
    preencher();
    fireEvent.click(enviar());
    expect(await screen.findByText(/Situação atualizada/)).toHaveFocus();
    expect(reler).toHaveBeenCalledTimes(1);
    expect(rede).toHaveBeenCalledTimes(1);
    expect(nome()).toHaveValue("  Equipe teste ");
    expect(motivo()).toHaveValue("  Conferência local  ");
    expect(radio()).toHaveProperty("checked", valido);
    expect(enviar()).toHaveProperty("disabled", !valido);
  },
);

it("409 terminal mantém rascunho separado e foco após remover a ação", async () => {
  const { rede, reler } = montar();
  rede.mockImplementation(async () => recusa(409, "Recusa sintética."));
  reler.mockResolvedValue(confirmada);
  preencher();
  fireEvent.click(enviar());
  expect(await screen.findByText(/já foi confirmado/)).toHaveFocus();
  expect(screen.queryByRole("radio")).toBeNull();
  expect(screen.getByLabelText("Motivo anterior")).toHaveValue(
    "  Conferência local  ",
  );
  expect(screen.getByLabelText("Motivo anterior")).toHaveAttribute("readonly");
  expect(screen.queryByRole("button", { name: "Confirmar site" })).toBeNull();
  expect(enviar()).toBeDisabled();
});

it("falha ao reler um conflito bloqueia nova gravação até atualizar", async () => {
  const { rede, reler } = montar(confirmada);
  rede.mockImplementation(async () => recusa(409, "Recusa sintética."));
  reler.mockRejectedValueOnce(new Error()).mockResolvedValue({
    ...confirmada,
    confirmacao: { ...registro, id: "outra" },
  });
  preencher();
  fireEvent.click(enviar());
  const tentar = await screen.findByRole("button", {
    name: "Atualizar situação",
  });
  expect(enviar()).toBeDisabled();
  fireEvent.click(tentar);
  expect(await screen.findByText(/outra confirmação/)).toHaveFocus();
  expect(screen.getByLabelText("Nome anterior")).toHaveValue("  Equipe teste ");
  expect(screen.getByLabelText("Nome anterior")).toHaveAttribute("readonly");
  expect(enviar()).toBeDisabled();
  expect(rede).toHaveBeenCalledTimes(1);
});

it.each(["workspace_id", "company_id", "establishment_id"] as const)(
  "limpa dados na troca de %s e ignora retorno tardio",
  async (campo) => {
    const { atualizar, rede, reler } = montar();
    const pendente = pendencia<Response>();
    rede.mockReturnValue(pendente.promise);
    preencher();
    fireEvent.click(enviar());
    atualizar({ ...inicial, [campo]: "outro" });
    await act(async () => pendente.resolve(resposta()));
    expect(reler).not.toHaveBeenCalled();
    expect(nome()).toHaveValue("");
    expect(motivo()).toHaveValue("");
    expect(screen.queryByRole("radio")).toBeNull();
    expect(screen.queryByText(registro.motivo)).toBeNull();
  },
);

it("não aceita uma leitura de outro contexto nem revela seus dados", async () => {
  const { reler } = montar();
  reler.mockResolvedValue({ ...confirmada, company_id: "outra" });
  preencher();
  fireEvent.click(enviar());
  expect(
    await screen.findByRole("button", { name: "Atualizar situação" }),
  ).toBeVisible();
  expect(screen.queryByText(registro.motivo)).toBeNull();
});

it("revalida a permissão e não ressuscita uma seleção retirada", () => {
  const { atualizar } = montar();
  preencher();
  atualizar({ ...inicial, acao_adicional: null });
  expect(screen.queryByRole("radio")).toBeNull();
  atualizar({ ...inicial });
  expect(radio()).not.toBeChecked();
  expect(enviar()).toBeDisabled();
  expect(motivo()).toHaveValue("  Conferência local  ");
});

it("só envia a evidência escolhida e não persiste o rascunho", async () => {
  const url = window.location.href;
  const salvar = vi.spyOn(Storage.prototype, "setItem");
  const log = vi.spyOn(console, "log");
  try {
    const { rede } = montar({
      ...inicial,
      enderecoProtegido: false,
      trechos: [
        trecho,
        {
          ...trecho,
          evidence_id: "ev-b",
          trecho: "Segunda leitura",
          fonte: "https://www.oficina.example/loja",
        },
      ],
    });
    expect(screen.queryByText(/residencial/)).toBeNull();
    fireEvent.click(screen.getByRole("radio", { name: "Segunda leitura" }));
    digitar(nome(), "Equipe teste");
    digitar(motivo(), "Motivo sintético");
    fireEvent.click(enviar());
    await screen.findByText("Pronta");
    expect(pedidos(rede)).toEqual([
      [
        CONFIRMAR,
        {
          alvo_id: "unidade-a",
          evidence_id: "ev-b",
          nome: "Equipe teste",
          motivo: "Motivo sintético",
        },
      ],
    ]);
    expect(window.location.href).toBe(url);
    expect(salvar).not.toHaveBeenCalled();
    expect(log).not.toHaveBeenCalled();
  } finally {
    salvar.mockRestore();
    log.mockRestore();
  }
});

it("409 com permissão revogada anuncia o motivo e preserva o texto sem novo envio", async () => {
  const { rede, reler } = montar();
  rede.mockImplementation(async () => recusa(409, "Recusa sintética."));
  const nova = pendencia<LeituraSite>();
  reler.mockReturnValue(nova.promise);
  preencher();
  fireEvent.click(enviar());
  await screen.findByText(/A situação mudou/);
  expect(enviar()).toBeDisabled();
  await act(async () =>
    nova.resolve({
      ...inicial,
      acao_adicional: null,
      situacao_do_site: "divergente",
    }),
  );
  expect(screen.getByRole("status")).toHaveFocus();
  expect(screen.getByRole("status")).toHaveTextContent(/mostra outro CNPJ/);
  expect(screen.getAllByText(/mostra outro CNPJ/)).toHaveLength(1);
  expect(screen.getByLabelText("Nome anterior")).toHaveValue("  Equipe teste ");
  expect(screen.queryByRole("button")).toBeNull();
  expect(rede).toHaveBeenCalledTimes(1);
});

it("não aceita evidência sem unidade identificada nem um id ambíguo", () => {
  const { atualizar } = montar({
    ...inicial,
    establishment_id: "",
    trechos: [{ ...trecho, establishment_id: "" }],
  });
  expect(screen.queryByRole("radio")).toBeNull();
  atualizar({
    ...inicial,
    trechos: [trecho, { ...trecho, trecho: "Trecho diferente" }],
  });
  expect(screen.queryByRole("radio")).toBeNull();
});

it("ignora uma resposta anterior após nova leitura da mesma unidade", async () => {
  const { rede, atualizar } = montar();
  const anterior = pendencia<Response>();
  rede.mockReturnValue(anterior.promise);
  preencher();
  fireEvent.click(enviar());
  atualizar({
    ...inicial,
    acao_adicional: null,
    situacao_do_site: "varias_unidades",
  });
  await act(async () => anterior.resolve(resposta()));
  expect(screen.queryByText("Pronta")).toBeNull();
  expect(screen.getByRole("status")).toHaveTextContent(/outras unidades/);
});

it.each([false, true])(
  "duplo clique com falha imediata não repete o pedido (desfazer = %s)",
  async (desfaz) => {
    const { rede } = montar(desfaz ? confirmada : inicial);
    rede.mockRejectedValue(new Error());
    preencher();
    await userEvent.setup().dblClick(enviar());
    expect(rede).toHaveBeenCalledTimes(1);
    expect(enviar()).toBeEnabled();
    await userEvent.setup().click(enviar());
    expect(rede).toHaveBeenCalledTimes(2);
  },
);

it("só oferece com acao_adicional confirmar_site", () => {
  const { atualizar } = montar({ ...inicial, acao_adicional: null });
  expect(screen.queryByRole("button")).toBeNull();
  atualizar({ ...inicial });
  expect(screen.getByRole("button", { name: "Confirmar site" })).toBeVisible();
});

it("confirmação encerrada por leitura posterior deixa confirmar de novo", () => {
  const { atualizar, rede } = montar(confirmada);
  atualizar({ ...inicial });
  expect(screen.getByRole("status")).toHaveTextContent(/deixou de valer/);
  expect(screen.queryByText(registro.motivo)).toBeNull();
  expect(radio()).not.toBeChecked();
  expect(rede).not.toHaveBeenCalled();
});
