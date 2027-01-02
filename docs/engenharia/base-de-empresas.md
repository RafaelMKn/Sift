# Base de empresas e página de identidade (#322)

Parte 1 da [#45](https://github.com/RafaelMKn/Sift/issues/45). Mostra o que está gravado sobre cada Empresa do Workspace, com a fonte e a data de cada valor. As afirmações, as oportunidades e a linha do tempo são o [dossiê](#dossiê-328) ([#328](https://github.com/RafaelMKn/Sift/issues/328)).

| Peça | Onde |
| --- | --- |
| Leitura do banco | `raio_x.db.sqlite_empresas` (`ler_base`, `ler_empresa`) |
| Filtro, ordem, página e estado de cada valor | [`raio_x.web.empresas_leitura`](../../src/raio_x/web/empresas_leitura.py), funções puras |
| Rotas | [`raio_x.web.empresas`](../../src/raio_x/web/empresas.py) |
| Ligação | `raio_x.cli.ligar_empresas`: a `web` não importa `db` |
| Telas | `/empresas` e `/empresas/:id`, em `web/src/empresas/`, `web/src/pages/Empresas.tsx` e `web/src/pages/Empresa.tsx` |

As duas rotas da identidade e a de leitura do dossiê fazem apenas `SELECT`. Abrir o banco cria os arquivos e aplica as migrações pendentes, como nas outras ligações do `raio-x web`. Não há índice nem migração nova.

## O que chega à base hoje

O `raio-x web` lê o banco da pasta de saída, e um Lead carregado por `raio_x.migracao_beta.migrar` aparece na lista e na página (`tests/empresas_web/test_empresas_ligacao.py`). Mas, em 23/12/2026, falta quem grave no uso normal:

- em `src/`, a única chamada que cria Company é a da carga `raio_x.migracao_beta`, e nenhum comando nem rota chama `migrar`;
- a consulta avulsa, o lote e a prospecção não criam Company: a base continua vazia depois deles.

Até essa ligação existir, a tela de uma instalação nova abre com "Nenhuma empresa na base ainda". Uma Company migrada tem como nome o domínio (ou a origem e o id do Lead) e não tem CNPJ, unidade nem apelido. O contato migrado sem alvo não aparece, porque nada o liga à empresa.

## Rotas

`GET /api/empresas` devolve uma página: `itens`, `proximo`, `total` (atendem aos filtros), `total_na_base` e `opcoes` (os valores que existem na base inteira). `GET /api/empresas/{company_id}` devolve a identidade, as unidades, os apelidos, os recursos e os contatos. O formato completo está no [OpenAPI](../api/openapi.json). A página do dados.gov.br de onde vem o [cadastro](alvo-e-cadastro.md) não entra nos recursos, porque é a origem do dado e não um site da empresa; o valor do cadastro continua com a fonte e a data.

| Parâmetro | Regra |
| --- | --- |
| `q` | todas as palavras no nome ou num mesmo apelido, sem acento nem caixa; escrito só com dígitos e pontuação de CNPJ, também procura o começo do CNPJ. O que o [contato bloqueado](#nome-com-contato-bloqueado-463-529) esconde não é procurado |
| `uf` | sigla de um estado ou do DF; outra sigla é `filtro_invalido` |
| `municipio`, `situacao` | valor inteiro, sem acento nem caixa |
| `origem` | código de `opcoes.origens`: a fonte da leitura, `site` quando a fonte é o endereço de uma página, ou `migracao_beta` |
| `tamanho` | de 1 a 100; padrão 25 |
| `apos` | o `proximo` da página anterior |

- Os filtros combinam com E, e cada um vale até 200 caracteres. UF, município e situação olham a Empresa e as Unidades, cada filtro por si: `uf=SP` com `municipio=Niterói` encontra a empresa que tem uma unidade em SP e outra em Niterói.
- A ordem é por nome (sem acento nem caixa) e `company_id`; o nome oculto por [contato bloqueado](#nome-com-contato-bloqueado-463-529) entra pelo texto de substituição. A página seguinte começa depois da posição do último item entregue, então uma empresa incluída no meio não repete nem pula as que já existiam. A que entrar antes dessa posição só aparece ao recomeçar, e a tela avisa.
- O Workspace é do servidor. A empresa de outro Workspace responde o mesmo 404 de uma que não existe.
- Erro sai como `{"detail": {"codigo", "mensagem"}}`, sem repetir o pedido: 422 `filtro_invalido`, `cursor_invalido` ou `parametro_invalido`; 404 `empresa_inexistente`; 503 `empresas_indisponiveis` (app sem a ligação) ou `banco_ocupado`; 500 `leitura_falhou`.

Na identidade, quando a empresa tem mais de um valor de situação, município ou UF, a tela diz de qual unidade é cada um; o valor que nenhuma unidade tem aparece como "Empresa". Ao abrir a empresa, o foco vai para o título e o título da aba traz o nome já mascarado.

## Dossiê (#328)

| Rota | O que faz |
| --- | --- |
| `GET /api/empresas/{company_id}/dossie` | afirmações com a Evidência de cada uma, oportunidades por oferta com Fit e briefing, as investigações da empresa e a linha do tempo delas, os gates por oferta e a cobertura por rubrica |
| `POST /api/empresas/{company_id}/oportunidades/{oportunidade_id}/briefing` | grava uma versão nova do briefing, com autor e motivo; devolve o dossiê |

A montagem está em [`raio_x.web.empresas_dossie`](../../src/raio_x/web/empresas_dossie.py) e usa os serviços de [Evidência](evidencias.md) e [oportunidades](oportunidades.md). Todo texto gravado (hipótese, pergunta, trecho, edição) é texto simples: a tela não cria elemento nem link a partir dele. Só o endereço de origem da Evidência vira link, e só `http` e `https`.

- **Evidência restrita** (marcada no banco, ou de política que `fonte_restrita_por_politica` não libera) sai sem trecho e sem endereço. Afirmação apoiada só por fonte restrita sai sem valor, também nos fatos do briefing, e nenhuma Evidência dela sai com trecho ou endereço. Vale o apoio atual, o mesmo que dá o estado: página aberta que virou restrita oculta o valor, e a que voltou a ser aberta o mostra. Sem apoio atual, qualquer leitura restrita no histórico oculta. A Evidência oculta numa afirmação não sai com trecho nem endereço em outra que ela também apoie. A prova que uma coleta mais nova da mesma página substituiu sai com `substituida: true` (`sustenta` continua dizendo se o trecho apoia a afirmação), e a tela escreve isso ao lado dela.
- **Evidência da nota (#587):** `fit_criterios` traz a Evidência de cada critério `atende` ou `nao_atende`, e `fit_evidencias`, as que a nota cita, ligadas ou não a uma afirmação, inclusive nas análises antigas. Valem as mesmas regras de ocultação: política da fonte, Evidência restrita, endereço, contato bloqueado, trecho apagado e máscara de CPF. O que sai oculto numa afirmação sai oculto na nota, também quando a nota cita o mesmo trecho da mesma página com outro identificador. Oculta sai como restrita, sem trecho e sem endereço; `evidencia` nula fica só para `sem_informacao` e para a que não existe mais. Na nota, `sustenta` é sempre verdadeiro e `substituida`, falso. Cada Evidência e cada página são lidas uma vez por pedido.
- **Endereço (#457):** o dossiê segue a mesma regra da página (abaixo, em "Estado de cada valor"), pela mesma função e com o mesmo leitor. Quando ela oculta o endereço, toda afirmação de `endereco`, da Empresa ou de uma Unidade, sai como `restrito`, sem valor, com as provas sem trecho nem link, e o fato do briefing que a cita sai sem valor. O estado é `restrito` mesmo quando o motivo é o CPF mascarado. Uma Evidence que também apoia outra afirmação perde o trecho e o link nas duas; o valor da outra continua. Município, UF e as demais afirmações não mudam. A regra também lê os Claims de razão social, inclusive os da leitura de site (#458, abaixo), na hora de cada pedido. Quando a regra oculta o endereço, o texto que pareça trazê-lo também sai da resposta (#459, abaixo).
- **Endereço em texto livre (#459):** a função `raio_x.exportar.endereco.parece_endereco` decide, a mesma da [exportação](exportacao.md). Parece endereço o texto que traz um CEP, um logradouro (lista abaixo) ou um endereço guardado ou lido da Empresa ou de uma Unidade, inclusive de fonte restrita, comparado só por letras e números, sem caixa nem acento. Município, UF e bairro sozinhos não contam. No dossiê, e só quando a regra oculta o endereço, a afirmação cujo valor parece endereço sai como `restrito`, sem valor, com as provas sem trecho nem link; a prova cujo trecho ou link parece endereço sai sem os dois, em toda afirmação que ela apoia; hipótese, pergunta, autor, motivo e texto de edição, condição e contraindicação saem com o texto fixo "Texto oculto: pode conter o endereço.". O texto sai inteiro, sem recorte, e o que está gravado não muda. As formas reconhecidas e os limites aceitos estão abaixo e valem também para a exportação.
  Maiúsculas, minúsculas e acentos não mudam a decisão, e vale também para link. O que conta como logradouro (#459, #485, #463, #518):
  - **Tipo seguido de nome:** rua, avenida, travessa, alameda, praça, estrada, rodovia, largo, ladeira, viela, beco, servidão, bulevar ou esplanada, as abreviações `av`, `avda`, `trav`, `estr`, `rod`, `rodov`, `pça`, `pç`, `lgo`, `avn`, `aven` e `avd`, e `r.`, `al.`, `tv.`, `tvs.`, `pc.` e `tr.` com o ponto. `r` sem ponto também conta, quando o nome vem depois de espaço ou de outro sinal, menos `$` (preço), `.` e `&` ("R&S"). A palavra seguinte conta como nome, qualquer que seja: "loja de rua e site" também é ocultado.
  - **Separadores entre o tipo e o nome:** espaço e `. , ; : - _ / + = | · • * #`, aspas, parênteses, colchetes, chaves e qualquer outro sinal, também quando chegam como `&nbsp;`, `%2520` ou caractere invisível.
  - **Tipo que só conta com número:** via, vila, passagem, acesso, marginal, quadra, conjunto, parque, jardim, loteamento, lote, bloco, setor, chácara, sítio, fazenda, calçada, galeria, condomínio, edifício, trevo, contorno, anel, os plurais ruas, avenidas, travessas, alamedas e rodovias, e `vl`, `jd`, `cond`, `bl`, `conj`, `cj`, `cjto` e `qd`, com o número logo depois ou até oito palavras adiante. O ponto interrompe essa busca, salvo depois de palavra de até quatro letras, como "Dr.". Número colado a outras letras não conta ("24h", "4K"); com uma letra de a até f, como "5A", conta. Também contam "km" colado ("km12"), "s/n", `sn`, `S-N`, `s nº` e "sem número". Por isso "Vila Mariana" e "via WhatsApp" continuam visíveis, e "acesso por 30 dias" e "no setor há 15 anos" são ocultados.
  - **`al`, `tv`, `tvs`, `tr` e `pc` sem ponto, e `ed.` e `v.`:** pedem uma palavra e depois o número, na mesma distância. "TV aberta" e "TV 50" continuam visíveis.
  - **Rodovia:** `BR` seguido de três dígitos, também com "nº" ou "n.", ou de "km" e o número; a estadual só com a sigla da UF em maiúsculas e três dígitos, com espaço, hífen, barra ou nada entre eles ("SP-330"). Colada ao número não conta quando forma um destes nomes de produto: `MS365`, `RS232`, `RS422`, `RS485` e `PE100`.
  - **Outras escritas (#495):** `est.` antes de palavra; o tipo colado ao nome com maiúscula ("RuaSintetica"); quadra, conjunto, bloco, lote, setor, `qd`, `cj`, `cjto`, `conj` ou `bl` com uma letra maiúscula no lugar do número; `qd` e `cj` colados ao número; "Q. 5 L. 3", com ou sem os pontos; e os códigos de quadra de Brasília (`SQN`, `SHIS`, `QNA` e semelhantes).
  - **Unidade:** `apto`, `apartamento` ou `sala` seguidos do número, também com "nº".
  - **CEP:** com ou sem a palavra `CEP` (também "C.E.P." e "CEP nº"). Depois dela, os dígitos também podem vir separados por ponto ou espaço. Sem ela, vale o formato com hífen, ou cinco e três dígitos separados por espaço, sem outro número ao lado.
  - **Coluna `nome` da exportação (#495):** só nela, o `r` sem ponto conta apenas quando há número até oito palavras depois ou logo antes (#463); depois dele, contam também o ordinal ("45º") e o número de sete dígitos ou mais. "Grupo R Sintético" sai; "R Ficticia 12" não. As demais regras valem igual.
  - **Texto ilegível:** o que não se consegue decodificar conta como endereço e sai oculto, sem erro.
  - **Limites aceitos:** passam o endereço escrito sem tipo de logradouro, sem CEP e diferente dos guardados; os tipos e as unidades fora destas listas; oito dígitos soltos sem `CEP`; `al`, `tv`, `tvs`, `tr` e `pc` sem ponto e sem número; `ed` e `v` sem ponto; a rodovia estadual em minúsculas; o número por extenso; e o número depois do fim da frase ou a mais de oito palavras do tipo. Um endereço guardado com menos de 6 letras e números não entra na comparação. Excesso aceito: "sala" seguida de número é ocultada mesmo quando não é endereço.
- **Frescor:** política de fonte que a regra não sabe datar não vence a afirmação.
- **A edição vem desligada** (403 `edicao_indisponivel`): falta a prova de que o texto livre, o autor e o motivo podem ser apagados por registro, inclusive depois de restaurar uma cópia. A `cli` não a liga; só testes com dado sintético.
- **Investigações (#511):** `investigacoes` traz as 20 mais novas da empresa, da mais nova à mais antiga, e `investigacoes_total` quantas há, contadas na mesma consulta ([`raio_x.db.sqlite_dossie_investigacoes`](../../src/raio_x/db/sqlite_dossie_investigacoes.py)). A investigação se liga à empresa pela preparação da análise, pelo Lead migrado ou pela origem de uma Evidência; da atualização a consulta chega à original e, da original, às atualizações. `ana-` e `req-` ficam de fora. Falha ou cancelamento antes da análise não grava ligação: essa investigação só aparece quando é a original, ou uma atualização, de outra que está ligada.
  - `numero` é a ordem na empresa (1 é a mais antiga). `tipo` é `prospeccao`, `avulsa`, `atualizacao` ou `migrada`, e `estado` é o gravado. `prospecting_run_id` é nulo sem prospecção.
  - `original_id` é a investigação que o Atualizar aceita (ela mesma ou, na atualização, a original); nulo quando não há o que atualizar.
  - `data` é a criação e, na migrada, o início. Sem data, ou com data do legado fora da ISO 8601, sai nula e a investigação vai para o fim.
  - `descartes` conta as pistas descartadas ou negadas da investigação por `decisao` e `codigo`; sem registro, sai vazio.
- **Linha do tempo:** só os eventos `execucao_*` e `orquestracao_parada` das investigações listadas; `investigacao` é o `numero` delas. Ainda não há registro de descarte de afirmação.
  - Na tela (#492), cada investigação listada mostra número, tipo, estado, data e eventos. “Descarte” são as pistas descartadas ou negadas, por motivo e quantidade; sem registro, “não informado”. Sem data, “data não informada”. Com mais de 20 investigações, a tela diz quantas ficaram de fora, e avisa que a que falhou ou foi cancelada antes da análise pode não aparecer.
- **Gates (#431):** os oito gates de cada oferta, por unidade, como o serviço de qualificação os lê na hora do pedido, com o motivo e a ação que resolve. A tela só traduz o código: "Sem dado", "Pendente" e "Falhou" têm textos diferentes, e código desconhecido sai com texto neutro. O gate de bloqueios gravado como "Passou" aparece como "Bloqueio novo" quando há bloqueio ativo (`bloqueio_ativo`, abaixo) ou a situação é "Bloqueada", em qualquer situação do Lead, e a tela diz que o bloqueio foi criado depois da última avaliação e vale até ser desfeito (#492). Sem qualificação gravada, a tela diz isso. Outro Workspace não entra.
- **Confirmação do site (#373):** nos gates, cada unidade tem o bloco "Identidade do site", que lê `GET /api/confirmacoes-de-site` e só oferece os trechos dessa resposta. Quando pode confirmar, o cadastro (nome, município e UF) fica ao lado do site, e o botão só libera com trecho, nome e motivo; quando não pode, a tela diz por quê. Confirmar e desfazer releem o dossiê. Recusa porque a situação mudou mostra o motivo, relê e mantém o que a pessoa escreveu. Os gates gravados só mudam na [requalificação](gates-da-qualificacao.md#quando-qualifica), que roda no consumidor das investigações, ligado só com a leitura de sites (`--ler-sites`); enquanto o gate de identidade diverge, a tela avisa. O aviso diz quando os gates mudam (#492): com a leitura de sites ligada, em até 30 segundos; desligada, só depois de ligada; sem dar para saber, o texto cobre os dois casos. Sem confirmação vigente, ele aparece quando o gate está como "Passou" e ainda dá para confirmar, ou o impedimento é `leitura_vencida` ou `sem_trecho`. A ação dele continua "informar o site da empresa", porque o dossiê não traz `acao_adicional`.
- **Bloqueio ativo (#511):** cada linha de `gates` traz `bloqueio_ativo`, lido na hora do pedido: há bloqueio na empresa, na unidade, num domínio gravado da empresa, no domínio do site da análise ou num telefone ou e-mail do alvo (o valor lido e o vigente), pela conferência do gate de bloqueios. Contato ilegível não conta. Os gates seguem como foram gravados.
- **Cobertura por rubrica (#431):** sai do `tipo_negocio` gravado pela análise. Sem ele, a cobertura aparece como indisponível (`null`), nunca como zero.
- **Contato bloqueado (#431):** vale o bloqueio ativo de telefone, e-mail, empresa, unidade ou domínio do Workspace (a mesma leitura do #467 e #468), na página (`/api/empresas/{company_id}`) e no dossiê. O valor, a fonte e a prova não saem; a tela diz "Contato bloqueado". No texto livre, o contato é achado por `raio_x.exportar.BloqueadosNoTexto`, montada uma vez por pedido; com empresa, unidade ou domínio bloqueado, qualquer telefone ou e-mail conta. Texto livre que traz o contato bloqueado sai inteiro como "Texto oculto: contém contato bloqueado.". Com bloqueio ativo, telefone ou e-mail gravado que não dá para ler também fica oculto. Contato sem bloqueio continua.
- **Confirmação de site (#511, #499):** o nome e o motivo, no `GET` de antes de confirmar, no detalhe da investigação e na resposta de [desfazer](gates-da-qualificacao.md#confirmação-de-site-por-uma-pessoa-372), passam pela mesma regra do texto livre do dossiê (`empresas_dossie.texto_livre`), com todas as unidades: contato bloqueado sai oculto, texto com endereço também, quando a regra oculta o endereço, e o CPF sai mascarado. Sem o dossiê ligado, os dois não saem.
- **Só a empresa aberta:** o dossiê lê as oportunidades e as observações só da empresa pedida; o ranking não é lido.
- **Atualizar e Reanalisar (#492):** dois botões, cada um com a própria confirmação, que lê `GET /api/prospeccoes/{id}/investigacao` e confere o limite de novo no clique (se mudou, mostra o novo antes de enviar). Atualizar usa a rede: a pessoa escolhe a investigação original (uma por `original_id`, a mais nova marcada) e vê os limites de ações, dados e tokens, que são a sugestão da prospecção dividida pelas empresas dela; depois do pedido, há um link para a execução. Reanalisar não usa a rede e vale para a prospecção inteira: a tela diz quantas empresas e o limite de tokens antes de confirmar e depois oferece carregar o dossiê de novo, sem tela de progresso. Com a leitura de sites desligada, os dois ficam desligados, com o motivo. Sem investigação de prospecção listada (por exemplo, só migradas), não há botão, e a tela diz por quê.
- **Ainda indisponível, e a tela diz:** reputação (sem fonte).

## Estado de cada valor

| Estado | Quando | Na tela |
| --- | --- | --- |
| `ausente` | não há leitura nem valor gravado | "Não informado" |
| `restrito` | só há leitura de fonte restrita | "Restrito", com a fonte e a data, sem o valor (a API também não o envia) |
| `conflitante` | fontes diferentes com valores diferentes para a mesma Empresa ou Unidade, ou duas leituras do mesmo instante e fonte que divergem | "Conflitante", com todos os valores |
| `desatualizado` | as leituras mostradas passaram do prazo da [política de frescor](frescor.md) | o valor, com "Desatualizado" |
| `presente` | o resto | o valor |

- A leitura nova de uma fonte substitui a anterior da mesma fonte: mudança ao longo do tempo não é conflito. Unidades com valores diferentes também não são.
- Uma leitura livre sai da resposta quando há uma leitura **restrita** da mesma origem, do mesmo alvo e do mesmo campo, com data igual ou mais nova (#442). Vale para a lista, a página, os filtros, as opções, os contatos e a fonte do nome. Mesma origem: nas fontes de site, a mesma página; nas outras, ou sem a página, a mesma fonte. O mesmo valor lido por outra origem aberta continua, assim como a leitura aberta mais nova que a restrita. Nada é apagado do banco.
- A fonte é restrita quando o banco tem uma Evidence restrita sob a mesma política de fonte (`claim_evidence.restrita`), ou quando a política não permite repassar o dado ou é desconhecida (`fonte_restrita_por_politica`, #414). Os dados migrados do Beta (`legado-beta`) não são restritos.
- UF, município e situação vêm de leituras com alvo; nada é deduzido do endereço. Sem o nome do município, sai o código da fonte.
- O CNPJ e o endereço gravados na própria Empresa ou Unidade não têm fonte no banco. Se uma leitura mostra o mesmo valor, valem a fonte e a data dela; se não, a tela diz "Fonte não registrada" e a data de gravação (a exceção do endereço só com leitura restrita está abaixo). O mesmo vale para o nome.
- As datas da tela são o dia em UTC.
- O [mascaramento de CPF](mascara-cpf.md) protege os textos de nome, razão social, nome fantasia, apelido, endereço, contatos, fontes, recursos e opções de filtro. A busca usa nome e apelido já mascarados. O filtro de município compara o texto publicado. A busca pelo CNPJ continua disponível.
- Quando o nome da empresa ou qualquer razão social exibida contém a máscara fixa, o endereço de todas as unidades sai como `ausente`, com `leituras` vazias, mesmo que exista em mais de uma fonte. Município e UF continuam visíveis. Uma máscara apenas no nome fantasia ou em um apelido não aciona essa regra. Sem CPF no nome ou na razão social, e sem razão social restrita (abaixo), a regra não identifica o empresário individual.
- O endereço de todas as unidades também sai como `ausente` quando a Empresa ou uma Unidade tem leitura **restrita vigente** de razão social, mesmo que ela não apareça na resposta (#449). Vigente é a restrita sem leitura aberta mais nova da mesma origem. A razão social pode conter o CPF de uma pessoa e o valor restrito não sai do banco, então decide a existência da leitura. Município e UF continuam visíveis.
- O mesmo vale quando um Claim de razão social da Empresa ou de uma Unidade tem prova restrita vigente ou CPF no valor ou numa correção dele (#458). É onde a leitura de site grava a razão social: a observação dela não tem alvo, e a razão social não aparece na resposta. Basta uma prova restrita vigente, mesmo com outra aberta de outra página. Ela deixa de contar quando a mesma página (mesma origem) tem uma leitura aberta mais nova, sem CPF, que sustenta um Claim de razão social do mesmo alvo; o mesmo vale para o CPF, e no empate de data a regra oculta. Claim com CPF e sem prova oculta. A avaliação é na leitura, então a fonte que passa a restrita depois da coleta também conta. A regra só oculta: telefone, e-mail e endereço da leitura de site continuam fora da página.
- O apelido sai da página e da busca quando a leitura de nome, razão social ou nome fantasia mais nova da mesma fonte, para o mesmo alvo, é restrita; no empate de data vale a restrita (#449). A comparação é pela fonte, sem a página, porque o apelido não tem página. O nome principal da Empresa não muda por esta regra. Nada é apagado do banco.
- O endereço gravado na própria Unidade não aparece quando as leituras de endereço dela são só restritas: o campo sai `restrito`, com a fonte e a data (#449). Sem nenhuma leitura, continua como "Fonte não registrada".
- O campo de telefone preserva o número comercial reconhecido, mesmo que os verificadores coincidam com os de um CPF. Rótulo de CPF ou grafia de documento exige a máscara.

## Nome com contato bloqueado (#463, #529)

O nome da empresa que traz telefone, e-mail ou domínio bloqueado sai como "Texto oculto: contém contato bloqueado.", e o apelido que traz um sai na ficha com o mesmo texto e não é procurado; o apelido cuja origem traz um sai da ficha. Com a empresa ou uma unidade dela bloqueada, também por um domínio dela, conta como contato qualquer telefone ou e-mail, e qualquer número que a regra de contato da [exportação](exportacao.md) contaria. Nome sem contato continua visível, e o que está gravado não muda. Desfazer o bloqueio devolve o nome; bloqueio de outro Workspace não esconde.

- **Onde vale:** na ficha, na listagem e na busca, nas listas (pesquisa, histórico, acionáveis e bloqueios), na prévia e no detalhe da exportação e na prévia da estratégia. O dossiê não tem campo de nome: o texto livre dele segue a [mesma regra](#dossiê-328). No arquivo exportado, a coluna `nome` segue a regra da exportação e sai vazia, com `contato_no_texto`, quando traz um contato que não vai no arquivo.
- **Um lugar só:** ficha, listagem, listas e prévia da estratégia montam a regra com `raio_x.web.empresas_leitura.regras_de_contato`.
- **Busca e ordem:** procurar pelo conteúdo oculto não acha a empresa nem muda o total; o CNPJ e os outros nomes visíveis continuam achando. A ordem e o cursor usam o nome já substituído.
- **Consultas ao banco:** sem bloqueio ativo, nenhuma além da leitura dos bloqueios; com bloqueio, os domínios das empresas são lidos em lote, e a quantidade de consultas não cresce com o número de empresas.
- **Fora da regra:** a seleção da prospecção e a investigação mostram o nome da empresa como veio do catálogo público.
- **Limites aceitos:** passam o contato sem forma de telefone, de e-mail nem de domínio (perfil ou link de rede social, número por extenso) e o contato escrito numa forma que a leitura de contato em texto livre não reconhece.

## Limites

- Cada pedido lê a base inteira do Workspace e filtra em memória. Medido em 28/12/2026 no servidor do time (2 núcleos), com 10 leituras por empresa, pelo menor tempo de CPU de três pedidos:

  | Pedido | 1.000 empresas | 5.000 empresas |
  | --- | --- | --- |
  | Lista, sem bloqueio | 0,21 s | 1,00 s |
  | Lista, com um contato bloqueado | 0,30 s | 1,62 s |
  | Página de uma empresa, sem bloqueio | 32 ms | 201 ms |
  | Página de uma empresa, com um contato bloqueado | 46 ms | 343 ms |

  O teste cobra até 1 s na lista com 1.000 empresas e um bloqueio ativo; com 5.000, só mostra o tempo. O tempo cresce com a base; uma base muito maior pede filtro no SQL e índice. Para medir de novo, trocando o número de empresas:

  ```bash
  SIFT_MEDIR_EMPRESAS=1000 uv run pytest -n0 -s tests/empresas_web/test_issue_529_medicao.py
  ```
- A página da empresa mostra todas as unidades, sem paginação.
- Voltar da empresa para a lista mantém os filtros, mas recomeça da primeira página.

## Verificação

```bash
uv run pytest tests/empresas_web
npm --prefix web test -- empresas Empresa
./verificar.sh e2e
```
