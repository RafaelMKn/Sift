# Perfis declarados pelo site

A [extração do site](../../src/raio_x/site/extracao.py) lê as âncoras do HTML que recebeu. O campo `DadosDoSite.perfis_declarados` tem valor padrão `()`. Cada `Campo` registra um perfil indicado pela página. O link não comprova titularidade, existência da conta ou domínio oficial.

## O que entra

O critério local abaixo vale para o `href` na árvore já limpa. Não depende de consultar a plataforma.

- URL absoluta HTTPS de até 2.048 caracteres (`LIMITE_URL`), com host exato `instagram.com` ou `www.instagram.com`. Esquema e host aceitam variações de caixa ASCII. Não se admitem usuário, senha, porta explícita ou barra invertida.
- Caminho com um único segmento e barra final opcional. O nome tem de 1 a 30 caracteres ASCII entre letras, algarismos, sublinhado e ponto. Não começa nem termina em ponto e não contém pontos consecutivos. Não se decodificam escapes de URL nem se resolvem caminhos relativos.
- A lista local `_ROTAS_INSTAGRAM` exclui nomes ambíguos sem distinguir caixa, inclusive `p`, `reel`, `stories`, `share`, `accounts` e `redirect`. A lista é conservadora e pode descartar nomes válidos ou desconhecer rotas futuras.
- A partir de `?` ou `#`, o sufixo admite caracteres ASCII visíveis sem espaços ou barra invertida. O extrator descarta esse sufixo. Não segue destinos em parâmetros nem interpreta texto solto, atributos de outros elementos ou JSON-LD como declaração de perfil.

## Valor e procedência

Para o caminho sintético `/Loja_1.Teste/`, `empresas.normalizar_recurso` com o tipo `perfil_plataforma` produz `instagram/loja_1.teste`. A origem inclui a URL da página sem fragmento, o seletor XPath `(//a)[n]/@href` e o nome literal `Loja_1.Teste`. A posição começa em 1 e conta todas as âncoras da árvore limpa. O contexto guarda o nome. O recorte para a Evidence usa o endereço até o fim do nome, sem consulta nem fragmento. Assim, mesmo um nome de cinco caracteres tem prova suficiente.

Separadamente, `perfis_json` aplica a mesma gramática ao `sameAs` textual da [organização escolhida](site.md#outra-organização-na-mesma-página). Esse campo serve aos Claims. Não muda os perfis das âncoras devolvidos pela busca transitória.

Por página ficam os primeiros 20 valores distintos (`LIMITE_LISTA`), na ordem do documento, com a primeira origem. Esse teto independe dos links institucionais, dos agregadores e dos limites de identidade. A ausência de perfis não indica que a empresa não tenha conta.

Conforme o [manifesto de fontes](../coleta/politicas-fontes.md#instagram), a declaração é um dado do site. A extração não consulta a plataforma, não propõe ações e não grava nem exporta o perfil. Os [testes com HTML sintético](../../tests/site/test_extracao_perfis_declarados.py) cobrem o formato, os limites, a decisão de domínio e o isolamento.

## Perfis da página que confirmou a empresa

Na [busca transitória](../../src/raio_x/site/busca_transitoria.py), chame
`buscar_dominio_com_perfis` quando precisar dos perfis junto com a confirmação.
Ela recebe os mesmos argumentos de `buscar_dominio`. Escolha uma das duas entradas
por tentativa. Cada chamada inicia uma busca independente, sujeita aos mesmos
direitos. Por padrão, a busca web continua desabilitada.

As duas entradas usam a mesma decisão por CNPJ. Com o [leitor da busca](leitor-busca.md),
uma leitura parcial ou uma divergência de identidade entre páginas invalida a leitura.
Sem confirmação, ambas devolvem `Desconhecido` com o mesmo motivo, sem perfis.
Com confirmação, `buscar_dominio` continua devolvendo apenas `Confirmacao`.

A nova entrada devolve `ConfirmacaoComPerfis`, um resultado imutável com dois campos.

- `confirmacao` contém a mesma `Confirmacao` da busca de domínio.
- `perfis_declarados` é a tupla de campos da página inicial vencedora cuja origem
  coincide com a URL final confirmada, inclusive após redirecionamento elegível.
  A seleção preserva a ordem, o seletor e o nome literal da extração. Sem declaração
  dessa página, a tupla fica vazia e a confirmação continua válida.

A seleção ocorre em memória, sem reler a página. A pista, os demais candidatos e
as páginas prioritárias não fornecem perfis ao resultado. A declaração não prova
titularidade nem autoriza consulta à plataforma, gravação, repasse ou exportação.
Os [testes da busca com perfis](../../tests/site/test_busca_perfis.py) comparam
as duas entradas com respostas sintéticas.
