# Tela da investigação (#357)

Parte C da [#325](https://github.com/RafaelMKn/Sift/issues/325), a tela em que a pessoa confirma o limite de gasto e os sites das empresas escolhidas e acompanha a investigação de cada uma. O contrato é o da #325. As rotas do servidor são da parte B e **ainda não existem**: a tela foi feita e testada com respostas sintéticas do contrato.

## Sem ponto de entrada

As rotas da web estão registradas, mas o menu e a seleção de empresas não oferecem entrada. O detalhe de execução já redireciona uma investigação para a tela da empresa. `web/src/pages/InvestigacaoSemEntrada.test.tsx` falha se alguém ligar uma entrada antes da hora. Quem ligar a tela ao servidor acrescenta a entrada e troca esse teste no mesmo PR.

| Endereço | O que faz |
| --- | --- |
| `/prospectar/{id}/investigacao` | confirma o limite e os sites; depois, lista as empresas |
| `/prospectar/{id}/investigacao/{execucao}` | situação, meta, gasto e controles de uma empresa |

`/execucoes/{id}` de uma investigação leva ao segundo endereço, porque o monitor de execuções mostra o motivo como o servidor o manda.

## O que a tela chama

| Quando | Chamada |
| --- | --- |
| Abrir | `GET /api/prospeccoes/{id}` e todas as páginas de `GET /api/prospeccoes/{id}/previa`: a prévia tem a `identidade` e o site sugerido |
| Abrir e atualizar | `GET /api/prospeccoes/{id}/investigacoes?limite=50&depois=` e `GET /api/prospeccoes/{id}/investigacao`, com a sugestão e o limite confirmado |
| Confirmar | `POST /api/prospeccoes/{id}/investigacao`, uma vez |
| Informar um site depois | o mesmo `POST`, com os limites de `confirmado` e só o site novo |
| Abrir uma empresa | `GET /api/tarefas/{id}` |
| Pausar, retomar, cancelar | `POST /api/tarefas/{id}/pausar`, `/retomar`, `/cancelar` |

O cliente fica em `web/src/prospeccao/investigacao/http.ts`; a leitura e os controles de uma empresa são os de `web/src/execucoes/fonteHttp.ts`.

## Regras

- **Nada sai sem confirmar.** A pessoa preenche, revisa e confirma. O segundo clique de um duplo clique, o Enter segurado e o clique com o pedido no ar não mandam outro.
- **O número vem do servidor.** A tela não tem limite próprio. Enquanto a sugestão não chega, ou se ela falha ou vem incompleta, não há botão de confirmar; o erro tem "Tentar de novo". Uma falha ou uma sugestão incompleta durante a revisão devolve a pessoa ao formulário com o rascunho preservado. Antes de enviar, a tela exige nova revisão e confere os valores digitados contra o teto da leitura atual.
- **O limite só diminui.** A sugestão é o máximo que a tela aceita. 1 MB são 1.048.576 bytes.
- **Zero tokens é escolha visível.** A revisão avisa que o Sift vai ler os sites, mas não vai sugerir oportunidades com IA nesta prospecção, e que isto não muda depois.
- **Site:** de um a três por empresa. A tela recusa endereço IP, `https://`, caminho, porta, credencial, espaço e nome malformado, com a frase no campo. Um sufixo público isolado também é recusado no campo. O servidor confere o domínio novamente, inclusive se o final é desconhecido, e pode devolver `site_invalido`. Empresa sem site fica como "Aguardando o site".
- **Site depois da confirmação:** o pedido repete os limites de `confirmado`. Site igual ao gravado não é novo, e a tela diz que nada mudou. A empresa é achada pela `identidade` do item da lista ou, enquanto o servidor não a manda, pela execução da prévia.
- **Site sugerido:** vem preenchido, com a origem escrita. Quem o mantém precisa marcar que conferiu.
- **A situação pode mudar com um formulário aberto.** A confirmação e o formulário do site fecham com um aviso e nada é enviado. Se um pedido já saiu, a tela espera a resposta dele.
- **Parar não é reprovar.** Cada estado e cada código de parada tem uma frase em `web/src/execucoes/investigacaoFrases.ts`. Código, estado ou espera que a tela não conhece tem uma frase própria, sem o código.
- **Terminada não reabre.** "Retomar" fica oculto em estado terminal ou desconhecido. Se a releitura retirar esse botão com foco, o foco vai para o grupo de controles. Em caso de conflito, o estado atual prevalece sobre o motivo. Por exemplo, `fonte_indisponivel` deixa a execução `pausada`, que pode ser retomada, e `site_nao_respondeu` vem numa `concluida`, em que a frase é "Você pode tentar de novo mais tarde" ([regra](https://github.com/RafaelMKn/Sift/issues/325#issuecomment-8001142291)). O botão de pedir uma atualização é da [#321](https://github.com/RafaelMKn/Sift/issues/321).
- **Campo ausente é "Não informado".** Nenhum número é estimado, e o tempo aparece como "Não medido". Item da lista sem id não aparece, e a tela diz quantos são.
- **Lista em páginas.** Cada atualização relê as páginas abertas e troca todas juntas. Se um cursor se repetir, a leitura para com um aviso e mantém a última lista completa até a próxima tentativa. Se o servidor recusa a confirmação porque uma empresa já saiu da fila, a tela relê a lista até o fim e tira essa empresa do pedido. A atualização automática para quando a lista está inteira na tela e todas as empresas terminaram.
- **Texto do servidor não aparece.** Cada código de erro tem uma frase em `web/src/prospeccao/investigacao/erros.ts`; um código novo tem a frase de resposta desconhecida.

## Contrato

O formato da lista, a sugestão de limite e o site informado depois foram decididos na [#357](https://github.com/RafaelMKn/Sift/issues/357#issuecomment-8001104100). As rotas são da parte B da #325; se o contrato mudar antes dela, a leitura está toda em `http.ts`.

## Sufixos públicos

O arquivo `web/src/prospeccao/investigacao/sufixos.txt` contém as regras compostas da Public Suffix List distribuída com `publicsuffixlist` no `uv.lock`, inclusive as privadas. A tela verifica também as bases de curingas e as exceções. Um endereço sem ponto já é recusado antes dessa leitura. O arquivo mantém a licença MPL 2.0 e a versão de origem.

Ao atualizar a lista do servidor, regenere o arquivo a partir do pacote instalado pelo projeto. Na raiz do repositório, execute o trecho abaixo e confira a versão e as regras no diff.

```sh
uv run --frozen --offline --no-sync python - <<'PY'
from importlib.resources import files
from pathlib import Path

origem = files("publicsuffixlist").joinpath("public_suffix_list.dat")
linhas = origem.read_text(encoding="utf-8").splitlines()
regras = sorted({r.encode("idna").decode("ascii").lower() for r in linhas
                 if not r.startswith("//") and "." in r})
destino = Path("web/src/prospeccao/investigacao/sufixos.txt")
destino.write_text("\n".join(linhas[:3] + linhas[7:9] + regras) + "\n", encoding="utf-8")
PY
```
