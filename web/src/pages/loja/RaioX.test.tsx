import { render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { expect, it, vi } from "vitest";
import { type AvaliacaoDimensao, api, type Loja } from "../../api";
import LojaPage from "../Loja";
import { RaioX } from "./RaioX";

const naoAvaliada: AvaliacaoDimensao = {
  estado: "nao_avaliada",
  motivo: null,
  evidencias: [],
};
const loja: Loja = {
  id: "L7",
  url_bruta: "https://exemplo.test/catalogo",
  url_limpa: null,
  url_final: null,
  dominio: "exemplo.test",
  status: "parcial",
  motivo_status: null,
  status_coleta: null,
  decisao_guardrail: null,
  coletado_em: "2026-01-01T10:00:00Z",
  fonte: "https://exemplo.test/catalogo",
  tem_markdown: false,
  contatos: null,
  dimensoes: {
    comercial: {
      estado: "liberada",
      motivo: null,
      evidencias: [
        {
          trecho: "Frete grátis acima de R$ 199 para todo o Brasil",
          tipo: "observado",
        },
      ],
    },
    cs: naoAvaliada,
    suporte: naoAvaliada,
    risco: naoAvaliada,
  },
  dimensoes_liberadas: 1,
  alertas: [],
  pendencias: [],
  hil: false,
  tipo_negocio: "ecommerce",
  potencial: null,
  potencial_justificativa: null,
  segmento: "Moda feminina",
  porte: "pequeno",
  segmento_porte_justificativa: "Catálogo enxuto com loja única.",
  segmento_porte_trecho: "Coleção outono com 48 peças",
  fit: null,
  rodada: null,
  posicao: null,
};

it("identifica o lead atual no breadcrumb e oferece o retorno à fila", async () => {
  const carregar = vi.spyOn(api, "loja").mockResolvedValue(loja);
  try {
    render(
      <MemoryRouter initialEntries={["/lojas/L7"]}>
        <Routes>
          <Route path="/lojas/:id" element={<LojaPage />} />
        </Routes>
      </MemoryRouter>,
    );

    await screen.findByRole("heading", { name: "exemplo.test", level: 1 });
    const crumb = screen.getByRole("navigation", { name: "Localização" });
    expect(within(crumb).getByRole("link", { name: "Fila" })).toHaveAttribute(
      "href",
      "/",
    );
    expect(within(crumb).getByText("Raio-X · L7")).toHaveAttribute(
      "aria-current",
      "page",
    );
  } finally {
    carregar.mockRestore();
  }
});

it("mostra Segmento, Porte e Tipo de negócio com as evidências citadas em monospace", () => {
  render(
    <MemoryRouter>
      <RaioX loja={loja} />
    </MemoryRouter>,
  );

  expect(screen.getByText("Moda feminina")).toBeVisible();
  expect(screen.getByText("Pequeno")).toBeVisible();
  expect(screen.getByText("E-commerce")).toBeVisible();

  // biome-ignore lint/style/noNonNullAssertion: asserção de teste: valor nulo falha o teste
  const dimensao = screen
    .getByRole("heading", { name: "Comercial" })
    .closest<HTMLElement>("article")!;
  const trecho = within(dimensao).getByText(
    /Frete grátis acima de R\$ 199 para todo o Brasil/,
  );
  expect(trecho).toBeVisible();
  expect(trecho.closest(".mono")).not.toBeNull();
  const trechoSegmento = screen.getByText(/Coleção outono com 48 peças/);
  expect(trechoSegmento.closest(".mono")).not.toBeNull();
});

it("sem contato para mostrar, avisa que contato bloqueado não aparece", () => {
  render(
    <MemoryRouter>
      <RaioX loja={{ ...loja, contatos: { telefones: [], emails: [] } }} />
    </MemoryRouter>,
  );

  expect(
    screen.getByText(
      "Nenhum telefone ou e-mail para mostrar. Contato bloqueado não aparece aqui.",
    ),
  ).toBeVisible();
});
