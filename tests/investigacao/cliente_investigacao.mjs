// Cliente da #357 sem navegador. O Python entrega cada pedido ao app em memória.
import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { createInterface } from "node:readline";

registerHooks({
  resolve(id, context, next) {
    return next(id.startsWith(".") && !id.endsWith(".ts") ? id + ".ts" : id, context);
  },
});
const { criarFonteDaInvestigacao } = await import("../../web/src/prospeccao/investigacao/http.ts");
const { criarFonteHttp } = await import("../../web/src/execucoes/fonteHttp.ts");
const linhas = createInterface({ input: process.stdin })[Symbol.asyncIterator]();
async function buscar(url, opcoes = {}) {
  console.log(JSON.stringify({ url, metodo: opcoes.method ?? "GET", corpo: opcoes.body }));
  const { status, resposta } = JSON.parse((await linhas.next()).value);
  return Response.json(resposta, { status });
}
const api = criarFonteDaInvestigacao(buscar);
const tarefas = criarFonteHttp({ fetchImpl: buscar });
const id = process.argv[2];
const antes = await api.lerOrcamento(id);
assert.equal(antes.confirmado, null);
const { itens } = await api.listar(id, null);
const { investigacao, investigation_run_id: run } = itens[0];
assert.equal(investigacao.aguardando, "confirmacao");
const identidade = investigacao.candidato.identidade;
assert.ok(identidade);
const inicio = await api.iniciar(id, {
  confirmacao_orcamento: antes.sugestao,
  sites: [{ identidade, dominios: ["example.org"] }],
});
assert.deepEqual(inicio, { criada: true, sites_gravados: 1 });
assert.deepEqual((await api.lerOrcamento(id)).confirmado, antes.sugestao);
const fim = await tarefas.detalhar(run);
assert.equal(fim.execucao.tipo_origem, "prospeccao");
assert.equal(fim.execucao.estado, "concluida");
assert.equal(fim.investigacao.parada.codigo, "sem_pistas");
assert.equal(fim.investigacao.orcamento.acoes.gasto_desta, 1);
assert.equal(fim.investigacao.candidato.identidade, identidade);
assert.equal(fim.investigacao.analise.estado, "concluida");
assert.ok(fim.investigacao.analise.passos.length > 0);
assert.deepEqual((await api.listar(id, null)).itens[0].investigacao, fim.investigacao);
process.stdin.destroy();
