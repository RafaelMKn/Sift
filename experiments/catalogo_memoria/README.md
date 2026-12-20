# Memória da importação do catálogo (#184)

Benchmark sintético da memória anônima (`RssAnon`) de cada etapa do
`raio-x catalogo importar`: `leitura_rfb`, `leitura_osm` e `publicacao`. Roda a CLI real
sobre entradas geradas por `sintetico.py` (nenhum dado real) e anota, por etapa, a memória
antes, o pico durante e o valor depois da etapa. Nada em `src/` importa desta pasta.

```bash
PYTHONPATH=src:experiments python experiments/catalogo_memoria/medir.py comparar \
    --pasta /tmp/m184 --rfb-recorte 300000 --rfb-fora 700000 \
    --osm-pontos 3000 --osm-fora 100000 --osm-vias-espalhadas 3000
```

- `comparar` mede a entrada **simples** e a **dobrada** (o dobro de linhas e de objetos de
  fora, com o **mesmo recorte**), cada uma num processo novo, e imprime o pico de cada etapa
  nas duas. `--recorte-dobrado` dobra também o recorte; `--guardar-entradas` não apaga os
  arquivos gerados.
- `--osm-vias-espalhadas` cria vias com ids espalhados até 1,2e10, como no OSM real: é o que
  fazia os conjuntos densos de ids do Pyosmium passarem de 1,4 GiB.
- `--osm-relacoes-externas` acrescenta relações da lista inteiramente fora da caixa, com as
  vias-membro (uma sem etiqueta, uma da lista) em ids espalhados por todo o espaço de ids
  do OSM real. Dobra na entrada dobrada. Com um índice de ids denso, cada faixa de ids
  tocada custa 4 MiB e o pico cresce com o número de relações; o pico tem de ficar plano.
- O processo mede a si mesmo e **para com saída 75** se a memória disponível do servidor
  cair abaixo de 1 GiB (`--minimo-disponivel-mib`). Em servidor compartilhado, rode pela
  `ci-fila.sh`, desanexado e com log.
- `gerar` só cria as entradas; `rodar` mede um cenário.
- **Nada que já exista é apagado nem sobrescrito.** `comparar` exige que `--pasta` não exista
  ou esteja vazia (senão sai com 2, antes de qualquer efeito) e cria as pastas `simples` e
  `dobrada` dela; `gerar` e `rodar` recusam arquivo ou pasta de saída que já exista.
- Gasta disco: as entradas e os bancos temporários ficam em `--pasta` (e em `TMPDIR`).
  Apague `--pasta` ao terminar.

A versão rápida, com limite por etapa, roda no CI em `tests/test_catalogo_memoria.py`
(mede alocações do Python com `tracemalloc`; o OSM mede `RssAnon` num subprocesso).
Veja a seção de memória em [`docs/engenharia/catalogo.md`](../../docs/engenharia/catalogo.md).
