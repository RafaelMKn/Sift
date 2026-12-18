# 0004 · Provedor de IA híbrido e limites de compliance para assinatura Claude

Status: Aceita (implementação vinculada à issue do provedor de IA).

Data: 07/12/2026.

## Contexto

O protótipo original exigia exclusivamente `ANTHROPIC_API_KEY` via SDK `anthropic`, bloqueando a verificação e a análise quando a chave não estava presente. Surgiu a necessidade de operar também sem chave de API, por um provedor local configurável, mantendo o caminho aberto para o futuro SaaS (Fase 2).

Segundo a documentação oficial da Anthropic (`https://code.claude.com/docs/en/legal-and-compliance`), tokens OAuth obtidos por planos de assinatura (Free, Pro, Max, Ultra) são válidos exclusivamente para uso ordinário dentro do binário oficial do Claude Code e aplicações nativas da Anthropic. Aplicações de terceiros e SaaS não têm permissão para oferecer login `claude.ai`, coletar/armazenar tokens de sessão ou rotear requisições de terceiros pela assinatura pessoal.

## Decisão

O Sift adotará uma camada de abstração de provedor de IA com dois caminhos explicitamente separados por contexto de uso:

1. **Caminho oficial do app e do SaaS (API Keys / BYOK)**: Suporte a provedores via API key (Anthropic Console, OpenAI, OpenRouter e compatíveis), configuráveis por ambiente ou pela tela de configurações (e por workspace com criptografia na Fase 2).
2. **Modo local pessoal opcional (`claude` CLI)**: Apenas quando rodando localmente na máquina do operador para uso próprio (nunca exposto como endpoint público nem compartilhado em SaaS), o backend pode delegar a inferência ao binário oficial não modificado `claude` (`claude -p`), sem extrair, armazenar ou intermediar tokens OAuth.

## Consequências

- A UI deve indicar claramente quando o modo `claude` CLI está ativo que ele se destina somente ao uso local/pessoal da própria conta.
- Em ambiente multi-usuário / SaaS (Fase 2), o executor `claude` CLI deve permanecer desabilitado por padrão, aceitando apenas API keys (BYOK) ou provedor comercial contratado.
- Evita retrabalho futuro e o risco de violar os termos de uso dos provedores.
