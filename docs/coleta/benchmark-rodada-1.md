# Benchmark de coleta: primeira rodada com sites reais (#27)

Resultado agregado da primeira rodada real do laboratório [`experiments/scrapers/`](../../experiments/scrapers/README.md), rodada em 19/12/2026, das 13:15 às 13:32 UTC. Este documento traz **só métricas agregadas por perfil e por número de workers**. A lista de sites, o cache, o resultado por site e qualquer URL, domínio, nome de empresa ou trecho de página ficam fora do repositório, como manda a #27.

O que está medido aqui e o que não está:

- **Medido:** CPU, pico de memória, disco, bytes, tempo (p50 e p95), pulos pela regra de coleta e falhas técnicas, em 125 sites reais, com 1, 2 e 4 workers, em cache frio e quente.
- **Não medido:** precisão e cobertura da extração em sites reais (não há gabarito de sites reais e a rodada não criou um), o que exige JavaScript para aparecer e o ETL do catálogo (RFB e OpenStreetMap), que é medido na #33.

## Como a rodada foi feita

- **Código:** o harness da `main` em `5451253` (#85), sem alteração.
- **Comando** (caminhos de exemplo, fora do repositório):

  ```bash
  uv sync --frozen --python 3.12 --extra web --extra db --extra dev --extra experimentos
  PYTHONPATH=experiments .venv/bin/python -m scrapers rodar \
    --amostra /fora/do/repo/amostra.csv --saida /fora/do/repo/saida-nova \
    --permitir-rede-externa --meta 25 --workers 1,2,4
  ```

  Sem `--gabarito`. Uma só execução, sem nova tentativa em site bloqueado, sem outro caminho e sem outro agente.
- **Amostra:** 125 titulares (25 por perfil) e 104 reservas, aprovada pelo responsável pelo produto, com estas condições: só páginas públicas, `robots.txt` e termos reconferidos por site em cada rodada (o harness faz), reservas por perfil e relatório agregado sem URL. A origem e o método da lista são registro interno e ficam fora do repositório.
- **Regra de coleta:** a decisão 1 de [`politicas-fontes.md`](politicas-fontes.md), aplicada pelo harness como descrito no README dele. Nenhuma fonte proibida foi ativada e nenhuma API foi contratada.
- **Ambiente:** uma máquina de 2 núcleos e cerca de 8 GiB de memória, Linux 6.8, Python 3.12.3, dependências do `uv.lock`, endereço de data center. A rodada passou pela fila de CPU de uma vaga; outras cargas da máquina não foram isoladas. Os tempos incluem a espera do limite de 1 requisição por segundo por domínio e o `Crawl-delay`.
- **Duração:** 991 s (16,5 min) para as 30 rodadas (5 perfis, 3 números de workers, frio e quente).

## Resultado

### Contagens por perfil

Cache frio, 1 worker. As contagens são iguais nas outras rodadas, salvo a falha de rede única descrita abaixo. `Medidos` = `coletados` + `falhas`; o déficit é o que falta para a meta.

| Perfil | Meta | Candidatos | Medidos | Coletados | Não testáveis | Falhas | Reservas usadas | Déficit | `termos_nao_localizados` |
|---|---|---|---|---|---|---|---|---|---|
| `ecommerce` | 25 | 31 | 25 | 23 | 6 | 2 | 6 | 0 | 5 |
| `b2b_servicos` | 25 | 25 | 25 | 25 | 0 | 0 | 0 | 0 | 13 |
| `clinica` | 25 | 28 | 25 | 23 | 3 | 2 | 3 | 0 | 14 |
| `saas` | 25 | 26 | 25 | 24 | 1 | 1 | 1 | 0 | 1 |
| `outro` | 25 | 26 | 25 | 25 | 1 | 0 | 1 | 0 | 17 |
| **Total** | 125 | 136 | 125 | 120 | 11 | 5 | 11 | 0 | 50 |

Todo perfil fechou a meta de 25 sites medidos: **o déficit é 0 nos cinco perfis**. As 11 reservas usadas repuseram exatamente os 11 sites pulados.

### Candidatos não testáveis, por motivo

| Perfil | `bloqueio` | `exige_login` | `redirecionamento_externo` | `termos_ambiguo` | Total |
|---|---|---|---|---|---|
| `ecommerce` | 0 | 3 | 2 | 1 | 6 |
| `b2b_servicos` | 0 | 0 | 0 | 0 | 0 |
| `clinica` | 1 | 2 | 0 | 0 | 3 |
| `saas` | 0 | 0 | 0 | 1 | 1 |
| `outro` | 0 | 0 | 0 | 1 | 1 |
| **Total** | 1 | 5 | 2 | 3 | 11 |

- 11 dos 136 candidatos (8,1%) foram pulados pela regra de coleta. Nenhum foi tentado de novo nem por outro caminho.
- `termos_ambiguo` (menção a raspagem, coleta automatizada, robôs ou crawlers, com ou sem negação): 3 sites, 1 em `ecommerce`, 1 em `saas` e 1 em `outro`. Não houve `termos_proibem`, `robots_proibe` nem `termos_bloqueados`.
- `termos_nao_localizados` (sem URL de termos, `404` ou `410`): **50 dos 125 sites medidos (40%)** seguiram sem termos lidos, só com o `robots.txt` reconferido. Por perfil: 5, 13, 14, 1 e 17 (tabela acima). Nos outros 75, o harness leu uma página; a amostra registrou, às vezes, a política de privacidade no lugar dos termos de uso, e o harness trata o que a amostra traz. Esta é a ressalva de conformidade da rodada. Como proposta (não decidida), o Beta precisaria de um caminho para descobrir os termos de uso do site, que o harness não tem: ele só lê a `termos_url` que a amostra traz.

### Falhas técnicas (fora da decisão de coleta)

Contam como site medido e não são repostas por reserva.

| Perfil | Motivo | Sites |
|---|---|---|
| `ecommerce` | `corpo_acima_do_limite` (página acima de 2 MiB) | 2 |
| `clinica` | `http_404` | 1 |
| `clinica` | `http_500` | 1 |
| `saas` | erro de rede (`RemoteProtocolError`), **só na rodada fria com 1 worker**; nas outras 5 rodadas do perfil o mesmo site foi coletado | 1 |

### Recursos por número de workers

Soma dos cinco perfis (cada perfil roda num processo novo). O pico de memória é o maior entre os perfis. A duração é a soma das durações dos perfis; "sites por minuto" = 125 sites medidos ÷ essa duração. Na rodada fria com 1 worker, a falha de rede do `saas` deixou de pedir uma página, e por isso os bytes dessa linha ficam um pouco abaixo das demais.

| Workers | Cache | CPU (s) | RSS pico (MiB) | Bytes de rede (MB) | Requisições | Duração (s) | Sites por minuto |
|---|---|---|---|---|---|---|---|
| 1 | frio | 12,2 | 82,6 | 63,4 | 360 | 341 | 22,0 |
| 1 | quente | 11,5 | 82,5 | 21,2 | 224 | 191 | 39,3 |
| 2 | frio | 11,7 | 99,7 | 64,1 | 360 | 185 | 40,5 |
| 2 | quente | 11,7 | 98,8 | 20,5 | 223 | 91 | 82,4 |
| 4 | frio | 11,8 | 122,5 | 64,1 | 360 | 94 | 80,1 |
| 4 | quente | 10,8 | 121,8 | 20,5 | 223 | 48 | 156,8 |

Disco: o cache dos cinco perfis ocupa 43,7 MB ao fim da rodada, igual em todas as contagens de workers. A rodada quente também faz requisições (`robots.txt`, termos e as páginas que não entraram no cache), por isso o tráfego não cai a zero.

### Recursos por perfil

Cache frio, por site medido. Os mesmos números por perfil, por workers e por estado de cache estão no anexo A (p50 e p95 incluídos).

| Perfil | CPU-s por site (1 worker) | Bytes de rede por site (MB) | Disco por site (MB) | RSS pico, 1 worker (MiB) | RSS pico, 4 workers (MiB) |
|---|---|---|---|---|---|
| `ecommerce` | 0,158 | 1,11 | 0,66 | 82,6 | 122,5 |
| `b2b_servicos` | 0,063 | 0,25 | 0,19 | 63,7 | 77,8 |
| `clinica` | 0,058 | 0,38 | 0,30 | 77,5 | 94,1 |
| `saas` | 0,150 | 0,56 | 0,37 | 68,5 | 96,5 |
| `outro` | 0,059 | 0,23 | 0,19 | 66,3 | 80,1 |

### Precisão e cobertura

- **Rodada real: `null` (não medidas).** Não há gabarito de sites reais e esta rodada não criou um. O harness não estima na falta dele, e nenhum número de precisão ou de cobertura aqui vale para sites reais.
- **Rodada sintética (fixtures, só domínios reservados, meta de 2 sites por perfil, 1, 2 e 4 workers):** os valores são iguais em todas as contagens de workers e em cache frio e quente. Medem o extrator contra fixtures inventadas, não a qualidade em sites reais.

  | Perfil (sintético) | Sites avaliados no gabarito | Precisão | Cobertura |
  |---|---|---|---|
  | `ecommerce` | 2 | 0,875 | 1 |
  | `b2b_servicos` | 2 | 1 | 0,9286 |
  | `clinica` | 2 | 1 | 1 |
  | `saas` | 2 | 1 | 1 |
  | `outro` | 1 | 1 | 1 |

## Recomendação de stack (proposta)

É uma proposta do time, fundamentada nos números acima. A decisão 9 do manifesto já tira o Crawl4AI e fixa HTTPX + lxml + Extruct; esta rodada não mediu o Crawl4AI nem um navegador, então **não compara** as alternativas.

1. **Manter HTTPX + lxml + Extruct como caminho primário da coleta de sites.** Em 125 sites reais, a coleta frio com 1 worker custou 12,2 CPU-s no total (cerca de 0,1 CPU-s por site; `ecommerce` e `saas`, com páginas maiores, ficaram perto de 0,15 e os outros três perfis perto de 0,06). Com 4 workers, 11,8 CPU-s em 94 s: cerca de 0,13 núcleo.
2. **O custo é de rede e do limite por domínio, não de CPU.** A duração cai quase na proporção dos workers (341 s, 185 s e 94 s no frio) porque a amostra tem um site por domínio; com muitas páginas por domínio, o limite de 1 requisição por segundo passa a mandar, e isso não foi medido.
3. **Memória:** 83 MiB com 1 worker e 123 MiB com 4 no pior perfil, cerca de 13 MiB por worker adicional nesse perfil. Quatro workers por processo cabem com folga.
4. **Cache de conteúdo vale a pena:** na rodada quente, os bytes de rede caem de 63,4 MB para 21,2 MB (−67%) e a duração cai 44% com 1 worker. O custo é disco, cerca de 0,35 MB por site em média e 0,66 MB no `ecommerce`.
5. **O que a rodada não sustenta:** a qualidade da extração em sites reais (sem gabarito) e a fração de sites que só aparece com JavaScript. A ADR 0009 já prevê HTTP primeiro e navegador só quando permitido; qualquer decisão sobre navegador precisa de uma medição própria. 5 dos 136 candidatos (3,7%) terminaram em falha técnica e 11 (8,1%) foram pulados pela regra, o que não indica quantos exigiriam JavaScript.

## Ressalvas

- **Uma execução, um dia, um endereço de data center.** Não há repetição para estimar variação: a única diferença entre rodadas do mesmo perfil foi uma falha de rede passageira. Sites podem tratar um IP de data center de forma diferente de um IP comum.
- **Latência:** p50 e p95 são por candidato e **não incluem** a espera do limitador por domínio; com 25 a 31 candidatos por perfil, o p95 é quase o maior valor.
- **CPU** é de usuário + sistema do processo da rodada (`getrusage`); **RSS pico** inclui o interpretador e as bibliotecas.
- **Cobertura da regra de termos:** 50 sites seguiram sem termos lidos (veja acima) e a heurística de termos é de palavras, não um parecer jurídico. Os 3 `termos_ambiguo` foram pulados sem leitura manual.
- **Catálogo:** o ETL da RFB e do OpenStreetMap fica fora desta rodada e é medido na #33.
- **Reprodução:** o comando acima reproduz a rodada com uma amostra no mesmo formato; os tempos mudam de uma execução para outra e, se um site mudar, os pulos também. A lista usada não está no repositório.

## Anexo A: saída agregada da rodada real

Tabela de `relatorio.md`, copiada sem alteração. O `—` em precisão e cobertura é o `null` do harness (sem gabarito).

| Perfil | Workers | Cache | Meta | Cand. | Medidos | Coletados | Não testáveis | Falhas | Substituídos | Déficit | Termos não localizados | Req. | Bytes rede | Bytes cache | CPU (s) | RSS pico (KiB) | Disco (B) | Duração (s) | p50 (s) | p95 (s) | Precisão | Cobertura |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ecommerce | 1 | frio | 25 | 31 | 25 | 23 | 6 | 2 | 6 | 0 | 5 | 86 | 27785425 | 0 | 3.954 | 84596 | 16592980 | 64.59 | 1.117 | 1.6799 | — | — |
| ecommerce | 1 | quente | 25 | 31 | 25 | 23 | 6 | 2 | 6 | 0 | 5 | 57 | 11194845 | 16590580 | 4.086 | 84440 | 16592980 | 37.105 | 0.4677 | 1.0769 | — | — |
| ecommerce | 2 | frio | 25 | 31 | 25 | 23 | 6 | 2 | 6 | 0 | 5 | 86 | 27785425 | 0 | 3.904 | 102084 | 16592980 | 34.785 | 0.7251 | 1.5112 | — | — |
| ecommerce | 2 | quente | 25 | 31 | 25 | 23 | 6 | 2 | 6 | 0 | 5 | 57 | 11196188 | 16590580 | 4.455 | 101172 | 16592980 | 20.286 | 0.4487 | 0.9952 | — | — |
| ecommerce | 4 | frio | 25 | 31 | 25 | 23 | 6 | 2 | 6 | 0 | 5 | 86 | 27785425 | 0 | 3.932 | 125420 | 16592980 | 19.432 | 0.5021 | 1.3796 | — | — |
| ecommerce | 4 | quente | 25 | 31 | 25 | 23 | 6 | 2 | 6 | 0 | 5 | 57 | 11194845 | 16590580 | 3.632 | 124672 | 16592980 | 11.602 | 0.4806 | 1.0999 | — | — |
| b2b_servicos | 1 | frio | 25 | 25 | 25 | 25 | 0 | 0 | 0 | 0 | 13 | 68 | 6226751 | 0 | 1.572 | 65192 | 4784274 | 78.443 | 1.6391 | 6.0012 | — | — |
| b2b_servicos | 1 | quente | 25 | 25 | 25 | 25 | 0 | 0 | 0 | 0 | 13 | 39 | 1444776 | 4781975 | 1.349 | 65548 | 4784274 | 44.576 | 1.0791 | 5.2163 | — | — |
| b2b_servicos | 2 | frio | 25 | 25 | 25 | 25 | 0 | 0 | 0 | 0 | 13 | 68 | 6226712 | 0 | 1.418 | 69400 | 4784235 | 41.748 | 1.4415 | 6.8435 | — | — |
| b2b_servicos | 2 | quente | 25 | 25 | 25 | 25 | 0 | 0 | 0 | 0 | 13 | 39 | 1444776 | 4781936 | 1.46 | 70264 | 4784235 | 24.031 | 0.8327 | 3.8927 | — | — |
| b2b_servicos | 4 | frio | 25 | 25 | 25 | 25 | 0 | 0 | 0 | 0 | 13 | 68 | 6226723 | 0 | 1.419 | 79656 | 4784246 | 23.741 | 1.8979 | 6.3198 | — | — |
| b2b_servicos | 4 | quente | 25 | 25 | 25 | 25 | 0 | 0 | 0 | 0 | 13 | 39 | 1444776 | 4781947 | 1.268 | 80508 | 4784246 | 9.577 | 0.4589 | 2.964 | — | — |
| clinica | 1 | frio | 25 | 28 | 25 | 23 | 3 | 2 | 3 | 0 | 14 | 67 | 9585484 | 0 | 1.456 | 79368 | 7614518 | 80.372 | 1.639 | 6.6601 | — | — |
| clinica | 1 | quente | 25 | 28 | 25 | 23 | 3 | 2 | 3 | 0 | 14 | 40 | 1972999 | 7612487 | 1.182 | 80152 | 7614518 | 38.355 | 0.3404 | 4.83 | — | — |
| clinica | 2 | frio | 25 | 28 | 25 | 23 | 3 | 2 | 3 | 0 | 14 | 67 | 9585484 | 0 | 1.438 | 88172 | 7614518 | 42.091 | 0.9517 | 10.5394 | — | — |
| clinica | 2 | quente | 25 | 28 | 25 | 23 | 3 | 2 | 3 | 0 | 14 | 40 | 1972999 | 7612487 | 1.144 | 88368 | 7614518 | 15.988 | 0.399 | 2.5665 | — | — |
| clinica | 4 | frio | 25 | 28 | 25 | 23 | 3 | 2 | 3 | 0 | 14 | 67 | 9585486 | 0 | 1.598 | 96336 | 7614518 | 20.873 | 0.5662 | 4.676 | — | — |
| clinica | 4 | quente | 25 | 28 | 25 | 23 | 3 | 2 | 3 | 0 | 14 | 40 | 1972999 | 7612487 | 1.198 | 99056 | 7614518 | 10.158 | 0.2626 | 2.682 | — | — |
| saas | 1 | frio | 25 | 26 | 25 | 24 | 1 | 1 | 1 | 0 | 1 | 79 | 14049348 | 0 | 3.75 | 70108 | 9157575 | 63.518 | 1.1002 | 3.2245 | — | — |
| saas | 1 | quente | 25 | 26 | 25 | 25 | 1 | 0 | 1 | 0 | 1 | 53 | 5626432 | 9155661 | 3.782 | 70464 | 9890397 | 45.594 | 0.6795 | 1.6819 | — | — |
| saas | 2 | frio | 25 | 26 | 25 | 25 | 1 | 0 | 1 | 0 | 1 | 79 | 14782093 | 0 | 3.849 | 80232 | 9890397 | 41.819 | 1.513 | 4.3605 | — | — |
| saas | 2 | quente | 25 | 26 | 25 | 25 | 1 | 0 | 1 | 0 | 1 | 52 | 4893687 | 9888406 | 3.556 | 80136 | 9890397 | 17.72 | 0.3137 | 1.3615 | — | — |
| saas | 4 | frio | 25 | 26 | 25 | 25 | 1 | 0 | 1 | 0 | 1 | 79 | 14782093 | 0 | 3.592 | 98828 | 9890397 | 16.363 | 0.644 | 1.9628 | — | — |
| saas | 4 | quente | 25 | 26 | 25 | 25 | 1 | 0 | 1 | 0 | 1 | 52 | 4893687 | 9888406 | 3.525 | 99096 | 9890397 | 10.296 | 0.5922 | 1.3331 | — | — |
| outro | 1 | frio | 25 | 26 | 25 | 25 | 1 | 0 | 1 | 0 | 17 | 60 | 5747498 | 0 | 1.464 | 67936 | 4790878 | 54.296 | 1.38 | 4.3044 | — | — |
| outro | 1 | quente | 25 | 26 | 25 | 25 | 1 | 0 | 1 | 0 | 17 | 35 | 958452 | 4789046 | 1.141 | 68776 | 4790878 | 24.971 | 0.712 | 1.7269 | — | — |
| outro | 2 | frio | 25 | 26 | 25 | 25 | 1 | 0 | 1 | 0 | 17 | 60 | 5747498 | 0 | 1.125 | 74208 | 4790878 | 24.947 | 0.9647 | 2.735 | — | — |
| outro | 2 | quente | 25 | 26 | 25 | 25 | 1 | 0 | 1 | 0 | 17 | 35 | 958452 | 4789046 | 1.072 | 74900 | 4790878 | 13.03 | 0.6653 | 1.5123 | — | — |
| outro | 4 | frio | 25 | 26 | 25 | 25 | 1 | 0 | 1 | 0 | 17 | 60 | 5747498 | 0 | 1.244 | 82036 | 4790878 | 13.232 | 0.8266 | 2.6083 | — | — |
| outro | 4 | quente | 25 | 26 | 25 | 25 | 1 | 0 | 1 | 0 | 17 | 35 | 958452 | 4789046 | 1.173 | 80164 | 4790878 | 6.19 | 0.5355 | 1.407 | — | — |
