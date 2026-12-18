# Coleta de URLs: Playwright x Crawl4AI

Duas coletas da mesma lista de 84 lojas. As capturas de sites de terceiros que elas geraram deixaram de ser versionadas; o quadro registra só o que cada ferramenta produziu:

| | Playwright | Crawl4AI |
|---|---|---|
| Ferramenta | Playwright | Crawl4AI 0.9.6 (Chromium + stealth) |
| Saída por loja | `.md` bruto + `.png` | `.md` limpo (markdown filtrado) |
| Tamanho típico do .md | centenas de KB a MB | poucos KB, só o conteúdo principal |
| Screenshots | sim | não |
| Índice | `00-INDEX.md` (não versionado) | `00-INDEX.md` (não versionado) |

O índice do Crawl4AI traz status e tamanho das duas coletas lado a lado.
O Crawl4AI marcou `success` até em páginas bloqueadas, então use a coluna "Resultado C4AI" (baseada no tamanho do conteúdo e na mensagem de erro) para saber se a página foi realmente lida.
