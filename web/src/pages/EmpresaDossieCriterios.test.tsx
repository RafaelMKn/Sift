// A conta e o resultado por critério na página da empresa (issue 589), com registros sintéticos.
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Analise, Dossie, EvidenciaDoDossie } from "../empresas/dossie";
import { TEXTO_BLOQUEADO, TEXTO_RESTRITO } from "../empresas/rotulos";
import { DOSSIE_VAZIO, detalhe, json, servir } from "../test/empresas";
import {
  LINHAS_DO_CONTRATO,
  ROTULO_DA_SITUACAO,
  situacoesDaLinha,
} from "../test/notaPorCriterio";
import { renderComRota, screen, within } from "../test/render";
import Empresa from "./Empresa";

afterEach(() => vi.unstubAllGlobals());

const QUANDO = "2026-12-20T10:00:00+00:00";

const prova = (
  n: number,
  mudancas: Partial<EvidenciaDoDossie> = {},
): EvidenciaDoDossie => ({
  evidence_id: `criterio-${n}`,
  trecho: `Trecho do critério ${n}`,
  endereco: `https://empresa.example/pagina-${n}`,
  coletada_em: QUANDO,
  restrita: false,
  sustenta: true,
  substituida: false,
  contato_bloqueado: false,
  ...mudancas,
});

const criterios = (situacoes: readonly string[]) =>
  situacoes.map((situacao, i) => ({
    posicao: i + 1,
    criterio: `Critério sintético ${i + 1}`,
    situacao,
    evidencia: situacao === "sem_informacao" ? null : prova(i + 1),
  }));

const analise = (mudancas: Partial<Analise>): Analise => ({
  oportunidade_id: "op-1",
  criada_em: QUANDO,
  estado: "pendente",
  motivos: [],
  fit_estado: "pontuado",
  fit_nota: null,
  fit_evidencias: [],
  fit_criterios: [],
  condicoes: [],
  contraindicacoes: [],
  briefing: {
    versao: 1,
    criado_em: QUANDO,
    fatos: [],
    hipoteses: [],
    perguntas: [],
    edicoes: [],
  },
  ...mudancas,
});

const dossie = (...analises: Analise[]): Dossie => ({
  ...DOSSIE_VAZIO,
  ofertas: analises.map((a, i) => ({
    oferta_id: `oferta-${i + 1}`,
    nome: `Oferta ${i + 1}`,
    establishment_id: null,
    analises: [{ ...a, oportunidade_id: `op-${i + 1}` }],
  })),
});

async function abrir(resposta: Dossie) {
  servir(
    () => json(detalhe("a", "Exemplo")),
    () => json(resposta),
  );
  const tela = renderComRota(<Empresa />, {
    rota: "/empresas/a",
    caminho: "/empresas/:id",
  });
  const secao = within(
    await screen.findByRole("region", { name: "Oportunidades e briefing" }),
  );
  const oferta = (n: number) =>
    within(
      secao
        .getByRole("heading", { level: 3, name: `Oferta ${n} · Empresa` })
        .closest("li") as HTMLElement,
    );
  const resultados = (n: number) =>
    within(
      oferta(n).getByRole("list", {
        name: `Resultado por critério de Oferta ${n} · Empresa`,
      }),
    ).getAllByRole("listitem");
  return { ...tela, oferta, resultados };
}

const AVISO =
  "Nota calculada com os critérios antigos. Analise de novo para atualizar.";

describe("nota por critério na página da empresa (issue 589)", () => {
  it.each(LINHAS_DO_CONTRATO)("$caso", async (linha) => {
    const situacoes = situacoesDaLinha(linha);
    const tela = await abrir(
      dossie(
        analise({
          fit_estado: linha.estado,
          fit_nota: linha.nota,
          fit_criterios: criterios(situacoes),
        }),
      ),
    );
    const rotulo = linha.estado === "sem_dados" ? "Sem dados" : "Pontuado";
    expect(
      tela.oferta(1).getByText(`${rotulo} · ${linha.conta}`),
    ).toBeInTheDocument();
    const itens = tela.resultados(1);
    expect(itens).toHaveLength(situacoes.length);
    for (const [i, situacao] of situacoes.entries()) {
      const item = within(itens[i] as HTMLElement);
      expect(item.getByText(`Critério sintético ${i + 1}`)).toBeInTheDocument();
      expect(item.getByText(ROTULO_DA_SITUACAO[situacao])).toBeInTheDocument();
      expect(item.queryAllByRole("link")).toHaveLength(
        situacao === "sem_informacao" ? 0 : 1,
      );
    }
    expect(screen.queryByText(AVISO)).not.toBeInTheDocument();
  });

  it("separa a nota 0 da oferta proibida", async () => {
    const zero = LINHAS_DO_CONTRATO[3];
    const tela = await abrir(
      dossie(
        analise({
          fit_nota: 0,
          fit_criterios: criterios(situacoesDaLinha(zero)),
        }),
        analise({ fit_estado: "proibido", fit_nota: 0 }),
      ),
    );
    expect(
      tela.oferta(1).getByText(`Pontuado · ${zero.conta}`),
    ).toBeInTheDocument();
    expect(
      tela.oferta(2).getByText("Proibido · nota 0 de 10"),
    ).toBeInTheDocument();
    expect(
      tela.oferta(2).queryByRole("list", { name: /Resultado por critério/ }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(AVISO)).not.toBeInTheDocument();
  });

  it("abre a análise antiga com a frase dos critérios antigos", async () => {
    const tela = await abrir(
      dossie(analise({ fit_nota: 7, fit_evidencias: [prova(9)] })),
    );
    const oferta = tela.oferta(1);
    expect(oferta.getByText("Pontuado · nota 7 de 10")).toBeInTheDocument();
    expect(oferta.getByText(AVISO)).toBeInTheDocument();
    expect(oferta.getByText("Trecho do critério 9")).toBeInTheDocument();
    expect(
      oferta.queryByRole("list", { name: /Resultado por critério/ }),
    ).not.toBeInTheDocument();
  });

  it("mostra o texto do site como texto, junto do critério certo", async () => {
    const marcado =
      '<img src="https://imagem.example/x.png"> [ver](https://link.example)';
    const [primeiro, segundo, terceiro] = criterios([
      "atende",
      "nao_atende",
      "atende",
    ]);
    const tela = await abrir(
      dossie(
        analise({
          fit_nota: 7,
          fit_criterios: [
            { ...primeiro, evidencia: prova(1, { trecho: marcado }) },
            {
              ...segundo,
              evidencia: prova(2, { endereco: "javascript:alert(1)" }),
            },
            terceiro,
          ],
        }),
      ),
    );
    const [um, dois, tres] = tela.resultados(1).map((item) => within(item));
    expect(um.getByText(marcado)).toBeInTheDocument();
    expect(dois.getByText("javascript:alert(1)")).toBeInTheDocument();
    expect(dois.queryByRole("link")).not.toBeInTheDocument();
    expect(tres.getByText("Trecho do critério 3")).toBeInTheDocument();
    expect(tres.getByRole("link")).toHaveAttribute(
      "href",
      "https://empresa.example/pagina-3",
    );
    expect(tela.container.querySelector("img")).toBeNull();
    expect(
      tela.container.querySelector('a[href^="https://link.example"]'),
    ).toBeNull();
  });

  it("na prova restrita ou bloqueada do critério, diz só isso", async () => {
    const [primeiro, segundo] = criterios(["atende", "atende"]);
    const tela = await abrir(
      dossie(
        analise({
          fit_nota: 10,
          fit_criterios: [
            {
              ...primeiro,
              evidencia: prova(1, {
                restrita: true,
                trecho: null,
                endereco: null,
              }),
            },
            {
              ...segundo,
              evidencia: prova(2, { contato_bloqueado: true, trecho: null }),
            },
          ],
        }),
      ),
    );
    const [um, dois] = tela.resultados(1).map((item) => within(item));
    expect(um.getByText(TEXTO_RESTRITO)).toBeInTheDocument();
    expect(um.queryByRole("link")).not.toBeInTheDocument();
    expect(dois.getByText(TEXTO_BLOQUEADO)).toBeInTheDocument();
    expect(screen.queryByText(/Trecho do critério/)).not.toBeInTheDocument();
  });
});
