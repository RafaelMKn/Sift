# Fixtures sintéticas (#9)

Massa mínima e fictícia para smoke, baseline de latência e E2E, no padrão de fixtures do [EF.10](../../../docs/engenharia/testes.md#fixtures-e-regressões). Nenhum arquivo vem de cliente, de planilha real ou de página coletada.

| Arquivo | Conteúdo |
| --- | --- |
| `lotes/lote-{1,2,3}.csv` | 11 leads (`id,url_bruta`) em três lotes, que cobrem coleta `ok`, 404 recuperado pela raiz, redirecionamento para outro domínio, página de erro (G19), injeção de prompt (G20), duplicata e bloqueios (`.test` e IP). |
| `sites/*.html` | Páginas fictícias dos quatro perfis de negócio: e-commerce, clínica, serviço B2B e SaaS. |
| `sites.toml` | Manifesto (TOML, lido com `tomllib`; JSON em `tests/fixtures/` exige schema do EF.13): resposta de cada URL (`pagina`, `status` e `url_final`), as respostas do provedor de IA falso por página (`ia`) e o resultado esperado por lead (`esperado`, com o lote de origem). |
| `portfolio.csv` | Três ofertas fictícias, no formato da importação de portfólio. |

## Regras

- Domínios só sob nomes reservados: `example.com`, `example.org` e `example.net` para sites acessados; `.test` para o caso bloqueado. IP só nas redes de documentação: IPv4 em `192.0.2.0/24`, `198.51.100.0/24` e `203.0.113.0/24` (RFC 5737); IPv6 em `2001:db8::/32` (RFC 3849) e `3fff::/20` (RFC 9637), em qualquer notação; IPv4-mapped, NAT64 e 6to4 ficam fora, e o IPv4 escrito no fim de um IPv6 (notação mista) também precisa estar na RFC 5737. E-mails seguem os mesmos domínios.
- Sem telefone, CPF, CNPJ, token ou chave. Para testar G21 (CNPJ), gere o valor no próprio teste.
- Os guardrails G1–G6 bloqueiam TLDs reservados (`.test`) e tratam como duplicata todo lead do mesmo domínio registrável. Por isso um lote comporta no máximo três leads coletáveis (um por `example.com`, `example.org` e `example.net`), e a massa está dividida em três lotes.
- `data_fixa` em `sites.toml` é só metadado do manifesto (data de referência da massa): nem o medidor nem os testes o leem. Se uma fixture passar a depender de data, o consumidor deve ler esse campo.
- O teste [`test_baseline_sintetica.py`](../../test_baseline_sintetica.py) reprova qualquer arquivo desta pasta que fuja dessas regras e tem casos canário para cada tipo de dado proibido.

## Reaproveitamento

- **Medição:** [`scripts/medir-baseline.py`](../../../scripts/medir-baseline.py) expõe `buscador()`, `ia_falsa()` e `funcoes_ia()`. Veja a [baseline](../../../docs/engenharia/baseline.md).
- **E2E:** o harness pode servir `sites/` pelo `SimpleHTTPRequestHandler` e mapear cada URL pelo `sites.toml`, como faz hoje com `tests/e2e/sites/`. O campo `esperado` serve de oráculo para as jornadas.
- Ao acrescentar um caso, atualize o lote em `lotes/`, `sites.toml` (`respostas`, `ia` e `esperado`) e rode `.venv/bin/pytest -q tests/test_baseline_sintetica.py`.
