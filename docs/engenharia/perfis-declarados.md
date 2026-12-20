# Perfis declarados pelo site

A [extração do site](../../src/raio_x/site/extracao.py) lê as âncoras do HTML que recebeu. O último campo de `DadosDoSite`, `perfis_declarados`, tem valor padrão `()`. Cada `Campo` registra um perfil indicado pela página. O link não comprova titularidade, existência da conta ou domínio oficial.

## O que entra

O critério local abaixo vale para o `href` na árvore já limpa. Não depende de consultar a plataforma.

- URL absoluta HTTPS de até 2.048 caracteres (`LIMITE_URL`), com host exato `instagram.com` ou `www.instagram.com`. Esquema e host aceitam variações de caixa ASCII. Não se admitem usuário, senha, porta explícita ou barra invertida.
- Caminho com um único segmento e barra final opcional. O nome tem de 1 a 30 caracteres ASCII entre letras, algarismos, sublinhado e ponto. Não começa nem termina em ponto e não contém pontos consecutivos. Não se decodificam escapes de URL nem se resolvem caminhos relativos.
- A lista local `_ROTAS_INSTAGRAM` exclui nomes ambíguos sem distinguir caixa, inclusive `p`, `reel`, `stories`, `share`, `accounts` e `redirect`. A lista é conservadora e pode descartar nomes válidos ou desconhecer rotas futuras.
- A partir de `?` ou `#`, o sufixo admite caracteres ASCII visíveis sem espaços ou barra invertida. O extrator descarta esse sufixo. Não segue destinos em parâmetros nem interpreta texto solto, atributos de outros elementos ou JSON-LD como declaração de perfil.

## Valor e procedência

Para o caminho sintético `/Loja_1.Teste/`, `empresas.normalizar_recurso` com o tipo `perfil_plataforma` produz `instagram/loja_1.teste`. A origem inclui a URL da página sem fragmento, o seletor XPath `(//a)[n]/@href` e o nome literal `Loja_1.Teste`. A posição começa em 1 e conta todas as âncoras da árvore limpa. Assim a origem não copia o endereço de destino nem o texto do link.

Por página ficam os primeiros 20 valores distintos (`LIMITE_LISTA`), na ordem do documento, com a primeira origem. Esse teto independe dos links institucionais, dos agregadores e dos limites de identidade. A ausência de perfis não indica que a empresa não tenha conta.

Conforme o [manifesto de fontes](../coleta/politicas-fontes.md#instagram), a declaração é um dado do site. A extração não consulta a plataforma, não propõe ações e não grava nem exporta o perfil. Os [testes com HTML sintético](../../tests/site/test_extracao_perfis_declarados.py) cobrem o formato, os limites, a decisão de domínio e o isolamento.
