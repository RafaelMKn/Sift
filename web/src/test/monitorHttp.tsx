// Apoio dos testes do detalhe sobre as rotas reais: servidor falso, uma execução
// (`ID`) e o relógio do polling.
import { act } from "@testing-library/react";
import { vi } from "vitest";
import { criarFonteHttp } from "../execucoes/fonteHttp";
import { adiavel, renderMonitor } from "./execucoes";
import { screen, userEvent } from "./render";
import {
  criarServidorDeTarefas,
  type OpcoesDoServidor,
  type Tarefa,
  tarefa,
} from "./servidorDeTarefas";

type Servidor = ReturnType<typeof criarServidorDeTarefas>;

export const ID = "run-a";
export const ZERADO = {
  pendente: 0,
  em_execucao: 0,
  concluido: 0,
  falhou: 0,
  cancelado: 0,
};

export function servir(
  estado: string | undefined = "rodando",
  extra: Record<string, unknown> = {},
  {
    eventos = [],
    itens = [],
    duravel,
  }: {
    eventos?: NonNullable<OpcoesDoServidor["eventos"]>[string];
    itens?: NonNullable<OpcoesDoServidor["itens"]>[string];
    duravel?: boolean;
  } = {},
) {
  const inicial: Tarefa[] = [tarefa(ID, estado, extra)];
  return criarServidorDeTarefas(inicial, {
    eventos: { [ID]: eventos },
    itens: { [ID]: itens },
    duravel,
  });
}

export function abrir(servidor: Servidor, intervaloPadraoMs = 0) {
  return renderMonitor(criarFonteHttp({ fetchImpl: servidor.fetch }), {
    rota: `/execucoes/${ID}`,
    intervaloPadraoMs,
  });
}

export const bloco = (name: string) => screen.findByRole("region", { name });
export const botao = (name: RegExp | string) =>
  screen.getByRole("button", { name });
export const atualizar = () => userEvent.click(botao("Atualizar agora"));
/** Segura as leituras cujo caminho contém `trecho` até o teste liberar. */
export function segurarLeitura(servidor: Servidor, trecho: string) {
  const espera = adiavel<void>();
  servidor.interceptar(async (_metodo, caminho) => {
    if (caminho.includes(trecho)) await espera.promessa;
    return undefined;
  });
  return () => act(async () => espera.resolver());
}

/** Troca a resposta das leituras cujo caminho contém `trecho`. */
export function responder(
  servidor: Servidor,
  trecho: string,
  fabricar: () => Response,
) {
  servidor.interceptar((_metodo, caminho) =>
    caminho.includes(trecho) ? fabricar() : undefined,
  );
}

export function usarRelogio() {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
}
export async function passar(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}
