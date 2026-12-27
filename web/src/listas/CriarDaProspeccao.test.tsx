// Criar lista a partir da prospecção concluída (issue 330).
import { afterEach, expect, it, vi } from "vitest";
import { json, recusa } from "../test/empresas";
import { envios, lista, paginaDe, servirListas } from "../test/listas";
import { renderComRota, screen, userEvent } from "../test/render";
import { CriarDaProspeccao } from "./CriarDaProspeccao";

afterEach(() => vi.unstubAllGlobals());

const ROTA = "POST /api/listas/de-prospeccao";
const criada = (mudancas = {}) =>
  json({
    ...lista("l9", "Lista Nona"),
    criada: true,
    leads: 3,
    sem_qualificacao: 2,
    ...mudancas,
  });

async function preencher(rotas: Record<string, () => Response>) {
  const pedidos = servirListas(rotas);
  const user = userEvent.setup();
  renderComRota(<CriarDaProspeccao prospeccaoId="p1" />);
  await user.click(
    screen.getByRole("button", { name: "Criar lista com estes Leads" }),
  );
  await screen.findByRole("option", { name: "Oferta Sintética" });
  await user.type(screen.getByLabelText("Nome da lista"), "Lista Nona");
  const enviar = () =>
    user.click(screen.getByRole("button", { name: "Criar lista" }));
  return { pedidos, user, enviar };
}
const corpos = (pedidos: ReturnType<typeof servirListas>) =>
  envios(pedidos, "/api/listas/de-prospeccao").map(
    (p) => p.corpo as { list_id: string },
  );

it("envia os quatro campos e diz quantos entraram e quantos ficaram de fora", async () => {
  const { pedidos, enviar } = await preencher({ [ROTA]: () => criada() });
  await enviar();

  expect(await screen.findByRole("status")).toHaveTextContent(
    "Lista criada com 3 Leads.Ficaram de fora por não ter qualificação para a oferta: 2.",
  );
  expect(
    screen.getByRole("link", { name: "Abrir a lista Lista Nona" }),
  ).toHaveAttribute("href", "/listas/l9");
  expect(corpos(pedidos)).toEqual([
    {
      list_id: expect.stringMatching(/^[0-9a-f]{32}$/),
      nome: "Lista Nona",
      oferta_id: "oferta-1",
      prospecting_run_id: "p1",
    },
  ]);
});

it("repetir depois de uma queda usa o mesmo list_id", async () => {
  let resposta = (): Response => {
    throw new TypeError("sem rede");
  };
  const { pedidos, enviar } = await preencher({ [ROTA]: () => resposta() });
  await enviar();
  await screen.findByRole("alert");
  resposta = () => criada({ criada: false });
  await enviar();

  await screen.findByText(/já tinha sido criada com 3 Leads/);
  const [a, b] = corpos(pedidos);
  expect(b.list_id).toBe(a.list_id);
});

it("se o pedido anterior gravou outro nome, mostra a lista que existe", async () => {
  const { pedidos, enviar } = await preencher({
    [ROTA]: () => recusa(409, "lista_ja_existe", "Já existe."),
    "GET /api/listas": () => json(paginaDe([])),
  });
  // O list_id só se conhece depois do primeiro envio.
  let achou = false;
  pedidos.rota(ROTA, () => {
    const { list_id } = corpos(pedidos)[0];
    pedidos.rota(`GET /api/listas/${list_id}`, () => {
      achou = true;
      return json(lista(list_id, "Nome anterior"));
    });
    return recusa(409, "lista_ja_existe", "Já existe.");
  });
  await enviar();

  await screen.findByRole("link", { name: "Abrir a lista Nome anterior" });
  expect(achou).toBe(true);
});

// Códigos escritos aqui de propósito: trocar um no componente tem de reprovar.
const DO_SERVIDOR: [string, RegExp][] = [
  ["prospeccao_inexistente", /não foi encontrada/],
  ["prospeccao_nao_concluida", /ainda não terminou/],
  ["prospeccao_sem_leads", /Nenhuma empresa desta prospecção/],
  ["qualificacao_indisponivel", /qualificação não está ligada/],
  ["listas_indisponiveis", /listas não estão ligadas/],
  ["banco_ocupado", /ocupado agora/],
  ["pedido_invalido", /Confira o nome e a oferta/],
  ["listas_falharam", /Não foi possível gravar a lista/],
];

it.each(DO_SERVIDOR)("a recusa %s tem texto próprio", async (codigo, texto) => {
  const { enviar } = await preencher({
    [ROTA]: () => recusa(409, codigo, "Mensagem do servidor."),
  });
  await enviar();

  expect(await screen.findByRole("alert")).toHaveTextContent(texto);
});
