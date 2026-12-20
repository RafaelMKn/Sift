# Agentes · Sift

As instruções do projeto ficam no [AGENTS.md](../../AGENTS.md). O backlog fica no
[GitHub Issues](issue-tracker.md), com [labels de triagem e governança](triage-labels.md).
Para criar ou encerrar um ambiente isolado de trabalho, use o [runbook de worktrees](../engenharia/runbooks/worktrees.md).

## Referência de guardrails

O código saiu desta pasta e foi para o pacote `src/raio_x/`. Os dados foram para `data/`. Veja o [ADR 0002](../adr/0002-pacote-raio-x.md). Instalação, `.env` e os comandos `sift` / `raio-x` estão no [README da raiz](../../README.md).

| Arquivo | Para que serve |
|---|---|
| `src/raio_x/guardrails_url.py` | Guardrails de URL G1–G6, usadas pelo coletor |
| `src/raio_x/coleta.py` | Coleta por HTTP (buscador do conector de site, sem navegador), guardrails G1–G6 e recuperação de 404 pela raiz |
| `src/raio_x/guardrails_lead.py` | Etapas 1 e 2: URL, domínio, Procon-SP, DNS, certificado, site abre, idade do domínio, CNPJ (G1–G16) |
| `src/raio_x/guardrails_crawl.py` | Valida os `.md` da coleta, gera o JSON para os agentes e confere a resposta do agente (G17–G22) |
| `src/raio_x/zona_abertura.py` | Teste ao vivo com até 3 sites novos: só abre o link se o site passar em tudo e for lido corretamente |
| `src/raio_x/prompts/analise.md` | Prompt fixo do agente: como ler o site, as 4 lentes e o formato da resposta |
| `src/raio_x/schemas/schema_lead.json` / `schema_saida_agente.json` | Formatos de entrada e saída do agente |
| `data/aprovacoes_hitl.csv` | Aprovações dos analistas (por domínio + guardrail, com validade) |
| `data/evidencias_hitl.csv` | Falhas observadas por pessoas (site não abre, erro, certificado) |
| `data/urls_exemplo.csv` | Lista curta de páginas iniciais públicas, sem contatos, lida pelo seed e pelo lote padrão da API |

Capturas de sites de terceiros não são versionadas: são HTML e imagens de páginas de outras empresas, sem direito de redistribuição. Nesta pasta fica só o [comparativo de coletas](COMPARATIVO-COLETAS.md), que descreve as duas coletas.

O README antigo citava uma pasta `dados/`, que não existia. A pasta certa é `data/`.

## Como rodar cada módulo

Rode a partir da raiz do repositório, com o pacote instalado (`pip install -e ".[dev]"`).

```bash
# guardrails de entrada, lista completa (com internet)
python -m raio_x.guardrails_lead data/urls_exemplo.csv saida.csv --online

# saída da coleta -> JSON para os agentes
python -m raio_x.guardrails_crawl data/urls_exemplo.csv <pasta-com-os-md-da-coleta>/ leads.json

# zona de abertura ao vivo
sift zona site1.com.br site2.com.br site3.com.br   # ou: raio-x zona ...
sift zona --web        # página em http://localhost:8360
# ou, direto pelo módulo:
python -m raio_x.zona_abertura site1.com.br site2.com.br site3.com.br
```

Na zona de abertura, site novo roda em modo estrito: checagens online obrigatórias, nenhuma aprovação anterior usada e, se alguma checagem não rodar, o link não abre.

## Atualização dos guardrails

A correção G19 está no módulo instalado em `src/raio_x/`: nomes de produtos, preços e URLs com "404" não bloqueiam a análise. Status HTTP de erro e páginas de erro continuam em HITL.
