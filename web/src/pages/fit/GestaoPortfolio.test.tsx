import { beforeEach, expect, it, vi } from "vitest";
import { api, type Oferta } from "../../api";
import { renderComRota, screen, userEvent } from "../../test/render";
import { GestaoPortfolio } from "./GestaoPortfolio";

vi.mock("../../api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api")>()),
  api: {
    listarPortfolio: vi.fn(),
    criarOferta: vi.fn(),
    arquivarOferta: vi.fn(),
  },
}));

const existente: Oferta = {
  id: "automacao",
  ativo: true,
  ordem: 1,
  nome: "Automação",
  categoria: "Operações",
  descricao: "Automação de processos",
  criterio_3: "Processo manual",
  criterio_7: "Processo recorrente",
  versao_matriz: "1",
};
const nova: Oferta = {
  ...existente,
  id: "video",
  ordem: 2,
  nome: "Vídeo",
  categoria: "",
  descricao: "Vídeo em motion",
  criterio_3: "Marca ativa",
  criterio_7: "Campanha recorrente",
};

beforeEach(() => {
  vi.mocked(api.listarPortfolio).mockReset().mockResolvedValue([existente]);
  vi.mocked(api.criarOferta).mockReset();
  vi.mocked(api.arquivarOferta).mockReset();
});

it("cria uma oferta e avisa o Fit para recarregar", async () => {
  const user = userEvent.setup();
  const aoSalvar = vi.fn();
  vi.mocked(api.criarOferta).mockResolvedValue(nova);
  renderComRota(<GestaoPortfolio aoSalvar={aoSalvar} />);
  await screen.findByRole("heading", { name: "Automação" });
  vi.mocked(api.listarPortfolio).mockResolvedValue([existente, nova]);

  await user.click(screen.getByRole("button", { name: "Nova oferta" }));
  await user.type(screen.getByLabelText("Nome"), "Vídeo");
  await user.type(screen.getByLabelText("Descrição"), "Vídeo em motion");
  await user.type(screen.getByLabelText("Critério 3"), "Marca ativa");
  await user.type(screen.getByLabelText("Critério 7"), "Campanha recorrente");
  await user.click(screen.getByRole("button", { name: "Salvar oferta" }));

  expect(await screen.findByRole("status", { name: "" })).toHaveTextContent(
    "Oferta criada.",
  );
  expect(api.criarOferta).toHaveBeenCalledWith({
    nome: "Vídeo",
    categoria: "",
    descricao: "Vídeo em motion",
    criterio_3: "Marca ativa",
    criterio_7: "Campanha recorrente",
  });
  expect(aoSalvar).toHaveBeenCalledTimes(1);
  expect(await screen.findByRole("heading", { name: "Vídeo" })).toBeVisible();
});

it("arquiva (remove) uma oferta ativa", async () => {
  const user = userEvent.setup();
  const aoSalvar = vi.fn();
  vi.mocked(api.arquivarOferta).mockResolvedValue({
    ...existente,
    ativo: false,
  });
  renderComRota(<GestaoPortfolio aoSalvar={aoSalvar} />);
  await screen.findByRole("heading", { name: "Automação" });
  vi.mocked(api.listarPortfolio).mockResolvedValue([]);

  await user.click(screen.getByRole("button", { name: "Arquivar Automação" }));

  expect(api.arquivarOferta).toHaveBeenCalledWith("automacao");
  expect(await screen.findByText("Oferta arquivada.")).toBeVisible();
  expect(aoSalvar).toHaveBeenCalledTimes(1);
  expect(await screen.findByText("Nenhuma oferta ativa.")).toBeVisible();
  expect(
    screen.queryByRole("heading", { name: "Automação" }),
  ).not.toBeInTheDocument();
});
