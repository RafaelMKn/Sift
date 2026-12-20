# Busca transitória de um candidato do catálogo

A função [`buscar_dominio_do_candidato`](../../src/raio_x/site/busca_transitoria.py)
recebe o `Candidato` normalizado por `AdaptadorCatalogo.normalize` e a
`Clue` original de CNPJ. A composição é em memória, com dados sintéticos
e consulta simulada. Não há provedor, execução automática ou persistência.
A integração com dados reais e o uso de um serviço externo ficam fora deste
escopo. Os direitos padrão bloqueiam a busca.

## Da linha à consulta

A linha deve ter nome, CNPJ e município, com uma única origem `rfb`.
A chave dessa origem, a chave do candidato, o CNPJ da linha e o valor do
nó alvo devem coincidir. A pista precisa de uma aresta que amplie a
investigação, com o mesmo destino e escopo da pista. A fonte da aresta
deve ser `Dados abertos RFB/CNPJ`, conforme a [política de pistas](pistas.md).
Quem chama fornece a pista com sua evidência. Uma semente ou uma linha
mesclada com outra fonte encerra a operação antes da consulta.

O Policy Gate recebe a pista original e verifica o repasse pela origem e
a execução da busca. A busca também exige permissão de repassar seus
resultados. Uma condição pendente impede a chamada. Só após essas verificações
o simulador recebe um objeto imutável `ConsultaCandidato` com os campos
`nome`, `cnpj` e `municipio_nome`, uma vez por operação. Não há segunda
tentativa só com o CNPJ.

## O que confirma o domínio

A função reutiliza `buscar_dominio_com_perfis`. Nome e município ajudam
a localizar candidatos. A confirmação depende do CNPJ publicado na própria
página inicial, conforme a [leitura do site](leitor-busca.md). O leitor
recebe apenas o domínio aprovado. A mesma leitura fornece os perfis declarados,
sem visitar as plataformas nem afirmar titularidade.

A saída é `ConfirmacaoComPerfis` ou `Desconhecido` com motivo. Nome igual
sem CNPJ, divergência, conflito entre domínios ou leitura parcial não
confirmam vínculo. Uma exceção do simulador interrompe a operação sem
propagar sua mensagem. A consulta e a pista ficam fora do retorno.
As entradas anteriores, `buscar_dominio` e `buscar_dominio_com_perfis`,
continuam passando apenas o CNPJ à função de consulta.

Os [testes de integração](../../tests/site/test_busca_candidato.py)
usam o Gate real com direitos locais de teste, resolução de nomes simulada
e páginas sintéticas. Para reproduzir na raiz do projeto, rode
`.venv/bin/pytest -q --disable-socket tests/site/test_busca_candidato.py`.
