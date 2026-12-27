import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ProspeccaoProvider } from "../prospeccao/contexto";
import { criarFonteDaInvestigacao } from "../prospeccao/investigacao/http";
import type { Prospeccao, ResultadoDaSelecao } from "../prospeccao/tiposApi";
import {
  abrirInvestigacao,
  acharTitulo,
  revisarConfirmacao,
} from "../test/investigacao";
import { screen } from "../test/render";
import {
  criarServidorDaInvestigacao,
  PROSPECCAO,
} from "../test/servidorDaInvestigacao";
import { ProspectarSelecionada } from "./ProspectarSelecionada";

const DESLIGADO = /leitor de sites (está )?desligado/i;
const LIGADA = /leitura de sites está ligada/i;

/** O resultado de uma seleção, sobre o cliente HTTP de verdade da investigação. */
function abrirSelecionada(leituraAtiva: boolean) {
  const servidor = criarServidorDaInvestigacao(undefined, { leituraAtiva });
  const resultado: ResultadoDaSelecao = {
    criada: true,
    prospecting_run_id: PROSPECCAO,
    modo: "automatica",
    execucoes: [{ identidade: "osm:node:1", investigation_run_id: "inv-1" }],
    plano_sha256: "a".repeat(64),
    identidades: ["osm:node:1"],
  };
  render(
    <ProspeccaoProvider
      investigacao={criarFonteDaInvestigacao((entrada, init) =>
        servidor.fetch(entrada, init),
      )}
    >
      <MemoryRouter>
        <ProspectarSelecionada
          prospeccao={
            {
              prospecting_run_id: PROSPECCAO,
              plano: { meta: 8, orcamento: 100 },
            } as Prospeccao
          }
          resultado={resultado}
          aoDuplicada={() => {}}
          aoRecomecar={() => {}}
        />
      </MemoryRouter>
    </ProspeccaoProvider>,
  );
}

describe("o aviso segue o estado da leitura de sites", () => {
  it("seleção, leitura desligada", async () => {
    abrirSelecionada(false);
    expect(await screen.findByText(DESLIGADO)).toBeVisible();
    expect(screen.queryByText(LIGADA)).toBeNull();
  });

  it("seleção, leitura ligada", async () => {
    abrirSelecionada(true);
    expect(await screen.findByText(LIGADA)).toBeVisible();
    expect(screen.queryByText(DESLIGADO)).toBeNull();
  });

  it.each([
    [false, DESLIGADO, LIGADA],
    [true, LIGADA, DESLIGADO],
  ])("confirmação e revisão, leitura_ativa %s", async (ativa, aviso, outro) => {
    abrirInvestigacao(
      criarServidorDaInvestigacao(undefined, { leituraAtiva: ativa }),
    );
    await acharTitulo("Confirme o limite e os sites");
    expect(screen.getByText(aviso)).toBeVisible();
    expect(screen.queryByText(outro)).toBeNull();
    await revisarConfirmacao();
    expect(
      screen.getByText(
        ativa
          ? /confirmar começa a ler os sites informados/i
          : /confirmar não inicia leituras reais/i,
      ),
    ).toBeVisible();
    expect(screen.queryByText(outro)).toBeNull();
  });
});
