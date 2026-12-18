# Política de segurança do Sift

## Como reportar uma vulnerabilidade

**Não abra issue, PR ou discussão públicos para comunicar uma vulnerabilidade.** Use o relato privado de vulnerabilidade do GitHub (Private vulnerability reporting):

1. Abra a aba **Security** do repositório.
2. Entre em **Advisories** e clique em **Report a vulnerability**.
3. Descreva a versão ou o commit afetado, o componente, o impacto e uma evidência mínima, sanitizada, para reproduzir.

O relato fica visível só para você e para os mantenedores. Não inclua credenciais, tokens, dados de clientes nem dumps de produção. Se o botão **Report a vulnerability** não estiver disponível, abra uma issue pública pedindo apenas um contato privado, sem nenhum detalhe técnico da falha. Para denúncias de conduta, veja o [Código de Conduta](CODE_OF_CONDUCT.md).

## Versões suportadas

| Versão | Recebe correções de segurança |
| --- | --- |
| Branch `main` | Sim |
| Última versão publicada (tag SemVer `vX.Y.Z`, quando houver) | Sim |
| Versões anteriores e forks | Não |

## Prazo de resposta

- Confirmamos o recebimento do relato em até 7 dias corridos.
- Fazemos a avaliação inicial (se é vulnerabilidade, gravidade e componente afetado) em até 14 dias corridos.
- Não há prazo fixo para a correção. Mantemos você informado no próprio relato e combinamos a divulgação quando houver correção publicada. Pedimos que não divulgue a falha antes disso.

## Segredos

- Não versione `.env`, chaves, tokens de sessão ou credenciais; não os imprima em logs. Configure segredos fora do repositório, com o menor privilégio possível. Exemplos e testes devem usar apenas placeholders ou valores sintéticos.
- Se uma credencial for exposta, avise o responsável em privado, revogue/rotacione a credencial no provedor e avalie o uso indevido. Apagar o arquivo no último commit não elimina a exposição no histórico.
- Não use comentários de supressão nem aumente a allowlist para aprovar um segredo. Veja os checks e as exceções históricas na [documentação de segurança](docs/engenharia/seguranca.md).

## Provedores de IA — ADR 0004

- Aplicação compartilhada e SaaS usam API key/BYOK ou provedor comercial contratado. A leitura de chaves e a integração com a CLI ficam em `src/raio_x/provedores_ia.py`.
- O binário oficial e não modificado `claude` é opcional apenas para uso local e pessoal do operador, com habilitação explícita. Não exponha essa execução em endpoint público nem compartilhe a assinatura em ambiente multiusuário.
- Não ofereça login de terceiros via `claude.ai`, nem extraia, armazene ou intermedeie tokens OAuth de assinatura. O executor CLI fica desabilitado por padrão e não substitui API keys no serviço compartilhado. Consulte o [ADR 0004](docs/adr/0004-provedor-ia-hibrido-e-compliance-claude.md).
