# Definition of Done do marco P0

Use esta lista antes de pedir revisão ou merge. Itens condicionais valem quando a mudança toca a área indicada. Em cada item, termine a linha com `— check: [nome](caminho-relativo)` (um arquivo do repositório, relativo a esta página) ou `— manual` (para o que o check não pode comprovar). Separe em itens distintos o que pede verificações diferentes.

## Entrega e evidência

- [ ] Entregue cada regra nova com o check que a aplica e a documentação correspondente no mesmo PR — manual
- [ ] Trabalhe em worktree isolado, sem credenciais ou dados de clientes nas fixtures — manual
- [ ] Vincule a issue aberta com `Closes #N`, use o padrão de branch e preencha autoria, evidência e marcador de revisão conforme o template — check: [gate de PR por issue](../../.github/workflows/pr-issue.yml)
- [ ] Use título Conventional Commits; se tocar caminhos sensíveis, o label `revisao-humana` deve constar no PR — check: [gate de governança](../../.github/workflows/pr-governanca.yml)
- [ ] Se tocar caminhos sensíveis ou regras de controle (lista em [governança](governanca.md#regras-de-controle)), obtenha o laudo do QA e o parecer do revisor de IA no mesmo head antes de quem faz o merge aplicar `revisao-humana`; o merge exige o CI verde — manual
- [ ] Na seção Evidência, registre os comandos e a saída real, incluindo o canário local (caso conforme passa, caso inválido falha) por regra nova; explicite o que não rodou — manual
- [ ] Anexe os links das execuções do CI e dos PRs canário quando disponíveis. Em runs somente locais, registre-os como pendência remota, sem criar PRs canário sem autorização — manual
- [ ] Obtenha revisão independente de outra pessoa ou modelo, registre o veredito e resolva os achados; o gate valida nomes declarados, não substitui o parecer — manual
- [ ] Confira que o hook está ativo no worktree; nunca dê push direto na `main` — check: [pre-push](../../.githooks/pre-push)
- [ ] Com autorização, mescle somente via `./scripts/mesclar-pr.sh N`, com os checks verdes — check: [script de merge](../../scripts/mesclar-pr.sh)
- [ ] A auditoria pós-merge detecta commits sem PR de origem ou sem os gates de governança — check: [auditoria da main](../../.github/workflows/auditoria-main.yml)

## Verificação técnica

- [ ] Rode `./verificar.sh tudo` na raiz; não entregue com falhas locais — check: [verificador local](../../verificar.sh)
- [ ] Passe na suíte padrão `pytest -q`, com marcadores estritos e sockets externos bloqueados no Python — check: [pytest com cobertura](../../verificar.d/py-cobertura.sh)
- [ ] Use fixtures sintéticas e cubra bugs corrigidos com um teste de regressão — manual
- [ ] Confira o CI da ponta atual, incluindo o job de resumo e zero skips de banco, quando o workflow for disparado — check: [CI](../../.github/workflows/ci.yml)
- [ ] Passe no lint e na formatação Python — check: [Ruff](../../verificar.d/py-ruff.sh)
- [ ] Preserve a tipagem gradual e os módulos estritos — check: [mypy](../../verificar.d/py-mypy.sh)
- [ ] Preserve os pisos de cobertura Python e o mínimo de 80% nas linhas alteradas mensuráveis — check: [cobertura Python](../../verificar.d/py-cobertura.sh)
- [ ] Não aumente as exceções de complexidade ciclomática — check: [catraca C901](../../verificar.d/py-c901.sh)
- [ ] Passe no lint e na formatação web — check: [Biome](../../verificar.d/web-biome.sh)
- [ ] Preserve a cobertura e a catraca de complexidade cognitiva do front — check: [cobertura web](../../verificar.d/web-cobertura.sh)
- [ ] Não aumente a duplicação no front — check: [jscpd](../../verificar.d/web-jscpd.sh)
- [ ] Preserve o build TypeScript e Vite — check: [build web](../../verificar.d/web-build.sh)
- [ ] Preserve as camadas, a ausência de ciclos e a fronteira `web` → `db` — check: [import-linter](../../verificar.d/py-importlinter.sh)
- [ ] Atualize o snapshot OpenAPI com a mudança de contrato e valide as fixtures JSON — check: [contratos locais](../../verificar.d/py-contratos.sh)
- [ ] Preserve a compatibilidade HTTP; quebras no OpenAPI bloqueiam sem `breaking-aprovado` — check: [comparação OpenAPI com a main](../../.github/workflows/contrato-api.yml)
- [ ] Havendo quebra de contrato, registre a decisão, o impacto para clientes e como migrar — manual
- [ ] Ao alterar jornadas críticas, rode também `./verificar.sh e2e` — check: [Playwright](../../verificar.d/e2e-jornadas.sh)
- [ ] Não introduza segredos, achados de SAST nem dependências vulneráveis — check: [workflow de segurança](../../.github/workflows/seguranca.yml)
- [ ] Fixe actions externas por SHA — check: [pinagem de actions](../../verificar.d/py-actions-fixadas.sh)
- [ ] Valide a sintaxe dos workflows — check: [actionlint](../../verificar.d/py-actionlint.sh)
- [ ] Preserve o menor privilégio no Compose, Chromium e permissões de workflows — check: [testes de infraestrutura](../../tests/engenharia/test_ef_09_menor_privilegio.py)
- [ ] Preserve a escrita atômica do JSON e `workspace_id` em novas tabelas — check: [testes de persistência](../../tests/engenharia/test_ef_15_persistencia.py)
- [ ] Crie migrações novas em vez de editar as já aplicadas — check: [testes de checksum](../../tests/test_db_migracoes_checksum.py)
- [ ] Não edite, renomeie nem remova migração já publicada na `main` — check: [migrações imutáveis no PR](../../verificar.d/py-migracoes-imutaveis.sh)
- [ ] Preserve a redação dos segredos nos logs e o namespace `sift` — check: [testes de logs](../../tests/engenharia/test_ef_16_logs_sem_vazamento.py)
- [ ] Em mudanças de implantação, preserve o backup, o smoke antes da troca da versão e o rollback — check: [testes de release e rollback](../../tests/engenharia/test_ef_17_release_rollback.py)

## Documentação

- [ ] Atualize as instruções afetadas e o índice de ADRs ou runbooks quando acrescentar uma entrada — manual
- [ ] Registre decisões arquiteturais com um `Status` válido — check: [validador de ADRs](../../scripts/checar-adr.py)
- [ ] Mantenha os links internos e as âncoras válidos — check: [lychee offline](../../verificar.d/docs-links.sh)
- [ ] Mantenha todos os itens desta lista ligados a um check existente ou marcados `manual` — check: [validador da DoD](../../scripts/checar-dod.py)

Veja [como contribuir](../../CONTRIBUTING.md), a [documentação do gate de PR](pr.md) e os [runbooks](runbooks/README.md).
