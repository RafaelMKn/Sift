# Verificações de segurança (EF.08)

Use `./verificar.sh py` ou `./verificar.sh tudo`. Para rodar só um check, use `bash verificar.d/py-sec-gitleaks.sh`, `bash verificar.d/py-sec-semgrep.sh` ou `bash verificar.d/py-sec-osv.sh`. Sem o binário, cada plugin avisa em stderr e retorna 77 fora do CI; com `CI=true` ou `GITHUB_ACTIONS=true`, falha. Os testes de engenharia também falham no CI se o scanner correspondente não estiver no `PATH`.

## Ferramentas locais

Instale os binários da sua plataforma em `~/.local/bin`, sem `sudo`, após conferir o checksum oficial do download. Use `uv tool install --python 3.12 semgrep==1.151.0` para uma instalação isolada do Semgrep. No workflow dedicado, os artefatos Linux amd64 são fixados e verificados antes de extrair ou instalar:

| Ferramenta | Artefato | SHA-256 |
| --- | --- | --- |
| [gitleaks 8.30.0](https://github.com/gitleaks/gitleaks/releases/tag/v8.30.0) | `gitleaks_8.30.0_linux_x64.tar.gz` | `79a3ab579b53f71efd634f3aaf7e04a0fa0cf206b7ed434638d1547a2470a66e` |
| [Semgrep CE 1.151.0](https://pypi.org/project/semgrep/1.151.0/#files) | wheel Linux x86_64 | `2ffe0351049ce466953043a4a01f91c56ea1acfd179c9ade0c0ff17d2b2861aa` |
| [OSV-Scanner 2.3.3](https://github.com/google/osv-scanner/releases/tag/v2.3.3) | `osv-scanner_linux_amd64` | `777b4bb7ddd10bdcc8a1aa398d37d05e91e866e7586f9cff3fca2f72b8153033` |

## Segredos: gitleaks

Localmente e na agenda semanal, o plugin verifica toda a ancestralidade de `HEAD`; no PR verifica `base.sha..github.sha` (inclui os commits do PR e o merge de teste, não só a versão final de cada arquivo). O workflow pega a configuração e, quando disponível, o script de gitleaks do commit-base. Se esses arquivos ainda não estiverem na base, usa as regras padrão e chama o scanner diretamente, sem executar o plugin do PR. O check exige histórico não raso, força o diff textual, não usa conversores de diff e ignora supressões inline e o `.gitleaksignore` do checkout. A saída sempre mascara os valores. O plugin não analisa mudanças não commitadas.

**Sem exceções:** `.gitleaks.toml` só estende as regras padrão do gitleaks; não há allowlist por caminho nem por commit. Não acrescente exceções para aprovar um segredo. O canário gera um token sintético em um repositório temporário: um arquivo limpo passa, e um token acrescentado e removido em commits distintos falha.

## SAST: Semgrep CE

O check analisa `src`, `web/src`, `.github` e `experiments/` quando essa pasta existe. Localmente usa apenas as [regras versionadas](../../.semgrep/sift.yml); só no CI acrescenta `p/python`, `p/secrets`, `p/typescript`, `p/react` e `p/github-actions` do registry. Não há envio de resultados ao Semgrep Cloud nem supressão inline.

- Não use `shell=True` em `subprocess`; passe um vetor de argumentos sem shell.
- Não desabilite a verificação TLS com `verify=False`; configure a CA confiável.
- Defina timeout explícito e finito ao instanciar clientes `httpx` ou chamar a API HTTP de módulo; métodos dos clientes herdam o timeout do cliente. `timeout=None` desliga o limite e falha na regra.
- Execute a CLI `claude` e leia variáveis `*_API_KEY` somente em `src/raio_x/provedores_ia.py`, o módulo atual de configuração de IA. A exclusão nominal vale apenas para essas duas regras, não para shell/TLS/timeout. O [ADR 0004](../adr/0004-provedor-ia-hibrido-e-compliance-claude.md) limita o uso real da CLI ao modo local pessoal. As regras estáticas verificam chamadas e leituras reconhecíveis; não garantem detecção através de wrappers ou valores montados dinamicamente.

## Dependências: OSV e Dependabot

O OSV-Scanner consulta a base pública OSV para os pacotes dos dois lockfiles (`uv.lock`, `web/package-lock.json`), sem resolver dependências de manifestos nem instalar os pacotes auditados. Achado, erro de consulta ou lockfile ausente falha no check. O Dependabot é separado: propõe atualizações semanais agrupadas por ecossistema (`uv`, `npm`, `github-actions`).

## Canários e integração

Rode `.venv/bin/pytest -q tests/engenharia/test_ef_08_seguranca.py` e `.venv/bin/pytest -q -m rede tests/engenharia/test_ef_08_seguranca.py`, os mesmos comandos do workflow dedicado. O canário OSV usa a rede e fica fora da seleção padrão: confirma que um lockfile mínimo sem achado passa e que o lockfile sintético de `lodash` tem o advisory `GHSA-35jh-r3h4-6jhm` (CVE-2021-23337). A suíte também verifica o comportamento dos três plugins sem binário. As fixtures Python só são lidas pelo scanner; não são executadas. A varredura de SAST do repositório não inclui a pasta de fixtures.

O workflow `seguranca.yml` instala os três scanners em seu próprio job. Runners não compartilham o `PATH` entre workflows. O job Python de `ci.yml` também provisiona os scanners e usa histórico completo. Valide os dois workflows, o agendamento e o Dependabot no GitHub.
