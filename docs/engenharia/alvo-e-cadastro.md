# Alvo da análise e cadastro da RFB (#355)

Parte A da [#326](https://github.com/RafaelMKn/Sift/issues/326). Dois módulos de `raio_x.execucao` preparam a análise de um candidato aprovado: um diz de quem é a análise, o outro grava o cadastro da empresa como prova. Quem os chama é o executor da análise, das partes seguintes. Nenhuma migração, rota, comando ou tela entra aqui.

| Módulo em `raio_x.execucao` | O que tem |
| --- | --- |
| `alvo` | `resolver`: o candidato vira uma unidade (Establishment) ou uma empresa sem raiz (Company) |
| `cadastro` | `registrar`: uma linha da RFB vira SourceOccurrence, Snapshot, FieldObservation, Claim e Evidence. `leitura_do_catalogo`: a leitura que a `cli` injeta |

## Alvo

As escolhas do alvo e do cadastro estão na [decisão registrada na #355](https://github.com/RafaelMKn/Sift/issues/355#issuecomment-8004558718).

| Candidato | O que o site mostra | Alvo | Identidade |
| --- | --- | --- | --- |
| Com CNPJ | Não importa | A unidade desse CNPJ | `conhecida`, origem `candidato` |
| Sem CNPJ | Um CNPJ válido, e o cadastro dele é do mesmo município | A unidade desse CNPJ | `conhecida`, origem `site` |
| Sem CNPJ | Qualquer outra coisa | Uma empresa sem raiz | `desconhecida` |
| Com CNPJ, dele ou confirmado | Há mais de uma empresa com a raiz e a unidade ainda não existe | Nenhum: `ambiguo` | `desconhecida` |

- **Empresa.** É a que o `ResolvedorDeEmpresas` da [descoberta](discovery.md) encontrar. Se não houver, é criada com o id `emp-` mais o SHA-256 de `[workspace_id, raiz do CNPJ]`. A existência é conferida antes de registrar, porque filiais têm nomes diferentes e o mesmo id com outro nome é conflito.
- **Empresa sem raiz.** O id vem de `[workspace_id, fonte, chave do candidato]`. O CNPJ que o site mostra pode ser de quem fez o site, então sem a confirmação ele não é usado.
- **`ambiguo`.** Ninguém escolhe e nada é gravado.
- **Um CNPJ válido.** É a regra de `CnpjConfirmadoNoSite` ([investigação](investigacao.md#objetivo)): CNPJ com dígito verificador errado não conta. A marca `identidade_completa` da extração não é exigida, porque qualquer erro de HTML a apaga.
- **Nome.** O nome do candidato passa pela máscara de CPF e vira o nome da empresa nova e um apelido do alvo, com a fonte como origem. A empresa que já existe não muda de nome. Sem nome, a empresa nova usa a razão social confirmada, o domínio ou `fonte:chave`, nesta ordem, e não ganha apelido.
- **Fontes.** Candidato com uma fonte que o manifesto não autoriza para descoberta, como a BrasilAPI, é recusado antes de gravar.
- **Workspace.** `resolver` exige que o `ResolvedorDeEmpresas` pertença ao Workspace da execução. Se o vínculo divergir, lança `ExecucaoInvalida` antes de ler o cadastro ou consultar empresas.
- **Transação.** A conferência e o registro acontecem na mesma transação de escrita. Dois processos com o mesmo CNPJ, ou com duas filiais, chegam à mesma empresa. O cadastro é lido antes dela, para não segurar a trava do banco.

### Mesmo município

A UF diferente já reprova. Se o candidato traz o código do município, só o código decide. Sem o código, valem a UF e o nome juntos, sem diferença de acento ou caixa, porque há municípios homônimos em estados diferentes. Sem o que comparar, a identidade fica desconhecida.

### Por que a identidade ficou desconhecida

| `motivo` | Quando |
| --- | --- |
| `varias_empresas` | O alvo é `ambiguo` |
| `sem_cnpj_no_site` | As páginas não mostram CNPJ com dígitos verificadores corretos |
| `varios_cnpjs_no_site` | Mostram mais de um, mesmo que sejam filiais da mesma empresa |
| `fora_do_cadastro` | O CNPJ não está na versão do catálogo |
| `municipio_ausente` | O candidato não traz município, ou traz só o nome, sem a UF |
| `municipio_diferente` | O cadastro é de outro município |

## Cadastro

`registrar` lê uma linha por CNPJ, com [`VersaoCatalogo.por_cnpj`](catalogo.md#consultar). `execucao` não abre o catálogo: a leitura chega pronta, e a `cli` a monta com `leitura_do_catalogo(catalogo)` sobre uma versão aberta.

- **Snapshot.** É um JSON canônico (chaves em ordem alfabética, sem espaços, UTF-8) com uma lista fechada: `cnpj`, `razao_social`, `situacao_cadastral`, `cnae_principal`, `uf`, `municipio_codigo`, `municipio_nome` e `versao_fonte`. Nome fantasia, natureza jurídica, CNAEs secundários e posição ficam fora. Esta é a decisão que a [ADR 0010](../adr/0010-glossario-e-fronteiras-de-dominio.md) deixou para a primeira issue que gravasse uma leitura do catálogo: guardar só os campos extraídos, e não a entrada inteira.
- **Claims.** Um por campo, menos `versao_fonte`. O trecho da evidência é o par `"campo":"valor"` como está no JSON. Campo vazio fica `null` no Snapshot e não vira Claim.
- **Razão social.** Passa pela máscara de CPF de novo, embora o importador da RFB já a aplique.
- **Data.** A coleta é o primeiro dia do mês da fonte, em UTC, nunca o dia da leitura. Ler hoje o arquivo de dois meses atrás dá um Claim `desatualizado`. `versao_fonte` que não é um `AAAA-MM`, ou de um mês que ainda não começou, não grava nada.
- **Origem.** O recurso e a URL da evidência são a página do CNPJ no portal de dados abertos do governo (dados.gov.br), a mesma em todos os meses. O CNPJ entra na referência da ocorrência só como SHA-256. A [base de empresas](base-de-empresas.md) não lista essa página como recurso da empresa ([decisão na #355](https://github.com/RafaelMKn/Sift/issues/355#issuecomment-8004715575)). O tipo de recurso `entrada_de_catalogo`, que a ADR 0010 propõe, continua sem uso.
- **Alvo da observação.** É a unidade. O Snapshot é a linha de um único CNPJ, então a evidência resolve um só alvo, a condição da regra 3 da ADR 0010. Linha com CNPJ diferente do da unidade é recusada antes de gravar. A [base de empresas](base-de-empresas.md) lê UF, município e situação de leituras com alvo.
- **Repetição.** Na mesma execução, nada se duplica. Em outra execução, o mesmo Claim ganha mais uma evidência.
- **Só a RFB do catálogo.** `LinhaDoCadastro` recusa qualquer outra fonte. O que vem da consulta avulsa à BrasilAPI não é gravado.

| `situacao` | Quando | Grava |
| --- | --- | --- |
| `registrado` | A linha existe | Tudo, numa transação |
| `nao_encontrado` | O catálogo não tem o CNPJ | Nada |
| `versao_da_fonte_invalida` | A versão não diz um mês que já começou | Nada |
| `fonte_restrita` | A política de fontes não libera guardar o conteúdo | Nada |

## Privacidade

Nenhum log, erro ou `repr` destes módulos traz CNPJ, nome ou trecho. A representação de `LinhaDoCadastro` omite o estabelecimento e a versão da fonte, que pode conter texto livre. Se a leitura do cadastro falha, sai `CadastroIndisponivel`, com mensagem fixa e sem a exceção original, e o log `leitura_do_cadastro_falhou` leva só o tipo dela.

## Limitações

- O importador do OSM deixa o município vazio ([catálogo](catalogo.md#importador-do-osm-parte-3)). Por isso, hoje nenhum ponto do OSM chega a ser uma unidade: todos ficam com a identidade desconhecida.
- Um ponto do OSM que primeiro virou empresa sem raiz e depois foi confirmado por CNPJ ganha uma segunda empresa. Não há regra de fusão (ADR 0010).
- O único CNPJ do site pode ser de quem fez o site, na mesma cidade. Por isso o resultado traz a origem da identidade, para a tela poder mostrá-la.
- O Claim de `cnpj` diz que a empresa existe na RFB, não que o site é dela.
- Um campo que muda de um mês para o outro fica `conflitante` enquanto a evidência antiga contar, até a regra da [#321](https://github.com/RafaelMKn/Sift/issues/321).

## Testes

Ficam em `tests/investigacao/`, com dados sintéticos e SQLite temporário; nada abre rede nem chama IA. `test_alvo_concorrencia.py` usa dois processos de verdade, cada um com a própria conexão. `test_cadastro_registro.py` tem um caso que publica um catálogo, herda a tabela da RFB numa segunda versão e vai até os Claims.

```bash
uv run pytest tests/test_catalogo_por_cnpj.py tests/investigacao/test_alvo_resolver.py \
  tests/investigacao/test_alvo_concorrencia.py tests/investigacao/test_cadastro_registro.py
```
