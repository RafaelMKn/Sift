import { afterEach, expect, it, vi } from "vitest";
import { api, type Fila as DadosFila, type Tarefa } from "../api";
import { renderComRota, screen, userEvent } from "../test/render";
import Fila from "./Fila";
import LojaPage from "./Loja";

const CODIGO = "erro_inesperado_no_site";
const TEXTO = "A coleta deste site parou por um erro inesperado.";
const AVISO = "1 de 3 sites acessados falhou por erro inesperado.";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function json(corpo: unknown) {
  return new Response(JSON.stringify(corpo), {
    headers: { "content-type": "application/json" },
  });
}

it("troca o código do motivo por texto em todo o Raio-X", async () => {
  const naoAvaliada = {
    estado: "pendente",
    motivo: CODIGO,
    evidencias: [],
  };
  const loja = {
    id: "2",
    url_bruta: "https://loja.example/",
    url_limpa: null,
    url_final: null,
    dominio: "loja.example",
    status: "falhou",
    motivo_status: CODIGO,
    status_coleta: "inconclusiva",
    decisao_guardrail: null,
    coletado_em: null,
    fonte: null,
    tem_markdown: false,
    contatos: null,
    dimensoes: {
      comercial: naoAvaliada,
      cs: naoAvaliada,
      suporte: naoAvaliada,
      risco: naoAvaliada,
    },
    dimensoes_liberadas: 0,
    alertas: [
      {
        texto: CODIGO,
        origem: "coleta",
        gravidade: "bloqueio",
        fonte: null,
        trecho: null,
      },
    ],
    pendencias: [{ dimensao: "comercial", motivo: CODIGO }],
    hil: true,
    tipo_negocio: null,
    potencial: null,
    potencial_justificativa: null,
    segmento: null,
    porte: null,
    segmento_porte_justificativa: null,
    segmento_porte_trecho: null,
    fit: null,
    rodada: null,
    posicao: null,
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => json(loja)),
  );

  renderComRota(<LojaPage />, { rota: "/lojas/2", caminho: "/lojas/:id" });

  await screen.findByRole("heading", { name: "loja.example", level: 1 });
  expect(screen.getAllByText(TEXTO, { exact: false }).length).toBeGreaterThan(
    1,
  );
  expect(document.body.textContent).not.toContain(CODIGO);
});

it("mantém na tela a contagem do lote que concluiu com aviso, até fechar", async () => {
  const vazia: DadosFila = {
    lojas: [],
    resumo: {
      total: 0,
      com_alerta: 0,
      rodada: null,
      criterio_fila: "",
      por_status: {
        liberada: 0,
        parcial: 0,
        falhou: 0,
        duplicada: 0,
        revisao_humana: 0,
        aguardando_verificacao: 0,
      },
    },
  };
  const rodando: Tarefa = {
    id: "t1",
    tipo: "lote",
    estado: "rodando",
    etapa: "Coletando",
    feitos: 1,
    total: 6,
    criada_em: "2026-01-01T10:00:00Z",
    terminada_em: null,
    erro: null,
  };
  vi.spyOn(api, "fila").mockResolvedValue(vazia);
  vi.spyOn(api, "status").mockRejectedValue(new Error("sem status"));
  vi.spyOn(api, "lotes").mockResolvedValue({ ativo: null, lotes: [] });
  vi.spyOn(api, "tarefas").mockResolvedValue([rodando]);
  vi.spyOn(api, "tarefa").mockResolvedValue({
    ...rodando,
    estado: "concluida",
    etapa: "Concluída",
    feitos: 6,
    aviso: AVISO,
  });
  const user = userEvent.setup();

  renderComRota(<Fila />);

  expect(await screen.findByText(AVISO)).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Fechar" }));
  expect(screen.queryByText(AVISO)).not.toBeInTheDocument();
});
