# Gates da qualificação

`raio_x.execucao.gates.montar` transforma o que a [análise](analise.md) já gravou na entrada dos oito gates, para o motor de [qualificação](qualificacao.md) avaliar. É uma função pura: não lê banco, não usa rede e não grava. É a parte A da #327. Quem lê o banco e grava é o [serviço](#serviço-de-qualificação).

## Como chamar

`montar(dados, chave_de_marca=..., politica=..., em=...)` devolve `Montada(entrada, valida_ate)`. O `valida_ate` é o segundo argumento que `qualificar` recebe, fora da entrada.

`DadosDaMontagem` leva o alvo, a oferta, o CNPJ e a empresa do alvo, o domínio do site, o tipo de negócio, os Claims na situação atual (`situacao_por_politica`), o ICP ativo, o Fit e as Evidences dele, a análise vigente, a oferta do briefing e os bloqueios.

Três campos separam "não" de "não sei": `oportunidade_vencida=None` diz que ninguém conferiu, `oferta_do_briefing` vazia diz que não há briefing e `sem_site=True` diz que a empresa não tem site. Sem `sem_site`, domínio ausente deixa o gate `bloqueios` desconhecido. `claims_do_site` são os ids registrados pela regra da análise, que só guarda o que é da própria empresa.

## Gates

Um Claim só conta quando é `fato`, está `observado` e não venceu.

| Gate | Passa | Falha | Desconhecido | Referência |
| --- | --- | --- | --- | --- |
| identidade | o site mostra o CNPJ do alvo, ou o site não mostra CNPJ e há [confirmação vigente](#confirmação-de-site-por-uma-pessoa-372) | uma pessoa corrigiu esse CNPJ para outro | site sem CNPJ, com outro ou não lido; alvo sem CNPJ | Evidence do site |
| cadastro_ativo | situação `ativa` | outra situação | sem Claim, vencido, em conflito ou com respostas diferentes | Claim |
| icp | regra do motor | regra do motor | sem ICP ativo ou critério sem avaliação | Claims dos critérios |
| fit | nota no limiar ou acima | nota abaixo, inclusive 0 | sem nota, sem Evidence, Evidence vencida ou restrita | Evidences do Fit |
| oportunidade | `fundamentada` | `contraindicada` | `pendente`, vencida, ausente ou com Claim citado que mudou | Claims citados |
| contato | ao menos um telefone ou e-mail elegível | não ocorre | nenhum elegível | Claims dos contatos |
| abordagem | há briefing e os Claims citados não mudaram | não ocorre | os demais casos | Claims citados |
| bloqueios | conferência feita sem achado | não ocorre; um bloqueio marca o gate como `bloqueado` | conferência não feita ou contato ilegível | nenhuma |

- **E-mail elegível:** do domínio do site (ou de um subdomínio dele) ou de um provedor da lista fechada `PROVEDORES_PUBLICOS`. E-mail de outro domínio pode ser de quem fez o site.
- **Bloqueios:** são conferidos todos os telefones e e-mails do alvo, em qualquer estado, inclusive o valor anterior a uma correção, e o domínio do site. Um bloqueado basta.
- **Unidade sem Company:** com algum bloqueio de empresa na lista, o gate `bloqueios` fica desconhecido. Um bloqueio de outro tipo que acerte o alvo continua bloqueando.
- **Outro dono:** dado de outro Workspace, alvo ou oferta é recusado com `MontagemRecusada` (bloqueio de outro Workspace, com `ListaRecusada`). Nunca vira desconhecido.

## Critérios do ICP

`raio_x.execucao.criterios_icp` lê a forma `campo:operador:valor`. A tela de estratégia valida com a mesma função, `ler`.

| Operador | Exemplo | Atendido | Não atendido |
| --- | --- | --- | --- |
| `um_de` | `uf:um_de:RJ,SP` | valor observado na lista | observado fora dela |
| `comeca_com` | `cnae_principal:comeca_com:86` | o prefixo confere | não confere |
| `presente` | `perfil_social:presente` | há Claim observado | nunca: ausência não é fato |

Campos: `uf`, `municipio_codigo`, `cnae_principal`, `perfil_social`, `telefone`, `email` e `tipo_negocio`. Texto fora da forma fica sem avaliação. Em campo de um só valor, valores que dão respostas diferentes ou um Claim em conflito também ficam sem avaliação.

`tipo_negocio` vem da pesquisa, não de um Claim, e não tem o que citar. O motor não deixa passar critério atendido sem referência: exigido como obrigatório, esse critério deixa o gate `icp` desconhecido mesmo quando atendido. Ele reprova normalmente.

## Marcas e validade

- **Claim:** SHA-256 do campo, do valor vigente e do estado. Reler o mesmo valor não muda a marca.
- **Claim de telefone ou e-mail:** HMAC-SHA256 com a chave recebida, de pelo menos 32 bytes, e não SHA-256 simples, que se desfaz por tentativa. Sem ela, nada é montado. A montagem não gera nem guarda chave.
- **Evidence:** o `trecho_sha256` dela.
- **`valida_ate`:** o menor vencimento entre as referências. Num Claim, é o vencimento dado por `situacao_por_politica`; na identidade, o do Claim do CNPJ; no Fit, o de cada Evidence. Referência já vencida não é criada.

## Serviço de qualificação

`raio_x.execucao.qualificacao.ServicoQualificacao` junta o que está gravado, monta os gates e guarda o resultado. Não usa IA nem rede. A análise, o worker dela e a leitura da investigação o chamam.

| Método | O que faz |
| --- | --- |
| `qualificar(alvo, oferta_id)` | grava a qualificação; `None`, sem gravar nada, se não há ICP ativo ou o alvo não tem análise |
| `situacao_vigente(alvo, oferta_id)` | a vigente, com `stale` e bloqueios conferidos agora; nunca grava |
| `ranquear(oferta_id)` | ordena só o que está vigente, válido e `actionable`; sem ninguém, não grava |
| `leitura(alvo)` | o campo `qualificacao` da API; nunca grava |
| `acionaveis(prospecting_run_id)` | alvos distintos e pares alvo e oferta acionáveis agora |

`qualificar`, `situacao_vigente` e `ranquear` rodam numa só transação `IMMEDIATE`. `leitura`, `acionaveis` e a prévia de rascunho só leem: veem uma foto do banco (`execucao.leitura`, um `BEGIN` simples sobre o WAL) e não seguram quem grava. Em todos, um bloqueio criado por outro processo não entra no meio da operação.

**Leitura em lote (#471).** A meta, a listagem, a lista de acionáveis e a contagem da prospecção leem por tabela o que todos os alvos pedidos consultam (`db/sqlite_em_lote.py`) e respondem dessa memória, que vale só para aquele pedido. O Domínio é o mesmo: o que não foi adiantado é lido na hora, uma vez. O número de consultas não cresce com o número de alvos.

- **Política:** vale a ativa do Workspace, de quem quer que seja. Sem nenhuma, o serviço cria `politica`, com o limiar de `nota_minima_inicial` (`qualificacao.json`), na próxima versão livre, com autor `sistema`, e ativa. Rascunho de pessoa fica como está, e mudar a configuração não muda a política que já existe.
- **Domínio:** com vários domínios lidos, o bloqueado é o conferido.
- **Sem site:** nada do que é gravado hoje diz que a empresa não tem site, então domínio ausente é desconhecido.
- **Fit e abordagem:** só entram as Evidences do próprio registro de Fit, e só com Fit pontuado.
- **Validade sem referência:** conta da data da análise, em períodos de frescor.
- **Análise refeita (#326):** os Claims do site e a investigação vêm da análise de origem.
- **Força da oportunidade:** `min(sinais, 5) / 5`; o teto está em `qualificacao.json`.

### Quando qualifica

Sem ICP ativo, nada é gravado.

- **No fim da análise:** com ICP ativo, os passos `qualificar` e `ordenar` entram depois do briefing, um por oferta.
- **Quando algo muda:** ativar ICP, política ou pesos, criar ou desfazer bloqueio, confirmar um site ou desfazer a confirmação, corrigir Claim e alterar ou remover do Portfólio uma oferta que algum alvo usa (com oportunidade gravada para ela). Oferta nova não refaz nada. O worker da análise percebe pela contagem desses registros e pelo texto das ofertas usadas, e cria uma execução `req-` por prospecção. Até ela rodar, a leitura já mostra `stale` ou `blocked`. O atraso é o do ciclo do worker, de até 30 segundos.
- **Oferta mudada ou removida (#499):** o par do Lead com ela deixa de ser `actionable` já na leitura (`stale`, motivo `referencia_mudou`). A requalificação não usa IA e grava o gate `oportunidade` como vencido. Com a oferta diferente da analisada, o par só volta a `actionable` com uma análise nova do Lead (a [reanálise](analise.md#reanálise-quando-o-portfólio-muda) ou uma atualização com tokens). Se a oferta volta a ser exatamente a que foi analisada, o par volta a `actionable` sem Reanalisar: os oito gates são conferidos de novo, sem IA e sem análise nova. Se uma análise nova já gravou o texto novo e a oferta volta ao antigo, o par sai de `actionable` até outra análise, porque a análise gravada é a do texto novo.
- **Falha na requalificação (#499):** um alvo que falha não impede os seguintes. A execução termina `falhou`, com um evento `requalificacao_falhou` por alvo, só com ids e o `motivo`; a falha do ranking ou da execução inteira não leva alvo. Banco ocupado (`tempo_esgotado`) é tentado de novo, até 3 tentativas no total, com espera de 30 segundos e de 2 minutos, mesmo que o app reinicie no meio. Outra falha (`erro_interno`) não é tentada de novo: a prospecção volta na próxima mudança de contexto ou de oferta usada.

### Leitura na API

`investigacao.qualificacao` é nulo sem serviço de análise. Traz `icp_ativo`, `versoes`, `confirmacao` e uma entrada por oferta, com `estado`, `motivos_de_stale`, os oito `gates` (resultado, código, `acao` e, só na identidade, `acao_adicional`) e `ranking` (posição e nota, só se `actionable` no ranking vigente). `acao` é `informar_site`, `atualizar`, `ativar_icp` ou nula; bloqueio não tem ação. Nas entradas por oferta só há códigos fixos: nenhum contato, CNPJ ou chave. A exceção é `confirmacao`, descrita [abaixo](#confirmação-de-site-por-uma-pessoa-372).

Sem ICP ativo, os gates são calculados na hora, com o do ICP `desconhecido`.

### Confirmação de site por uma pessoa (#372)

Quando o site lido não mostra nenhum CNPJ, uma pessoa pode confirmar que ele é da empresa. A confirmação guarda quem confirmou, o motivo, o trecho do site (uma Evidence) e o instante. Fica nas tabelas `confirmacao_de_site` e `confirmacao_de_site_desfeita` (migração `0018`): nada se altera nem se apaga, e desfazer é um registro novo.

| Rota | Corpo | Resposta |
| --- | --- | --- |
| `GET /api/confirmacoes-de-site` | `?alvo_id=` | 200 com o que dá para confirmar |
| `POST /api/confirmacoes-de-site` | `alvo_id`, `evidence_id`, `nome`, `motivo` | 200 com a confirmação |
| `POST /api/confirmacoes-de-site/{confirmacao_id}/desfazer` | `nome`, `motivo` | 200 com a confirmação desfeita |

| Status | `detail.codigo` |
| --- | --- |
| 404 | `lead_inexistente`, `trecho_inexistente`, `confirmacao_inexistente` |
| 409 | `confirmacao_nao_permitida`, `confirmacao_ja_existe` |
| 422 | `pedido_invalido` |
| 500 | `listas_falharam` |
| 503 | `confirmacoes_indisponiveis`, `banco_ocupado` |

- **Quando a rota aceita:** alvo com CNPJ, site lido dentro da validade, sem nenhum CNPJ nas páginas, sem confirmação vigente, e trecho (não restrito) de uma página da análise atual da unidade.
- **Vigente:** uma regra só para o gate, a leitura e as rotas. A última confirmação da unidade naquele domínio, não desfeita, enquanto o mesmo trecho continua no site, o trecho está dentro da validade e o site não mostra CNPJ. Uma leitura posterior que mostra CNPJ, não traz o trecho ou é de outro domínio encerra a confirmação, mesmo que a leitura seguinte volte a ser como antes; leitura que não leu o site não encerra. Também encerra a análise que já existia e só depois da confirmação acaba de ler, nesse domínio, uma página que mostra CNPJ, mesmo criada antes da leitura confirmada (#499). O instante fica no item de Claims; item gravado sem ele vale só pela ordem de criação. Numa leitura parcial, em que alguma página falha, valem as que responderam: se nenhuma traz o trecho, a confirmação se encerra e é preciso confirmar de novo, mesmo que ele estivesse só na página que falhou. A correção humana de um CNPJ lido naquele domínio, em qualquer leitura, continua contando depois de uma releitura; vale a mais recente. Se ela aponta outro CNPJ, a identidade falha, a confirmação não vale e a rota não aceita. Uma confirmação desfeita, substituída ou encerrada não volta a valer: é preciso confirmar de novo. O prazo vencido é diferente: volta quando o site é lido de novo.
- **O que muda nos gates:** só o de identidade. O CNPJ do cadastro continua não contando, e os outros sete ficam iguais. Se o site passar a mostrar algum CNPJ, vale a regra normal.
- **Antes de confirmar (#502):** o `GET` só lê e responde `alvo_id`, `dominio` (o da análise mais nova, ou nulo), `pode_confirmar`, `impedimento`, `confirmacao` (a vigente, no formato do `POST`, mais `trecho` e `vence_em`; ou nula), `trechos` (até 20, da leitura mais nova para a mais antiga, com `evidence_id`, `trecho`, `url` e `lido_em`) e `trechos_total` (antes do corte).
- **`impedimento`:** nulo quando pode confirmar. Com mais de um motivo, sai o primeiro desta ordem: `confirmacao_ja_existe`, `empresa_sem_cnpj`, `site_nao_lido`, `site_com_cnpj` (o site mostra um CNPJ, da empresa ou de outra), `cnpj_corrigido`, `leitura_vencida`, `sem_trecho`. A função é a mesma que o `POST` usa.
- **Privacidade no `GET`:** `trecho` e `url` saem como no dossiê, inclusive o `trecho` da confirmação vigente, que fica nulo quando barrado. Evidence restrita, sem trecho ou ausente das afirmações do dossiê (a do Fit, por exemplo) não entra em `trechos` nem em `trechos_total`; sem nenhuma, `sem_trecho`, mesmo que o `POST` a aceitasse. Contato bloqueado não sai: o trecho que o traz fica de fora, e `confirmado_por` ou `motivo` da confirmação vigente que o tragam saem com o aviso de texto oculto. Sem o dossiê ligado, nenhum trecho sai, nem `confirmado_por` e `motivo`. A permissão e o texto são lidos em momentos diferentes: a palavra final é do `POST`.
- **Nome e motivo:** `confirmado_por`, `motivo` e `desfeita_por` seguem a regra de [texto livre do dossiê](base-de-empresas.md#dossiê-328) no `GET`, no detalhe da investigação e na resposta de desfazer (#499): contato bloqueado sai oculto, texto com endereço também, quando a regra oculta o endereço, e o CPF sai mascarado. Sem o dossiê ligado, saem ocultos. Na lista das investigações, `confirmado_por` e `motivo` saem sempre ocultos: aplicar a regra ali leria o banco a cada item. O `POST` devolve o que a própria pessoa acabou de mandar.
- **Na leitura:** `acao` continua `informar_site`; `acao_adicional` vale `confirmar_site` só quando a rota aceitaria o pedido, inclusive na prévia sem ICP. `confirmacao` traz `id`, `confirmado_por`, `motivo`, `em`, `trecho` e `dominio`, ou é nula quando não há confirmação vigente.

### Meta

A meta conta alvos distintos com ao menos uma oferta `actionable`, entre os que a prospecção qualificou. Cada qualificação fica ligada à investigação da prospecção que a pediu, no passo da análise e na requalificação, mesmo que os dados venham de uma análise mais nova de outra. A lista mostra `resumo_da_meta`: `meta`, `unidades_acionaveis`, `leads_acionaveis` e `atingida`. Alcançada, as investigações na fila não começam e mostram o campo `meta_atingida: true`; atualização pedida por pessoa continua valendo. A meta é conferida de novo a cada escolha da fila: se um Lead deixa de ser acionável e ela deixa de estar atingida, as investigações em fila daquela prospecção começam, dentro do orçamento já confirmado.

### Investigação complementar

`planejar_complemento` escolhe no máximo uma ação por alvo, dentro do saldo, para uma fonte ainda não tentada que preencha um gate sem dado. O Beta tem um leitor só, então nada a chama ainda.

### Chave da marca de contato

Cada alvo tem uma chave aleatória de 32 bytes por Workspace, na tabela `chave_de_marca` (migração `0017`), criada na primeira qualificação. A linha pode ser apagada, mas não alterada. A chave não vai a resposta, log, erro nem `repr`.

- Quem apaga o contato de um alvo chama `arm.chaves_de_marca.apagar(workspace_id, alvo_tipo, alvo_id)`. Sem a chave, as marcas antigas não se conferem mais: a leitura diz `referencia_mudou`, e requalificar cria outra chave.
- **Limite:** um backup feito antes ainda contém a chave apagada.
