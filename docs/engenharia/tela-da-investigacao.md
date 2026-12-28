# Tela da investigação (#357)

Parte C da [#325](https://github.com/RafaelMKn/Sift/issues/325), a tela em que a pessoa confirma o limite de gasto e os sites das empresas escolhidas e acompanha a investigação de cada uma. O contrato é o da #325. As [rotas do servidor](investigacao.md) usam o contrato da tela. A leitura real vem desligada; `leitura_ativa`, em `GET /api/prospeccoes/{id}/investigacao`, diz à tela qual é o estado.

## Entrada pela seleção

Na [seleção concluída](prospeccao.md#da-seleção-à-investigação), **Revisar sites e orçamento** abre a investigação da própria prospecção, inclusive ao repetir a seleção. O link só aparece quando há execuções. O menu, a prévia sem seleção e o resultado vazio não oferecem esse acesso. No [dossiê](base-de-empresas.md), o único acesso é **Acompanhar a atualização**, que aparece depois do pedido de **Atualizar** (#492) e abre a investigação da atualização. `InvestigacaoSemEntrada.test.tsx` cobre os dois sentidos.

Abrir ou recarregar a página consulta os dados sem enviar sites, confirmar limites ou cobrar ações. Antes da confirmação, a pessoa pode trocar as sugestões de site e reduzir os limites atuais. Se o orçamento já foi confirmado, a tela mostra o acompanhamento. O aviso de confirmação segue `leitura_ativa`, na seleção feita, na confirmação e na revisão: desligada, confirmar não inicia leituras reais; ligada, confirmar começa a ler os sites informados. Na seleção feita, o aviso só aparece depois que o servidor responde.

| Endereço | O que faz |
| --- | --- |
| `/prospectar/{id}/investigacao` | confirma o limite e os sites; depois, lista as empresas |
| `/prospectar/{id}/investigacao/{execucao}` | situação, meta, análise, gasto e controles de uma empresa |

`/execucoes/{id}` de uma investigação leva ao segundo endereço, porque o monitor de execuções mostra o motivo como o servidor o manda.

## O que a tela chama

| Quando | Chamada |
| --- | --- |
| Abrir | `GET /api/prospeccoes/{id}` e todas as páginas de `GET /api/prospeccoes/{id}/previa`: a prévia tem a `identidade` e o site sugerido |
| Abrir e atualizar | `GET /api/prospeccoes/{id}/investigacoes?limite=50&depois=` e `GET /api/prospeccoes/{id}/investigacao`, com a sugestão e o limite confirmado |
| Confirmar | `POST /api/prospeccoes/{id}/investigacao`, uma vez |
| Informar um site depois | o mesmo `POST`, com os limites de `confirmado` e só o site novo |
| Abrir uma empresa | `GET /api/tarefas/{id}` |
| Empresa concluída e ainda sem análise | `GET /api/prospeccoes/{id}/investigacao`, só por `leitura_ativa`; ligada, não é perguntada de novo |
| Pausar, retomar, cancelar | `POST /api/tarefas/{id}/pausar`, `/retomar`, `/cancelar` |

O cliente fica em `web/src/prospeccao/investigacao/http.ts`; a leitura e os controles de uma empresa são os de `web/src/execucoes/fonteHttp.ts`.

## Regras

- **Nada sai sem confirmar.** A pessoa preenche, revisa e confirma. O segundo clique de um duplo clique, o Enter segurado e o clique com o pedido no ar não mandam outro.
- **O número vem do servidor.** A tela não tem limite próprio. Enquanto a sugestão não chega, ou se ela falha ou vem incompleta, não há botão de confirmar; o erro tem "Tentar de novo". Uma falha ou uma sugestão incompleta durante a revisão devolve a pessoa ao formulário com o rascunho preservado. Antes de enviar, a tela exige nova revisão e confere os valores digitados contra o teto da leitura atual.
- **O limite só diminui.** A sugestão é o máximo que a tela aceita. 1 MB são 1.048.576 bytes.
- **Zero tokens é escolha visível.** A revisão avisa que o Sift não vai sugerir oportunidades com IA nesta prospecção, e que isto não muda depois.
- **Site:** de um a três por empresa. A tela recusa endereço IP, `https://`, caminho, porta, credencial, espaço e nome malformado, com a frase no campo. Um sufixo público isolado também é recusado no campo. O servidor confere o domínio novamente, inclusive se o final é desconhecido, e pode devolver `site_invalido`. Empresa sem site fica como "Aguardando o site".
- **Site depois da confirmação:** o pedido repete os limites de `confirmado`. Site igual ao gravado não é novo, e a tela diz que nada mudou. A empresa é achada pela `identidade` do item da lista ou, enquanto o servidor não a manda, pela execução da prévia.
- **Site sugerido:** vem preenchido, com a origem escrita. Quem o mantém precisa marcar que conferiu.
- **A situação pode mudar com um formulário aberto.** A confirmação e o formulário do site fecham com um aviso e nada é enviado. Se um pedido já saiu, a tela espera a resposta dele.
- **Parar não é reprovar.** Cada estado e cada código de parada tem uma frase em `web/src/execucoes/investigacaoFrases.ts`. Código, estado ou espera que a tela não conhece tem uma frase própria, sem o código.
- **Leitura interrompida (#537).** Com `lease_expirado`, a execução fica `pausada`: "A leitura parou no meio, por exemplo porque o computador dormiu. Você pode retomar.".
- **No dossiê, o motivo conta o passado (#537).** A [linha do tempo](base-de-empresas.md#dossiê-328) usa as mesmas frases, por `motivoEmPalavras`, sem oferecer retomar: "O site não respondeu.". Os motivos de falha que não são códigos de parada têm frase no mesmo arquivo. `gate_impeditivo` e código desconhecido saem como "Motivo não reconhecido.".
- **Terminada não reabre.** "Retomar" fica oculto em estado terminal ou desconhecido. Se a releitura retirar esse botão com foco, o foco vai para o grupo de controles. Em caso de conflito, o estado atual prevalece sobre o motivo. Por exemplo, `fonte_indisponivel` deixa a execução `pausada`, que pode ser retomada, e `site_nao_respondeu` vem numa `concluida`, em que a frase é "Você pode tentar de novo mais tarde" ([regra](https://github.com/RafaelMKn/Sift/issues/325#issuecomment-8001142291)). O botão de pedir uma atualização é da [#321](https://github.com/RafaelMKn/Sift/issues/321).
- **Campo ausente é "Não informado".** Nenhum número é estimado, e o tempo aparece como "Não medido". Item da lista sem id não aparece, e a tela diz quantos são.
- **Lista em páginas.** Cada atualização relê as páginas abertas e troca todas juntas. Se um cursor se repetir, a leitura para com um aviso e mantém a última lista completa até a próxima tentativa. Se o servidor recusa a confirmação porque uma empresa já saiu da fila, a tela relê a lista até o fim e tira essa empresa do pedido. A atualização automática para quando a lista está inteira na tela e nenhuma análise ainda pode mudar (regra abaixo).
- **Texto do servidor não aparece.** Cada código de erro tem uma frase em `web/src/prospeccao/investigacao/erros.ts`; um código novo tem a frase de resposta desconhecida.

## Análise depois da leitura ([#512](https://github.com/RafaelMKn/Sift/issues/512))

Terminada a leitura, a análise continua no servidor, em outra execução. Ela vem no campo `analise` do bloco da investigação, na lista e em cada empresa, e é nula enquanto não existe.

- **O bloco "Análise"**, na tela de uma empresa, mostra a situação, os passos já encerrados, a situação do site e, por oportunidade, o estado e os motivos. O servidor não informa o passo que está rodando, então a tela mostra o último encerrado e não adivinha o próximo.
- **Textos:** cada código fixo do contrato tem uma frase em `web/src/execucoes/analiseFrases.ts`. O que a tela não conhece tem uma frase neutra, sem o código.
- **Leitor de tela:** só a linha de situação é anunciada, e só quando muda. Se a releitura retira o botão que tinha o foco, o foco vai para o título.

Quando a tela para de consultar:

| Situação | A tela |
| --- | --- |
| Investigação em andamento | continua |
| Falhou ou foi cancelada, sem análise | para |
| Análise em andamento, inclusive pausada ou em estado desconhecido | continua |
| Análise concluída, com falha ou cancelada | para |
| Concluída, sem análise, com a leitura desligada | para, com texto e "Recarregar a análise" |
| Concluída, sem análise, depois de cerca de 5 minutos | para, com texto e "Recarregar a análise" |

A espera conta a partir do momento em que a tela vê a investigação terminar. Quem a abre já terminada conta também a partir de `terminada_em`, e vale o que vencer primeiro; um relógio do navegador muito adiantado encerra antes, e o botão relê. Se o estado do leitor não puder ser lido, vale a espera.

Na lista, a regra vale para todas as empresas. Quando a atualização para sem alguma análise, a frase da contagem diz quantas faltam, ou que a leitura está desligada, e o botão relê a lista. `web/src/execucoes/analise.test.ts` e `web/src/pages/InvestigacaoAnalise.test.tsx` cobrem os textos e a parada, com relógio simulado.

## Contrato

O formato da lista, a sugestão de limite e o site informado depois foram decididos na [#357](https://github.com/RafaelMKn/Sift/issues/357#issuecomment-8001104100). O cliente HTTP da parte C é exercitado contra o servidor em `test_cliente_da_357_usa_o_servidor_real_em_memoria`.

A jornada `test_issue_325_da_previa_a_conclusao`, em `tests/e2e/test_jornadas.py`, usa o app compilado, um catálogo sintético e transporte de teste, que conta como leitor ligado. Em 375 e 1280 px, verifica o foco, a troca de uma sugestão, a confirmação única, a conclusão sem pistas e a recarga. Repete a seleção e a confirmação para conferir os mesmos identificadores e um único gasto. A segunda empresa fica sem site para testar pausa, retomada e cancelamento.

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
