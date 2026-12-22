# Leitura do site na busca transitória

A [busca](../../src/raio_x/site/busca_transitoria.py) verifica os direitos
e submete cada pista ao Policy Gate. Com os direitos padrão, a consulta
nem começa. Quando autorizada, a busca entrega ao
[leitor](../../src/raio_x/site/leitor_busca.py) somente o domínio registrável
aprovado. Por exemplo, a leitura de `example.com` começa em
`https://example.com/`, sem o caminho e os parâmetros da pista.

## Composição

Quem chama fornece o transporte já configurado e cuida de fechá-lo.
A função abaixo produz o argumento `ler_site` de `buscar_dominio`.

```python
from functools import partial

from raio_x.site.conector import ler_site
from raio_x.site.leitor_busca import leitor_busca


def montar_leitor(transporte):
    return leitor_busca(partial(ler_site, transporte))
```

O [conector](site.md) continua responsável por juntar transporte e extração.
O leitor pede uma leitura por domínio, sem repetir em caso de falha. Continuam
valendo as verificações de rede, o robots.txt, o ritmo, os limites e a política
de retentativa do transporte. A composição não ativa fontes nem grava resultados.

## Qual página pode confirmar o vínculo

O leitor devolve o próprio `DadosDoSite` da inicial. A busca decide se o CNPJ
confirma o domínio e, nesse caso, usa a URL final da inicial e a origem do site.
Um CNPJ só na página de contato não confirma a inicial. Repetições do mesmo
CNPJ, inclusive em `taxID` do JSON-LD, contam como uma identidade. Cada campo
de identidade precisa apontar para a página que o mostrou.

A leitura vazia, uma exceção ou dois CNPJs distintos no conjunto devolvem
`None`. O mesmo vale se **qualquer página lida**, inclusive uma prioritária,
falhar em um dos requisitos abaixo.

- HTTP 200, sem motivo de parada nem erro do conector, com corpo HTML ou XHTML
  não vazio e contagem de bytes coerente.
- Texto processado sem indicação de renderização necessária e extração com
  `identidade_completa` igual a `True`.
- URL final canônica HTTPS no domínio aprovado, igual à URL do texto e dos dados.

Com `None`, a busca informa `site_indisponivel` para todo o conjunto de
candidatos, mesmo que já tenha lido um site com o CNPJ procurado.

## Limites da prova

Um HTTP 206 pode trazer o mesmo CNPJ e a mesma extração de um 200. O status
permite recusar o fragmento. O leitor também reconhece falhas de transporte,
interrupções sinalizadas e perdas marcadas pelo
[extrator](../coleta/busca-e-agregadores.md). A contagem de bytes descreve
o corpo entregue. Ela não revela um corte silencioso que o servidor apresente
como 200 válido, sem erro de leitura nem sinal de perda na extração.
A verificação cobre as páginas devolvidas pelo conector. Ela não atesta o
conteúdo de páginas que ele não visitou.

Os [testes de integração](../../tests/site/test_leitor_busca.py) usam busca,
DNS e respostas HTTP sintéticos com sockets externos bloqueados. As
[provas de isolamento](../../tests/site/test_extracao_sem_ia.py) conferem
as importações absolutas e relativas do leitor.
