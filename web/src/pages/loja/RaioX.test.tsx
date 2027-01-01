import { render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import {
  type AvaliacaoDimensao,
  api,
  type FitProduto,
  type Loja,
} from "../../api";
import {
  LINHAS_DO_CONTRATO,
  ROTULO_DA_SITUACAO,
  registroDoFit,
  situacoesDaLinha,
} from "../../test/notaPorCriterio";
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

const AVISO =
  "Nota calculada com os critérios antigos. Analise de novo para atualizar.";

describe("nota por critério na página da loja (issue 589)", () => {
  function abrirFit(fit: FitProduto[]) {
    const tela = render(
      <MemoryRouter>
        <RaioX loja={{ ...loja, fit }} />
      </MemoryRouter>,
    );
    const secao = within(
      screen.getByRole("region", { name: "Fit por produto" }),
    );
    const produto = (nome: string) =>
      within(secao.getByText(nome).closest("li") as HTMLElement);
    const resultados = (nome: string) =>
      within(
        secao.getByRole("list", { name: `Resultado por critério de ${nome}` }),
      ).getAllByRole("listitem");
    return { ...tela, secao, produto, resultados };
  }

  it.each(LINHAS_DO_CONTRATO)("$caso", (linha) => {
    const { secao, resultados } = abrirFit([registroDoFit("Automação", linha)]);
    expect(secao.getByText(linha.conta)).toBeInTheDocument();
    const situacoes = situacoesDaLinha(linha);
    const itens = resultados("Automação");
    expect(itens).toHaveLength(situacoes.length);
    for (const [i, situacao] of situacoes.entries()) {
      const item = within(itens[i] as HTMLElement);
      expect(item.getByText(`Critério sintético ${i + 1}`)).toBeInTheDocument();
      expect(item.getByText(ROTULO_DA_SITUACAO[situacao])).toBeInTheDocument();
      expect(item.queryAllByRole("link")).toHaveLength(
        situacao === "sem_informacao" ? 0 : 1,
      );
    }
    expect(secao.queryByText(AVISO)).not.toBeInTheDocument();
  });

  it("separa a nota 0 do produto proibido", () => {
    const zero = LINHAS_DO_CONTRATO[3];
    const { produto } = abrirFit([
      registroDoFit("Automação", zero),
      {
        produto: "Vídeo",
        estado: "proibido",
        nota: 0,
        criterios: [],
        por_que_nao: "A política proíbe.",
      },
    ]);
    expect(produto("Automação").getByText("Pontuado")).toBeInTheDocument();
    expect(produto("Automação").getByText(zero.conta)).toBeInTheDocument();
    expect(produto("Vídeo").getByText("Não indicado")).toBeInTheDocument();
    expect(
      produto("Vídeo").getByText("A política proíbe."),
    ).toBeInTheDocument();
    expect(produto("Vídeo").queryByText(/ de 10/)).not.toBeInTheDocument();
    expect(produto("Vídeo").queryByRole("list")).not.toBeInTheDocument();
  });

  it("abre o registro antigo com a frase dos critérios antigos", () => {
    const { secao } = abrirFit([
      {
        produto: "Automação",
        estado: "pontuado",
        nota: 7,
        por_que: "Processo manual.",
        evidencias: [
          {
            trecho: "Pedidos por planilha",
            fonte: "https://empresa.example/pedidos",
          },
        ],
      },
    ]);
    expect(secao.getByText(AVISO)).toBeInTheDocument();
    expect(secao.getByText("Processo manual.")).toBeInTheDocument();
    expect(secao.getByText(/Pedidos por planilha/)).toBeInTheDocument();
    expect(
      secao.queryByRole("list", { name: /Resultado por critério/ }),
    ).not.toBeInTheDocument();
  });

  it("mostra o texto do site como texto, junto do critério certo", () => {
    const marcado =
      '<img src="https://imagem.example/x.png"> [ver](https://link.example)';
    const registro = registroDoFit("Automação", LINHAS_DO_CONTRATO[0]);
    const criterios = (registro.criterios ?? []).map((c) => {
      if (c.numero === 1) return { ...c, trecho: marcado };
      if (c.numero === 2) return { ...c, fonte: "javascript:alert(1)" };
      return c;
    });
    const { container, resultados } = abrirFit([{ ...registro, criterios }]);
    const [um, dois, tres] = resultados("Automação").map((li) => within(li));
    expect(um.getByText(`“${marcado}”`)).toBeInTheDocument();
    expect(dois.getByText("javascript:alert(1)")).toBeInTheDocument();
    expect(dois.queryByRole("link")).not.toBeInTheDocument();
    expect(tres.getByText("“Trecho do critério 3”")).toBeInTheDocument();
    expect(tres.getByRole("link")).toHaveAttribute(
      "href",
      "https://empresa.example/pagina-3",
    );
    expect(container.querySelector("img")).toBeNull();
    expect(
      container.querySelector('a[href^="https://link.example"]'),
    ).toBeNull();
    expect(container.querySelector('a[href^="javascript"]')).toBeNull();
  });
});
