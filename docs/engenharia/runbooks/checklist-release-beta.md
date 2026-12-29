# Checklist de release do Beta

Este é o modelo. Para usar, copie o conteúdo para a issue do release e preencha lá: marque a caixa e escreva em `Resultado:` o que viu, com link ou saída. Não preencha neste arquivo e não cole dado real, chave ou nome de cliente. Item que não passou fica desmarcado, com o motivo.

Quem faz: **Tech Lead**, **DevOps**, **QA** ou **mantenedor** (a conta `RafaelMKn`). Os itens da seção [Decisões do mantenedor](#decisões-do-mantenedor) só acontecem depois da aprovação do mantenedor no GitHub. Preparar o resto não autoriza nenhum deles.

A versão do Beta é `v0.1.0` ([decisão](https://github.com/RafaelMKn/Sift/issues/57#issuecomment-8158520041)). Rode os comandos na raiz do clone, no commit candidato, com o [ambiente de desenvolvimento](../../../README.md#preparar-o-ambiente) instalado.

Use um terminal novo, sem as variáveis do [runbook de operação](operacao-beta.md#antes-de-começar). Os testes de implantação não as leem, mas `scripts/staging.sh` e `./subir.sh` leem.

```text
Versão (tag): v0.1.0
Commit (SHA completo):
Data:
Preenchido por:
```

## Escopo e qualidade

- [ ] **Marcos do Beta fechados.** Quem: Tech Lead. Como verificar: em [Milestones](https://github.com/RafaelMKn/Sift/milestones), P0 e M0 a M6 não têm issue aberta, salvo as que tratam deste release. O que ficou para depois está sem marco e com `pós-Beta:` no título.
  - Resultado:
- [ ] **Nenhuma decisão pendente bloqueia o release.** Quem: Tech Lead. Como verificar: a busca [`is:open label:needs-decision`](https://github.com/RafaelMKn/Sift/issues?q=is%3Aissue%20is%3Aopen%20label%3Aneeds-decision) está vazia, ou cada issue listada tem um comentário dizendo por que não bloqueia.
  - Resultado:
- [ ] **Jornada completa e bateria adversarial aprovadas.** Quem: QA. Como verificar: a jornada provada em duas partes, [#516](https://github.com/RafaelMKn/Sift/issues/516) (pela API) e [#56](https://github.com/RafaelMKn/Sift/issues/56) (pela tela), e a [#323](https://github.com/RafaelMKn/Sift/issues/323), todas fechadas por PR com a evidência dos testes.
  - Resultado:
- [ ] **Limites medidos.** Quem: DevOps. Como verificar: [#51](https://github.com/RafaelMKn/Sift/issues/51) fechada; no [runbook de operação](operacao-beta.md) e nas [notas da versão](notas-beta.md), todo número tem o link da medição de onde saiu. A [medição do orquestrador](../../coleta/medicao-orquestrador.md) usa amostra sintética: não vira recomendação de máquina nem meta, e o que não foi medido continua escrito como não medido.
  - Resultado:
- [ ] **Commit candidato verde.** Quem: QA. Como verificar: no commit candidato, as execuções do [CI](https://github.com/RafaelMKn/Sift/actions/workflows/ci.yml) e do [E2E](https://github.com/RafaelMKn/Sift/actions/workflows/e2e.yml) na `main` terminaram com sucesso e sem etapa pulada: nos jobs `python`, `web` e `jornadas`, o resumo do verificador mostra `0 PULADO`. A página `https://github.com/RafaelMKn/Sift/commit/<SHA>/checks` não tem check vermelho. O QA confere as execuções, sem repetir a bateria. O CI não roda na `main` num commit que só muda `docs/`. Se o candidato só muda `docs/` em relação a um commit anterior da `main` com o CI verde, vale o CI desse commit, com o E2E do próprio candidato: anote no `Resultado:` o SHA desse commit e a saída de `git diff --name-only <SHA com o CI> <SHA candidato>`. Se mudar qualquer arquivo fora de `docs/`, o CI precisa passar no próprio candidato. Se ele não rodar, porque a mudança fora de `docs/` está só em `.githooks/`, `.semgrep/` ou `experiments/`, pastas que o [`ci.yml`](../../../.github/workflows/ci.yml) não vigia na `main`, escolha outro commit candidato.
  - Resultado:
- [ ] **Versão do pacote igual à tag.** Quem: DevOps, antes da tag. Como verificar: `grep -m1 '^version' pyproject.toml`, `grep -m1 '"version"' web/package.json` e `grep -n '"version"' docs/api/openapi.json` mostram `0.1.0`; em 28/12/2026 os três já dizem isso. Se algum divergir, corrija por PR antes da tag. O número do `pyproject.toml` é gravado como `versao_codigo` em cada rodada.
  - Resultado:
- [ ] **Aviso de IA em dia.** Quem: DevOps, por PR antes da tag. Como verificar: `git grep -n proposicao_ia -- src/raio_x/execucao` mostra a análise chamando o gerador de hipótese, e a seção [Configurar a IA](../../instalacao.md#configurar-a-ia) diz o mesmo que o commit candidato faz: a hipótese é escrita pela análise, só com a Anthropic, depois de uma investigação, que só anda com a leitura de sites ligada. Confira também a proposta de cliente ideal pelo histórico: `git grep -n -A3 'def ia_configurada' -- src/raio_x/cli.py` mostra que ela exige a Anthropic, `grep -n '"limite_de_tokens"' src/raio_x/icp_historico/parametros.json` mostra o teto de tokens por pedido, e a seção diz as duas coisas e que o pedido só sai depois da confirmação na tela.
  - Resultado:

## Segurança e dados

- [ ] **Sem segredo no histórico.** Quem: QA. Como verificar: `bash verificar.d/py-sec-gitleaks.sh` sai com 0 num clone com histórico completo.
  - Resultado:
- [ ] **Dependências e código sem alerta aberto.** Quem: DevOps. Como verificar: a última execução do workflow [Segurança](https://github.com/RafaelMKn/Sift/actions/workflows/seguranca.yml) na `main` está verde e é posterior à última mudança de dependência. Se não for, dispare o workflow à mão.
  - Resultado:
- [ ] **Só domínios reservados nos testes.** Quem: QA. Como verificar: `.venv/bin/pytest -q tests/engenharia/test_dominios_reservados.py` passa.
  - Resultado:
- [ ] **Só as fontes permitidas.** Quem: QA. Como verificar: `.venv/bin/pytest -q tests/pistas/test_politica_direitos.py` passa, o que prova que os direitos no código seguem o [manifesto de fontes](../../coleta/politicas-fontes.md). Fonte de prioridade P1 indisponível não impede o release se os gates estiverem satisfeitos.
  - Resultado:
- [ ] **Aviso ao operador nas notas.** Quem: DevOps. Como verificar: as [notas da versão](notas-beta.md), que viram o texto do release, trazem as duas frases da [política de fontes](operacao-beta.md#política-de-fontes-em-resumo) (termos de uso e coleta só HTTP), o link de [arquivos antigos com razão social e CPF](operacao-beta.md#arquivos-antigos-com-razão-social-e-cpf) e a informação de que a instalação foi ensaiada só em Linux.
  - Resultado:
- [ ] **Regras da exclusão de contato.** Quem: Tech Lead. Como verificar: antes da tag, as regras da exclusão de contato ([#562](https://github.com/RafaelMKn/Sift/issues/562)) estão no commit candidato e a issue está fechada como concluída.
  - Resultado:

## Marca, licença e atribuições

- [ ] **Texto da licença íntegro.** Quem: DevOps. Como verificar: `curl -fsSL https://www.gnu.org/licenses/agpl-3.0.txt | diff - LICENSE` não mostra diferença, e `grep -n 'AGPL-3.0' README.md` acha a seção Licença.
  - Resultado:
- [ ] **Licença declarada nos pacotes.** Quem: DevOps. A declaração já está no repositório desde a [#435](https://github.com/RafaelMKn/Sift/issues/435); confira no commit candidato. Como verificar: `grep -nE '^license' pyproject.toml` e `grep -n '"license"' web/package.json` mostram `AGPL-3.0-only`, o que o `README.md` declara ("v3.0", sem "ou posterior").
  - Resultado:
- [ ] **Código-fonte ao alcance de quem usa.** Quem: DevOps. Como verificar: o [runbook de operação](operacao-beta.md#antes-de-começar) mantém o Beta local, em `127.0.0.1`. Se alguém for servir uma versão **modificada** a outras pessoas pela rede, a seção 13 da AGPL-3.0 exige oferecer a elas o código dessa versão, e hoje a interface não tem esse link (`git grep -n 'github.com/RafaelMKn/Sift' -- web/src` não acha nada). O código-fonte na página do release se confere depois da tag, em [Release conferido](#depois-de-publicar).
  - Resultado:
- [ ] **Licenças das dependências revistas.** Quem: DevOps lista; dúvida jurídica vai ao mantenedor. Como verificar: rode o [bloco de licenças](#listar-as-licenças-das-dependências) e confira cada licença nova desde o release anterior. Pacote sem licença declarada se confere na página dele. Depois compile a interface com `(cd web && npm ci && npm run build)` e confira o arquivo que o pacote leva: `grep '^## ' web/dist/LICENCAS-DE-TERCEIROS.md` lista os pacotes do npm que entram na interface e a Public Suffix List, com versão e licença. No arquivo, cada pacote traz o texto da licença, e a lista traz o aviso do cabeçalho e onde está o código-fonte.
  - Resultado:
- [ ] **Atribuição da Receita Federal.** Quem: QA. Como verificar: `sift catalogo situacao --raiz <raiz do catálogo>` mostra, na tabela da RFB, `atribuicao` igual a "Fonte: Receita Federal do Brasil, dados abertos do CNPJ", e o `LICENCAS.md` da versão do catálogo repete o texto. A versão da licença Creative Commons ainda está a confirmar ([pergunta P1](../../coleta/politicas-fontes.md#perguntas-a-confirmar)).
  - Resultado:
- [ ] **Atribuição do OpenStreetMap.** Quem: QA. Como verificar: o mesmo comando mostra, na tabela do OSM, a licença ODbL e, em `atribuicao`, o [texto decidido](../../coleta/politicas-fontes.md#atribuição-do-openstreetmap-p2) ([#531](https://github.com/RafaelMKn/Sift/issues/531)), e o `LICENCAS.md` da versão do catálogo repete o texto. Na exportação, ele sai como em [Atribuição das fontes](../exportacao.md#atribuição-das-fontes).
  - Resultado:
- [ ] **Exportação com atribuição.** Quem: QA. Como verificar: no commit candidato, passam os testes de três partes. A entrega pelas rotas e pela tela ([#332](https://github.com/RafaelMKn/Sift/issues/332)): `.venv/bin/pytest -q tests/test_web_exportacoes.py` e `(cd web && npx vitest run src/exportacoes/ExportarLista.test.tsx)`. O crédito das fontes ([#520](https://github.com/RafaelMKn/Sift/issues/520)): `.venv/bin/pytest -q tests/exportacao/test_atribuicao_das_fontes.py`. Contato e endereço em texto livre ([#463](https://github.com/RafaelMKn/Sift/issues/463) e [#518](https://github.com/RafaelMKn/Sift/issues/518)): `.venv/bin/pytest -q tests/exportacao/test_issue_463_contato.py tests/exportacao/test_issue_463_endereco.py tests/exportacao/test_issue_518_entrada_numerica.py`. Depois exporte com dados sintéticos pela tela (abra a lista e use **Exportar CSV**) ou pelas [rotas](../exportacao.md#rotas) e abra o arquivo: se ele leva campo da RFB ou do OSM, a coluna [`atribuicao`](../exportacao.md#atribuição-das-fontes) traz o crédito de cada fonte e, entre parênteses, as colunas que vieram dela, e os campos do OSM saem sob a ODbL ([decisões 3 e 4](../../coleta/politicas-fontes.md#decisões-registradas)). A coluna `fonte`, com o endereço da página e o horário da coleta, não é o crédito. No piloto, valem também os dois itens sobre o arquivo em [Antes do piloto](#antes-do-piloto).
  - Resultado:
- [ ] **Nome e identidade.** Quem: QA. Como verificar: `.venv/bin/pytest -q tests/test_identidade_sift.py` e `(cd web && npx vitest run src/styles/contrato-css.test.ts)` passam (nome Sift no pacote e nenhum nome antigo na interface). O título da página e o cabeçalho dizem Sift.
  - Resultado:
- [ ] **Uso da marca.** Quem: Tech Lead. Como verificar: a [decisão registrada na #57](https://github.com/RafaelMKn/Sift/issues/57#issuecomment-8128032724) diz que o Beta sai sem regra de uso do nome Sift e do símbolo. A AGPL-3.0 cobre o código; o repositório não tem política de marca. Conferir o registro do nome antes de divulgar o produto fica para depois do Beta.
  - Resultado:
- [ ] **Fontes tipográficas.** Quem: DevOps. Como verificar: `git ls-files | grep -iE '\.(woff2?|ttf|otf)$'` não acha nada, ou cada arquivo achado tem a licença ao lado. Hoje a interface pede a Outfit ao Google Fonts e nenhuma fonte é distribuída no repositório.
  - Resultado:

## Operação ensaiada

Tudo com dados sintéticos, no commit candidato, num terminal novo em que o `HOME` e a pasta atual são uma pasta temporária vazia:

```bash
ENSAIO="$(mktemp -d)" && cd "$ENSAIO" && export HOME="$ENSAIO"
pwd; echo ~
```

Só continue se as duas linhas mostrarem a mesma pasta temporária. Assim, o `git clone` da instalação, o `~` dos comandos e as variáveis do runbook não alcançam o clone nem a instalação de verdade. O [staging](staging.md) também serve, em outro terminal: ele lê as mesmas variáveis.

No fim, pare a aplicação, apague a pasta, que tem cópias dos dados do ensaio, e feche o terminal:

```bash
cd / && rm -rf -- "${ENSAIO:?}"
```

- [ ] **Instalação do zero.** Quem: DevOps. Como verificar: siga a [instalação](../../instalacao.md) num `HOME` vazio; `/api/status` responde e `/` devolve `200`.
  - Resultado:
- [ ] **Backup e restauração.** Quem: DevOps. Como verificar: siga [Fazer backup](operacao-beta.md#fazer-backup) e [Restaurar](operacao-beta.md#restaurar); o resultado esperado é `Restaurado em:`, e ele basta. O bloco de conferência é opcional, só no Linux e só para cópia sem página de site vencida; nela, imprime `igual`. Com página vencida na cópia, a conferência é `"$SIFT" retencao-paginas --saida "$SAIDA" --workspace beta --simular` ([detalhes](restore.md#restaurar-saida)).
  - Resultado:
- [ ] **Atualização e volta de versão.** Quem: DevOps. Como verificar: num clone temporário, crie duas tags locais (sem enviar). Implante a primeira, suba e pare. Implante a segunda, suba-a sobre os mesmos dados e pare. Mude um dado e rode `scripts/reverter.sh`: `atual` volta à primeira, o dado volta ao valor anterior e a primeira versão sobe de novo. Se a segunda traz migração nova, a tabela `schema_migracao`, lida numa cópia de `saida/banco/`, ganha a migração quando a segunda sobe e a perde depois da reversão.
  - Resultado:
- [ ] **Implantação que falha não derruba a versão ativa.** Quem: DevOps. Como verificar: `.venv/bin/pytest -q tests/engenharia/test_ef_17_release_rollback.py` passa.
  - Resultado:
- [ ] **Caminho de volta combinado.** Quem: DevOps. Como verificar: a issue do release diz qual versão e qual backup valem se algo der errado. No primeiro release não há versão anterior: o caminho é restaurar o backup e voltar ao clone.
  - Resultado:
- [ ] **Exclusão de contato ensaiada.** Quem: QA. Como verificar: com um contato sintético, siga [Apagar um contato](operacao-beta.md#apagar-um-contato): faça um backup, apague, restaure esse backup numa pasta de ensaio e, antes de subir, apague de novo nela. A segunda vez termina em `Exclusão concluída.`, e uma nova simulação diz `O alvo já está excluído: nada mudou.`
  - Resultado:

## Decisões do mantenedor

Cada item precisa de um comentário ou aprovação da conta `RafaelMKn`, escrito pelo mantenedor e não por agente. Sem isso, pare aqui.

> **Enviar a tag publica o release na hora, sem rascunho.** Antes de criar ou enviar qualquer tag, feche as seções anteriores, a aprovação da versão e a prova com IA real, que a [#513](https://github.com/RafaelMKn/Sift/issues/513) pede antes da tag.

- [ ] **Aprovar a versão, o commit e as notas.** Quem: mantenedor. Como verificar: antes de pedir a aprovação, `grep -n 'Pendente da rodada final' docs/engenharia/runbooks/notas-beta.md` não mostra nada no commit candidato. Depois, link do comentário do mantenedor citando `v0.1.0` e o SHA, com as [notas da versão](notas-beta.md) lidas nesse commit. A aprovação cobre também pôr esse texto no release, no lugar das notas automáticas, depois da tag.
  - Resultado:
- [ ] **Provar com IA real.** Quem: mantenedor, na própria máquina e com a própria chave. Como verificar: siga a [#513](https://github.com/RafaelMKn/Sift/issues/513), que traz o comando dos testes `llm` e a consulta real, e registre lá o resultado. A chave precisa estar no ambiente do terminal: só no `.env` não basta para todos os testes. A consulta que lê um site real espera a [primeira leitura](#primeira-leitura-real-de-um-site) e usa uma pasta de dados separada, fora do clone e apagada no fim; o passo a passo está na #513.
  - Resultado:
- [ ] **Criar a tag, o que já publica o release.** Quem: mantenedor, ou quem o mantenedor autorizar por escrito. O envio da tag dispara o workflow [Release](../../../.github/workflows/release.yml), que cria o release na hora, sem rascunho ([passo a passo](release.md#gerar-o-release)). Como verificar: `git ls-remote --tags origin v0.1.0` mostra o SHA aprovado.
  - Resultado:
- [ ] **Implantar na máquina de operação (deploy).** Quem: mantenedor. Como verificar: `readlink ~/.local/share/sift-local/atual` mostra a tag e `/api/status` responde.
  - Resultado:
- [ ] **Fazer a carga real do catálogo.** Quem: o mantenedor decide. Como verificar: [#313](https://github.com/RafaelMKn/Sift/issues/313) (máscara de CPF) e [#562](https://github.com/RafaelMKn/Sift/issues/562) (regras da exclusão de contato) fechadas antes; decisão e resultado registrados na [#116](https://github.com/RafaelMKn/Sift/issues/116).
  - Resultado:
- [ ] **Catálogo copiado e ligado.** Quem: mantenedor, na máquina de uso, depois da carga real. Como verificar: siga [Catálogo de empresas](../../instalacao.md#catálogo-de-empresas): `sift catalogo situacao` passa na cópia, o `.env` tem `SIFT_CATALOGO_RAIZ` com caminho absoluto e a busca devolve empresas. O pacote e o SHA-256 ficam guardados à parte, porque o backup não cobre o catálogo.
  - Resultado:
- [ ] **Usar dados reais no piloto.** Quem: mantenedor. Como verificar: link do comentário do mantenedor. Dado real não entra no repositório, em issue nem neste checklist.
  - Resultado:

## Leitura real, piloto e dado real

Cada bloco vale no momento do seu título, mesmo que a tag já exista. A leitura de sites na investigação vem desligada. A **Consulta** e o envio na **Fila** leem o site na hora, com ela ligada ou não.

### Primeira leitura real de um site

- [ ] **Pré-requisitos fechados.** Quem: Tech Lead. Valem para qualquer caminho que leia um site real: a investigação, a **Consulta** e a **Fila**. Como verificar: [#457](https://github.com/RafaelMKn/Sift/issues/457), [#458](https://github.com/RafaelMKn/Sift/issues/458), [#459](https://github.com/RafaelMKn/Sift/issues/459), [#467](https://github.com/RafaelMKn/Sift/issues/467), [#470](https://github.com/RafaelMKn/Sift/issues/470), [#475](https://github.com/RafaelMKn/Sift/issues/475), [#485](https://github.com/RafaelMKn/Sift/issues/485), [#489](https://github.com/RafaelMKn/Sift/issues/489), [#495](https://github.com/RafaelMKn/Sift/issues/495), [#332](https://github.com/RafaelMKn/Sift/issues/332), [#463](https://github.com/RafaelMKn/Sift/issues/463), [#518](https://github.com/RafaelMKn/Sift/issues/518), [#529](https://github.com/RafaelMKn/Sift/issues/529) e [#530](https://github.com/RafaelMKn/Sift/issues/530) fechadas como concluídas, com a correção no commit em uso (o clone da prova ou a versão implantada). Regra esperada das duas últimas: contato bloqueado não sai no nome de empresa em nenhuma resposta da base, e a busca não confirma o que foi escondido (#529); a fila e a loja aplicam a mesma regra de bloqueio (#530). As regras da exclusão de contato ([#562](https://github.com/RafaelMKn/Sift/issues/562)) também precisam estar concluídas e no commit em uso.
  - Resultado:
- [ ] **Ligar a leitura.** Quem: mantenedor. Como verificar: siga [Ligar e desligar a leitura de sites](operacao-beta.md#ligar-e-desligar-a-leitura-de-sites) e reinicie.
  - Resultado:
- [ ] **Primeira leitura de um site real.** Quem: mantenedor, como prova manual, num site que o mantenedor pode ler. Como verificar: a investigação termina; anote o que viu, sem endereço, nome ou outro dado do site.
  - Resultado:
- [ ] **Desligar a leitura.** Quem: mantenedor. Como verificar: antes, espere terminar a investigação que está lendo, ou, se ela foi interrompida, suba com a leitura ligada e deixe terminar. Então siga o mesmo trecho para desligar; depois de reiniciar, uma investigação nova fica na fila.
  - Resultado:

### Antes do piloto

- [ ] **Lista grande e exportação prontas.** Quem: Tech Lead. Como verificar: [#471](https://github.com/RafaelMKn/Sift/issues/471), [#499](https://github.com/RafaelMKn/Sift/issues/499), [#509](https://github.com/RafaelMKn/Sift/issues/509), [#514](https://github.com/RafaelMKn/Sift/issues/514) e [#520](https://github.com/RafaelMKn/Sift/issues/520) concluídas, e o [runbook de operação](operacao-beta.md#durante-o-piloto) informa os tempos medidos na #471 com cem e com mil empresas numa prospecção, com o link da medição.
  - Resultado:
- [ ] **Prévia da estratégia medida.** Quem: DevOps, na máquina de uso. Como verificar: o ambiente instalado por `./subir.sh`, `.\subir.ps1` ou `scripts/implantar.sh` já traz o pytest: não é preciso instalar nada a mais. Sem outro trabalho pesado rodando, num terminal novo, sem as variáveis do [runbook](operacao-beta.md#antes-de-começar), entre na pasta instalada (a raiz do clone ou, na implantação por tag, `~/.local/share/sift-local/atual`) e rode `SIFT_MEDIR_PREVIA=1 .venv/bin/pytest -n0 -s tests/investigacao/test_previa_de_rascunho.py -k medicao_da_previa`. No Windows esse teste ainda não roda, porque usa `os.getloadavg`, que só existe em Unix: se a máquina de uso for Windows, o Tech Lead decide como medir antes do piloto. Ele usa 200 empresas sintéticas e uma oferta, e imprime três medições com 50 pares (empresa e oferta) e três com 200. Se a mediana do `relógio` nas três com 200 passar de 2 s, `TETO_DA_PREVIA` volta a 50, por PR, antes do piloto ([decisão](https://github.com/RafaelMKn/Sift/issues/499#issuecomment-8140534454)).
  - Resultado:
- [ ] **Subida no Windows provada.** Quem: DevOps, na prova manual do piloto. Como verificar: na máquina Windows de quem vai usar, o log de `.\subir.ps1 -SemNavegador` mostra o servidor no ar, `/api/status` responde e nenhum `.env` vazio é criado numa versão instalada (pasta com `.implantacao`).
  - Resultado:
- [ ] **Primeira exportação medida.** Quem: quem exportar. Como verificar: na primeira exportação na máquina de uso, anote quantos Leads ela teve, quanto levou a prévia (de **Exportar CSV** até ela aparecer) e quanto levou o arquivo (de **Gerar e baixar** até ele chegar). A referência é até 2 s em cada um, com 100 Leads ([#509](https://github.com/RafaelMKn/Sift/issues/509)).
  - Resultado:
- [ ] **Arquivo exportado conferido.** Quem: quem exportar. Como verificar: antes de usar ou compartilhar o arquivo, leia as colunas de texto livre, inclusive o nome (`nome`, `segmento`, `hipotese`, `pergunta`, `evidencia` e `fonte`; veja [Arquivo](../exportacao.md#arquivo)). Contato ou endereço que passou se anota só como contagem, por arquivo, sem copiar o dado.
  - Resultado:
- [ ] **Uso do arquivo exportado.** Quem: quem exportar. Como verificar: no piloto, o arquivo é para uso próprio. Antes de entregar a outra pessoa, confira o conteúdo, como no item acima, e o crédito das fontes na coluna [`atribuicao`](../exportacao.md#atribuição-das-fontes).
  - Resultado:

### Antes do primeiro dado real

- [ ] **Apagar um contato e os backups antigos.** Quem: QA. Como verificar: [#477](https://github.com/RafaelMKn/Sift/issues/477) e [#562](https://github.com/RafaelMKn/Sift/issues/562) fechadas como concluídas; no commit implantado, `.venv/bin/pytest -q tests/persistencia_sqlite/test_exclusao_de_contato_477*.py tests/investigacao/test_issue_477_*.py tests/investigacao/test_issue_562_*.py` passa; e o [runbook de operação](operacao-beta.md#apagar-um-contato) diz como apagar o contato e o que fazer com os backups antigos.
  - Resultado:

## Depois de publicar

- [ ] **Release conferido.** Quem: DevOps. Como verificar: o workflow `Release` está verde e a [página do release](https://github.com/RafaelMKn/Sift/releases) traz o `web-dist.tar.gz` e oferece o código-fonte da tag. No `web-dist.tar.gz` baixado dali, `tar -tzf web-dist.tar.gz | grep LICENCAS` mostra `dist/LICENCAS-DE-TERCEIROS.md`. O release nasce só com as notas automáticas. Logo depois da tag, dentro da mesma autorização do mantenedor no GitHub, o DevOps gera o [texto das notas](#texto-das-notas-para-o-release), abre o release na página, escolhe **Edit**, troca as notas automáticas por esse texto e salva. Sem essa autorização, ninguém mexe no release. No fim, a página mostra o texto aprovado, que chama o produto de Sift, com os links abrindo, e não marca o release como pré-release, porque `v0.1.0` não tem sufixo.
  - Resultado:
- [ ] **Guia atualizado.** Quem: DevOps, por PR. Como verificar: a [instalação](../../instalacao.md#escolher-o-modo) deixou de dizer que não há tag.
  - Resultado:
- [ ] **Primeiro backup guardado fora da máquina.** Quem: mantenedor. Como verificar: o arquivo restaura numa pasta vazia ([ensaio](operacao-beta.md#restaurar)).
  - Resultado:

Se algo der errado depois do deploy, siga [Voltar de versão](operacao-beta.md#voltar-de-versão). Tag publicada não se move nem se reaproveita: corrija por PR e lance outra versão.

## Texto das notas para o release

Na raiz do clone, no commit da tag, este bloco grava num arquivo temporário o texto das [notas da versão](notas-beta.md), com os links completos para os arquivos da `v0.1.0`, e mostra o caminho do arquivo:

```bash
NOTAS="$(mktemp)"
python3 -I - > "$NOTAS" <<'PY'
import posixpath, re

pasta = "docs/engenharia/runbooks"
base = "https://github.com/RafaelMKn/Sift/blob/v0.1.0/"

def absoluto(m):
    alvo = m.group(1)
    if alvo.startswith("https://"):
        return m.group(0)
    caminho, marca, ancora = alvo.partition("#")
    destino = posixpath.normpath(posixpath.join(pasta, caminho or "notas-beta.md"))
    return f"]({base}{destino}{marca}{ancora})"

with open(f"{pasta}/notas-beta.md", encoding="utf-8") as f:
    print(re.sub(r"\]\(([^)]+)\)", absoluto, f.read()), end="")
PY
echo "$NOTAS"
```

## Listar as licenças das dependências

```bash
.venv/bin/python - <<'PY'
from importlib.metadata import distributions
for d in sorted(distributions(), key=lambda d: d.metadata["Name"].lower()):
    m = d.metadata
    classes = [c.split(" :: ")[-1] for c in m.get_all("Classifier", []) if c.startswith("License")]
    texto = (m.get("License") or "").strip().splitlines()[:1]
    print(m["Name"], "|", m.get("License-Expression") or "; ".join(classes) or "".join(texto) or "NÃO DECLARADA")
PY
node -e 'const p=require("./web/package-lock.json").packages;for(const[k,v]of Object.entries(p))if(k)console.log(k.replace(/^.*node_modules\//,""),"|",v.license||"NÃO DECLARADA")' | sort -u
```
