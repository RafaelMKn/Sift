# CPF em texto livre

A [decisão da #313](https://github.com/RafaelMKn/Sift/issues/313#issuecomment-8073996253)
amplia a regra da #213. A carga da Receita, a [consulta avulsa](site.md) e a
[base de empresas](base-de-empresas.md) usam `mascarar_cpf_no_nome` de
`raio_x.mascara_cpf`. A substituição é `***.***.***-**`. Reaplicar a função
ao resultado mantém o texto.

- A regra de 9 e 10 dígitos ASCII continua valendo, inclusive com um ponto,
  espaço, hífen ou barra entre dígitos. Números de até oito dígitos ficam.
- Onze algarismos decimais podem vir de alfabetos diferentes. A máscara aceita
  sinais repetidos, espaços, tabulações, quebras de linha, caracteres invisíveis
  e palavras entre os blocos 3-3-3-2. Sobrescritos não são decimais.
- O CNPJ completo em formato numérico ou pontuado tem precedência. A máscara
  não destaca um CNPJ de dentro de uma sequência maior.
- Em uma série longa de dígitos colados, a função procura um rótulo de CPF,
  três separações que indiquem os blocos 3-3-3-2 ou onze dígitos consecutivos com
  ambos os verificadores válidos. Com um desses sinais, protege a série inteira
  para cobrir inclusive documentos sobrepostos. Sem esses sinais, mantém a série.
  O espaço entre números independentes e o sufixo histórico de hífen com um
  dígito isolado continuam separando o CPF do vizinho.
- A [#470](https://github.com/RafaelMKn/Sift/issues/470) cobre as grafias que
  faltavam. Na dúvida, mascara. Os casos e os pares que não mudam estão em
  `tests/test_catalogo_rfb_cpf_470.py`.
- A [#475](https://github.com/RafaelMKn/Sift/issues/475) completa o
  reconhecimento de número parcial em escritas e vizinhanças incomuns. Os casos
  e os pares que não mudam estão em `tests/test_catalogo_rfb_cpf_475.py`.
  O que as regras anteriores já ocultavam continua oculto. Texto repetitivo que
  não estabiliza em poucas voltas é ocultado inteiro.
  Limite conhecido: quando a escrita não se distingue da de um telefone ou de
  outro código, o texto não muda.

## Conferência da carga

Em todo registro da Receita, de qualquer natureza jurídica, a máscara é aplicada
à razão social e ao nome fantasia antes da gravação temporária.
`nomes_mascarados` conta os campos que mudaram. Essa contagem não mede quantos
ainda contêm dados pessoais.

O verificador externo da [carga de teste](https://github.com/RafaelMKn/Sift/issues/116)
deve aplicar `tem_sequencia_sensivel(nome)` aos dois campos presentes de cada
registro, de qualquer natureza jurídica, depois da máscara. Cada campo que retorna
`True` conta uma vez, mesmo com dois achados. O relatório traz o total, sem nomes
ou trechos. Um total positivo impede a publicação.

O teste `tests/test_catalogo_rfb_cpf_313.py` confere o recorte sintético em
disco, injeta um resíduo no resultado em memória e compara as duas contagens.
