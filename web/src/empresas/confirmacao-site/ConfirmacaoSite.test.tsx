import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StrictMode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ConfirmacaoSite } from "./ConfirmacaoSite";
import type { SituacaoDoSite } from "./fonte";

// Dados sintéticos no formato do `GET` da issue 502.
const trecho = {
  evidence_id: "ev-a",
  trecho: "Oficina Exemplo em Vila Teste",
  url: "https://oficina.example/sobre",
  lido_em: "2026-12-23T00:00:00Z",
};
const inicial: SituacaoDoSite = {
  alvo_id: "unidade-a",
  dominio: "oficina.example",
  pode_confirmar: true,
  impedimento: null,
  confirmacao: null,
  trechos: [trecho],
  trechos_total: 1,
};
const gravada = {
  id: "conf-a",
  alvo_id: "unidade-a",
  dominio: "oficina.example",
  evidence_id: "ev-a",
  confirmado_por: "Operação A",
  motivo: "Nome e cidade coincidem",
  em: "2026-12-24T00:00:00Z",
  desfeita_em: null,
  desfeita_por: null,
};
const registro = { ...gravada, trecho: trecho.trecho, vence_em: null };
const confirmada: SituacaoDoSite = {
  ...inicial,
  pode_confirmar: false,
  impedimento: "confirmacao_ja_existe",
  confirmacao: registro,
};
const bloqueada = (impedimento: string | null): SituacaoDoSite => ({
  ...inicial,
  pode_confirmar: false,
  impedimento,
});
const cadastro = {
  nome: "Oficina Exemplo",
  municipio: "Vila Teste",
  uf: "SP",
  enderecoProtegido: true,
};

const CONFIRMAR = "/api/confirmacoes-de-site";
const LER = `${CONFIRMAR}?alvo_id=unidade-a`;
const DESFAZER = `${CONFIRMAR}/conf-a/desfazer`;
const pessoa = { nome: "Equipe teste", motivo: "Conferência local" };

const json = (corpo: unknown, status = 200) =>
  new Response(JSON.stringify(corpo), { status });
const recusa = (status: number, mensagem = "Recusa sintética.") =>
  json({ detail: { codigo: "sintetico", mensagem } }, status);

const nome = () => screen.getByRole("textbox", { name: "Seu nome" });
const motivo = () => screen.getByRole("textbox", { name: "Motivo" });
const radio = () => screen.getByRole("radio");
const enviar = () =>
  screen.getByRole("button", { name: /Confirmar site|Desfazer confirmação/ });
const tentar = () => screen.findByRole("button", { name: "Tentar de novo" });
const digitar = (campo: HTMLElement, value: string) =>
  fireEvent.change(campo, { target: { value } });

function pendencia<T>() {
  let resolve!: (valor: T) => void;
  const promise = new Promise<T>((resolver) => {
    resolve = resolver;
  });
  return { resolve, promise };
}

/** Um servidor falso: `GET` devolve a situação; `POST` grava e a muda. */
function servidor(situacao: SituacaoDoSite) {
  const estado = {
    situacao,
    escrita: async () => {
      estado.situacao = estado.situacao.confirmacao ? inicial : confirmada;
      return json(gravada);
    },
    leitura: async () => json(estado.situacao),
  };
  const rede = vi
    .fn<typeof fetch>()
    .mockImplementation((_, envio) =>
      envio?.method === "POST" ? estado.escrita() : estado.leitura(),
    );
  vi.stubGlobal("fetch", rede);
  const escritas = () =>
    rede.mock.calls
      .filter(([, envio]) => envio?.method === "POST")
      .map(([rota, envio]) => [rota, JSON.parse(String(envio?.body))]);
  const leituras = () =>
    rede.mock.calls.filter(([, envio]) => envio?.method !== "POST").length;
  return { estado, rede, escritas, leituras };
}

afterEach(() => vi.unstubAllGlobals());

async function montar(
  situacao: SituacaoDoSite = inicial,
  pendencias?: string[],
  gates: { identidadeNosGates?: string[]; leitura?: boolean | null } = {},
) {
  const falso = servidor(situacao);
  const aoMudar = vi.fn();
  const tela = (alvoId: string) => (
    <ConfirmacaoSite
      alvoId={alvoId}
      cadastro={cadastro}
      pendencias={pendencias}
      {...gates}
      aoMudar={aoMudar}
    />
  );
  const { rerender } = render(tela("unidade-a"));
  await act(async () => {});
  return {
    ...falso,
    aoMudar,
    trocar: (alvoId: string) => rerender(tela(alvoId)),
  };
}

function preencher() {
  const opcao = screen.queryByRole("radio");
  if (opcao) fireEvent.click(opcao);
  digitar(nome(), "  Equipe teste ");
  digitar(motivo(), "  Conferência local  ");
}

it("compara o cadastro com o que foi lido, sem abrir o site", async () => {
  const { rede } = await montar();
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
  expect(link).toHaveAttribute("href", trecho.url);
  expect(link).toHaveAttribute("rel", expect.stringContaining("noreferrer"));
  expect(rede.mock.calls.map(([rota]) => rota)).toEqual([LER]);
});

it("endereço que não é da web não vira link e o corte é avisado", async () => {
  await montar({
    ...inicial,
    trechos: [{ ...trecho, url: "javascript:void(0)" }],
    trechos_total: 21,
  });
  expect(screen.queryByRole("link")).toBeNull();
  expect(screen.getByText(/1 mais recentes de 21/)).toBeVisible();
});

it.each<[string | null, RegExp]>([
  ["site_com_cnpj", /mostra um CNPJ/],
  ["site_nao_lido", /ainda não foi lido/],
  ["empresa_sem_cnpj", /não tem CNPJ/],
  ["cnpj_corrigido", /corrigiu o CNPJ/],
  ["leitura_vencida", /venceu/],
  ["sem_trecho", /Não há trecho/],
  ["codigo_novo", /não está disponível agora/],
  [null, /não está disponível agora/],
])("não oferece confirmação com impedimento %s", async (codigo, mensagem) => {
  await montar(bloqueada(codigo));
  expect(screen.getByRole("status")).toHaveTextContent(mensagem);
  expect(screen.queryByRole("button")).toBeNull();
  expect(screen.queryByRole("textbox")).toBeNull();
});

it("decide o botão só por pode_confirmar", async () => {
  await montar({ ...inicial, impedimento: "codigo_novo" });
  expect(screen.getByRole("button", { name: "Confirmar site" })).toBeVisible();
});

it("falha da leitura fica no bloco e permite tentar de novo", async () => {
  const falso = servidor(inicial);
  falso.estado.leitura = async () => recusa(503, "O banco está ocupado.");
  render(
    <StrictMode>
      <ConfirmacaoSite
        alvoId="unidade-a"
        cadastro={cadastro}
        aoMudar={vi.fn()}
      />
    </StrictMode>,
  );
  expect(await screen.findByRole("alert")).toHaveTextContent(/ocupado/);
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(document.body).toHaveFocus();
  falso.estado.leitura = async () => json(inicial);
  fireEvent.click(await tentar());
  expect(await screen.findByRole("radio")).toBeVisible();
  expect(screen.queryByRole("alert")).toBeNull();
});

it.each([
  ["outra unidade", { ...inicial, alvo_id: "unidade-b" }],
  ["formato torto", { alvo_id: "unidade-a" }],
])("não aceita leitura de %s", async (_, corpo) => {
  await montar(corpo as SituacaoDoSite);
  expect(screen.getByRole("alert")).toHaveTextContent(/formato inesperado/);
  expect(screen.queryByRole("radio")).toBeNull();
});

describe.each([false, true])("desfazer = %s", (desfaz) => {
  const comeco = desfaz ? confirmada : inicial;

  it("valida os campos aparados, exige trecho só ao confirmar e não duplica o envio", async () => {
    const { estado, escritas, leituras, aoMudar } = await montar(comeco);
    const pendente = pendencia<Response>();
    estado.escrita = () => pendente.promise;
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
        expect(escritas()).toEqual([]);
      }
      digitar(campo, `  ${valor}  `);
      expect(enviar()).toBeEnabled();
    }
    await userEvent.setup().dblClick(enviar());
    fireEvent.submit(nome().closest("form") as HTMLFormElement);
    expect(escritas()).toEqual([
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
    expect(aoMudar).not.toHaveBeenCalled();
    estado.situacao = desfaz ? inicial : confirmada;
    await act(async () => pendente.resolve(json(gravada)));
    const recado = await screen.findByText(
      /^Confirmação (registrada|desfeita)\.$/,
    );
    await waitFor(() => expect(recado).toHaveFocus());
    expect(leituras()).toBe(2);
    expect(aoMudar).toHaveBeenCalledTimes(1);
    expect(nome()).toHaveValue("");
  });

  it("mantém o texto na falha de rede sem repetir dados do erro", async () => {
    const { estado, leituras, aoMudar } = await montar(comeco);
    estado.escrita = async () => {
      throw new Error("marcador privado");
    };
    preencher();
    fireEvent.click(enviar());
    const recado = await screen.findByText(/conexão/);
    await waitFor(() => expect(recado).toHaveFocus());
    expect(screen.queryByText(/marcador privado/)).toBeNull();
    expect(nome()).toHaveValue("  Equipe teste ");
    expect(motivo()).toHaveValue("  Conferência local  ");
    expect(enviar()).toBeEnabled();
    expect(leituras()).toBe(1);
    expect(aoMudar).not.toHaveBeenCalled();
  });

  it("mostra a recusa do servidor e mantém o texto, sem reler", async () => {
    const { estado, leituras } = await montar(comeco);
    estado.escrita = async () => recusa(503, "O banco está ocupado.");
    preencher();
    fireEvent.click(enviar());
    const recado = await screen.findByText("O banco está ocupado.");
    await waitFor(() => expect(recado).toHaveFocus());
    expect(motivo()).toHaveValue("  Conferência local  ");
    expect(enviar()).toBeEnabled();
    expect(leituras()).toBe(1);
  });

  it("gravou mas não releu: não reenvia e pede para tentar de novo", async () => {
    const { estado, escritas } = await montar(comeco);
    estado.leitura = async () => recusa(500);
    preencher();
    fireEvent.click(enviar());
    expect(
      await screen.findByText(/Não foi possível atualizar a situação/),
    ).toHaveTextContent(desfaz ? /desfeita/ : /registrada/);
    expect(enviar()).toBeDisabled();
    expect(nome()).toHaveValue("");
    expect(screen.queryByLabelText("Motivo anterior")).toBeNull();
    estado.leitura = async () => json(estado.situacao);
    fireEvent.click(await tentar());
    const recado = await screen.findByText(/Situação atualizada/);
    await waitFor(() => expect(recado).toHaveFocus());
    expect(escritas()).toHaveLength(1);
  });

  it("duplo clique com falha imediata não repete o pedido", async () => {
    const { estado, escritas } = await montar(comeco);
    estado.escrita = async () => recusa(503);
    preencher();
    await userEvent.setup().dblClick(enviar());
    expect(escritas()).toHaveLength(1);
    await userEvent.setup().click(enviar());
    expect(escritas()).toHaveLength(2);
  });
});

it("confirma e desfaz por teclado, mostrando o que o servidor devolve", async () => {
  const { escritas } = await montar();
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
  expect(escritas()).toEqual([
    [
      CONFIRMAR,
      { alvo_id: "unidade-a", evidence_id: "ev-a", nome: "x", motivo: "y" },
    ],
  ]);
  expect(screen.getByText(registro.motivo)).toBeVisible();
  expect(screen.getByText(registro.trecho)).toBeVisible();
  expect(screen.queryByText(/CNPJ (foi )?encontrado/i)).toBeNull();
  expect(screen.getByText(/deixa de estar pronta/)).toBeVisible();
  preencher();
  await usuario.click(enviar());
  expect(await screen.findByText("Confirmação desfeita.")).toBeVisible();
  expect(escritas()[1]).toEqual([DESFAZER, pessoa]);
  expect(radio()).not.toBeChecked();
});

it("com outro gate pendente, não diz que está pronto", async () => {
  await montar(inicial, ["Contato sem aprovação"]);
  preencher();
  fireEvent.click(enviar());
  await screen.findByText("Confirmação registrada.");
  expect(screen.getByText("Contato sem aprovação")).toBeVisible();
  expect(screen.queryByText(/está pronta?\.|Lead pronto/i)).toBeNull();
});

it.each([
  [409, true],
  [409, false],
  [404, false],
])(
  "%i relê uma vez e só mantém a seleção ainda válida (%s)",
  async (status, valido) => {
    const { estado, escritas, leituras, aoMudar } = await montar();
    estado.escrita = async () => {
      estado.situacao = {
        ...inicial,
        trechos: [valido ? trecho : { ...trecho, trecho: "Outro texto" }],
      };
      return recusa(status);
    };
    preencher();
    fireEvent.click(enviar());
    const recado = await screen.findByText(/Situação atualizada/);
    await waitFor(() => expect(recado).toHaveFocus());
    expect(leituras()).toBe(2);
    expect(escritas()).toHaveLength(1);
    expect(aoMudar).toHaveBeenCalledTimes(1);
    expect(nome()).toHaveValue("  Equipe teste ");
    expect(motivo()).toHaveValue("  Conferência local  ");
    expect(radio()).toHaveProperty("checked", valido);
    expect(enviar()).toHaveProperty("disabled", !valido);
  },
);

const DEFASADO = /gates acima ainda não refletem esta situação do site/;

it.each<[boolean | null, RegExp, RegExp]>([
  [true, /pode levar até 30 segundos: recarregue a página/, /for ligada/],
  [false, /só mudam depois que a leitura de sites for ligada/, /ecarregue|30/],
  [null, /ligada, .+ até 30 segundos; com ela desligada/, /ecarregue/],
])(
  "gates atrasados com a leitura de sites em %s: diz quando mudam",
  async (leitura, diz, naoDiz) => {
    await montar(confirmada, [], { identidadeNosGates: ["falhou"], leitura });
    const aviso = screen.getByText(DEFASADO);
    expect(aviso).toHaveTextContent(diz);
    expect(aviso).not.toHaveTextContent(naoDiz);
  },
);

it.each<[string, string, boolean]>([
  ["leitura_vencida", "passou", true],
  ["sem_trecho", "passou", true],
  ["site_com_cnpj", "passou", false],
  ["cnpj_corrigido", "passou", false],
  ["site_nao_lido", "passou", false],
  ["leitura_vencida", "falhou", false],
])(
  "sem confirmação vigente, %s e gate de identidade '%s': avisa o atraso? %s",
  async (impedimento, resultado, avisa) => {
    await montar(bloqueada(impedimento), [], {
      identidadeNosGates: [resultado],
    });
    expect(screen.queryByText(DEFASADO) !== null).toBe(avisa);
  },
);

it.each<[SituacaoDoSite, RegExp]>([
  [confirmada, /já foi confirmado/],
  [bloqueada("site_com_cnpj"), /mostra um CNPJ/],
])(
  "409 que retira a ação explica a mudança e guarda o texto",
  async (depois, mensagem) => {
    const { estado } = await montar();
    estado.escrita = async () => {
      estado.situacao = depois;
      return recusa(409);
    };
    preencher();
    fireEvent.click(enviar());
    const recado = await screen.findByText(/Situação atualizada/);
    await waitFor(() => expect(recado).toHaveFocus());
    expect(screen.getByRole("status")).toHaveTextContent(mensagem);
    expect(screen.queryByRole("radio")).toBeNull();
    expect(screen.getByLabelText("Motivo anterior")).toHaveValue(
      "  Conferência local  ",
    );
    expect(screen.getByLabelText("Motivo anterior")).toHaveAttribute(
      "readonly",
    );
  },
);

it("recusa que a releitura não explica mostra o motivo do servidor", async () => {
  const { estado } = await montar();
  estado.escrita = async () =>
    recusa(409, "Este site não permite confirmação.");
  preencher();
  fireEvent.click(enviar());
  expect(await screen.findByText(/Situação atualizada/)).toHaveTextContent(
    "Este site não permite confirmação. Situação atualizada. Confira os dados antes de tentar novamente.",
  );
  expect(motivo()).toHaveValue("  Conferência local  ");
  expect(radio()).toBeChecked();
  expect(enviar()).toBeEnabled();
});

it("falha ao reler um conflito bloqueia nova gravação até tentar de novo", async () => {
  const { estado, escritas } = await montar(confirmada);
  estado.escrita = async () => recusa(409);
  estado.leitura = async () => recusa(503);
  preencher();
  fireEvent.click(enviar());
  const botao = await tentar();
  expect(enviar()).toBeDisabled();
  estado.leitura = async () =>
    json({ ...confirmada, confirmacao: { ...registro, id: "outra" } });
  fireEvent.click(botao);
  const recado = await screen.findByText(/outra confirmação/);
  await waitFor(() => expect(recado).toHaveFocus());
  expect(screen.getByLabelText("Nome anterior")).toHaveValue("  Equipe teste ");
  expect(enviar()).toBeDisabled();
  expect(escritas()).toHaveLength(1);
});

it("confirmação encerrada por leitura posterior deixa confirmar de novo", async () => {
  const { estado } = await montar(confirmada);
  estado.escrita = async () => {
    estado.situacao = inicial;
    return recusa(404);
  };
  preencher();
  fireEvent.click(enviar());
  const recado = await screen.findByText(/deixou de valer/);
  await waitFor(() => expect(recado).toHaveFocus());
  expect(screen.queryByText(registro.motivo)).toBeNull();
  expect(radio()).not.toBeChecked();
  expect(motivo()).toHaveValue("");
});

it("trocar de unidade limpa o texto e ignora a resposta tardia", async () => {
  const { estado, trocar, aoMudar } = await montar();
  const pendente = pendencia<Response>();
  estado.escrita = () => pendente.promise;
  preencher();
  fireEvent.click(enviar());
  estado.situacao = { ...inicial, alvo_id: "unidade-b" };
  trocar("unidade-b");
  await act(async () => pendente.resolve(json(gravada)));
  expect(nome()).toHaveValue("");
  expect(motivo()).toHaveValue("");
  expect(radio()).not.toBeChecked();
  expect(screen.queryByText(/Confirmação registrada/)).toBeNull();
  expect(aoMudar).not.toHaveBeenCalled();
});

it("só envia o trecho escolhido e não guarda o rascunho no navegador", async () => {
  const url = window.location.href;
  const salvar = vi.spyOn(Storage.prototype, "setItem");
  const log = vi.spyOn(console, "log");
  try {
    const { escritas } = await montar({
      ...inicial,
      trechos: [
        trecho,
        { ...trecho, evidence_id: "ev-b", trecho: "Segunda leitura" },
      ],
      trechos_total: 2,
    });
    fireEvent.click(screen.getByRole("radio", { name: "Segunda leitura" }));
    digitar(nome(), "Equipe teste");
    digitar(motivo(), "Motivo sintético");
    fireEvent.click(enviar());
    await screen.findByText("Confirmação registrada.");
    expect(escritas()[0][1]).toMatchObject({ evidence_id: "ev-b" });
    expect(window.location.href).toBe(url);
    expect(salvar).not.toHaveBeenCalled();
    expect(log).not.toHaveBeenCalled();
  } finally {
    salvar.mockRestore();
    log.mockRestore();
  }
});
