// As empresas escolhidas, lidas da prévia inteira (issue 357): páginas, contagem e o que falta.
import { describe, expect, it } from "vitest";
import {
  criarServidorDaInvestigacao,
  empresas,
  PROSPECCAO,
} from "../../test/servidorDaInvestigacao";
import { resposta } from "../../test/servidorDeTarefas";
import { criarFonteHttp } from "../http";
import type { ItemDaPrevia, PaginaDaPrevia } from "../tiposApi";
import { lerBase } from "./empresas";
import { FRASES_DE_ERRO } from "./erros";

const NAO_CONHECE = FRASES_DE_ERRO.resposta_inesperada;

/** Troca as páginas da prévia; `total` é a contagem que a prospecção declara. */
function comPrevia(
  mudar: (pagina: PaginaDaPrevia, apos: string | null) => unknown,
  total = 3,
) {
  const servidor = criarServidorDaInvestigacao(empresas(total));
  const buscar = async (caminho: string, init?: RequestInit) => {
    const original = await servidor.fetch(caminho, init);
    if (!caminho.includes("/previa?")) return original;
    const apos = new URLSearchParams(caminho.split("?")[1]).get("apos");
    return resposta(200, mudar(await original.json(), apos));
  };
  return lerBase(criarFonteHttp(buscar), PROSPECCAO);
}

const comItem = (item: Partial<Record<keyof ItemDaPrevia, unknown>>) =>
  comPrevia((p) => ({ ...p, itens: [{ ...p.itens[0], ...item }] }), 1);

describe("lerBase", () => {
  it("junta todas as páginas e deixa de fora quem não foi escolhido", async () => {
    const base = await comPrevia((pagina, apos) => {
      const [a, b, c] = pagina.itens;
      return apos === null
        ? {
            ...pagina,
            itens: [a, { ...b, identidade: "fora", selecionado: false }],
            proximo: "p2",
          }
        : { ...pagina, itens: [b, c], proximo: null };
    });
    expect(base.empresas.map((e) => e.identidade)).toEqual([
      "osm:node-01",
      "osm:node-02",
      "osm:node-03",
    ]);
  });

  it("lista menor que a seleção é erro, não uma seleção menor", async () => {
    await expect(
      comPrevia((p) => ({ ...p, itens: p.itens.slice(1) })),
    ).rejects.toThrow(NAO_CONHECE);
  });

  it("um cursor repetido é erro, não uma leitura sem fim", async () => {
    await expect(comPrevia((p) => ({ ...p, proximo: "p2" }))).rejects.toThrow(
      NAO_CONHECE,
    );
  });

  it.each([
    ["sem o candidato", { candidato: undefined }],
    ["candidato vazio", { candidato: {} }],
    ["sem a execução", { investigation_run_id: undefined, candidato: {} }],
  ])("%s: a empresa continua, com o que falta nulo", async (_, item) => {
    const { empresas: lidas } = await comItem(item);
    expect(lidas).toEqual([
      expect.objectContaining({
        identidade: "osm:node-01",
        nome: null,
        municipio: null,
        uf: null,
        sugestao: null,
      }),
    ]);
  });

  it.each([
    ["sem a identidade", { identidade: undefined }],
    ["domínio de outro tipo", { candidato: { dominio: 3 } }],
  ])("%s é resposta que a tela não conhece", async (_, item) => {
    await expect(comItem(item)).rejects.toThrow(NAO_CONHECE);
  });

  it("a sugestão é do OpenStreetMap pela fonte ou por uma das origens", async () => {
    const com = async (candidato: Record<string, unknown>) =>
      (
        await comItem({
          candidato: { dominio: "Empresa.Example.", ...candidato },
        })
      ).empresas[0].sugestao;
    const dominio = "empresa.example";
    expect(await com({ fonte: "osm" })).toEqual({
      dominio,
      doOpenStreetMap: true,
    });
    expect(await com({ fonte: "rfb", origens: [{ fonte: "osm" }] })).toEqual({
      dominio,
      doOpenStreetMap: true,
    });
    expect(await com({ fonte: "rfb", origens: [{ fonte: "rfb" }] })).toEqual({
      dominio,
      doOpenStreetMap: false,
    });
  });
});
