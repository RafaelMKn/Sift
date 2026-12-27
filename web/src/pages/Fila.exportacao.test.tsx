// A fila diz que o CSV dela não leva contato e aponta para as listas (issue 332).
import { afterEach, expect, it, vi } from "vitest";
import { json } from "../test/empresas";
import { renderComRota, screen } from "../test/render";
import Fila from "./Fila";

afterEach(() => vi.unstubAllGlobals());

const semAvaliacao = { estado: "nao_avaliada", motivo: null, evidencias: [] };

const loja = {
  id: "loja-1",
  url_bruta: "https://loja.example",
  url_limpa: null,
  url_final: null,
  dominio: "loja.example",
  status: "liberada",
  contatos: null,
  dimensoes: {
    comercial: semAvaliacao,
    cs: semAvaliacao,
    suporte: semAvaliacao,
    risco: semAvaliacao,
  },
  dimensoes_liberadas: 0,
  alertas: [],
  pendencias: [],
  hil: false,
  fit: null,
  rodada: null,
  posicao: 1,
};

it("avisa que o CSV da fila não leva contato", async () => {
  const respostas: Record<string, unknown> = {
    "/api/fila": {
      lojas: [loja],
      resumo: {
        total: 1,
        criterio_fila: "x",
        rodada: null,
        lote: null,
        por_status: {},
        classificacoes: {},
      },
    },
    "/api/status": {},
    "/api/tarefas": [],
    "/api/lotes": { ativo: null, lotes: [] },
  };
  vi.stubGlobal("fetch", async (caminho: string) =>
    json(respostas[new URL(caminho, "http://sift.example").pathname] ?? {}),
  );
  renderComRota(<Fila />);

  expect(
    await screen.findByText(/O CSV da fila não leva contato/),
  ).toBeVisible();
  expect(
    screen.getByRole("link", { name: "exporte uma lista" }),
  ).toHaveAttribute("href", "/listas");
});
