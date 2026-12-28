# Runbooks de engenharia

| Para fazer o quê | Runbook |
| --- | --- |
| Instalar o Sift do zero, pelo clone ou por tag | [Instalação](../../instalacao.md) |
| Operar o Beta: subir, parar, atualizar, voltar de versão, backup, leitura de sites, erros comuns e política de fontes | [Operação do Beta](operacao-beta.md) |
| Preparar um release do Beta e registrar o que depende do mantenedor | [Checklist de release](checklist-release-beta.md) |
| Ler ou aprovar o texto das notas da versão do Beta | [Notas da versão](notas-beta.md) |
| Criar um worktree isolado e limpar worktrees já integrados | [Worktrees](worktrees.md) |
| Gerar release SemVer e implantar em ambiente local ou staging | [Release e implantação local](release.md) |
| Fazer backup e restaurar `saida/` ou recuperar uma migração de banco | [Backup e restore](restore.md) |
| Voltar à versão anterior depois de uma implantação local | [Rollback](rollback.md) |
| Subir, atualizar, reverter e parar o staging de um servidor da equipe (127.0.0.1, IA simulada) | [Staging local](staging.md) |

Para contribuições, siga o [fluxo issue → PR → merge](../../../CONTRIBUTING.md). Para diagnóstico de gates ou de um push na `main`, consulte a [governança](../governanca.md).
