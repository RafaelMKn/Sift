# 0007 · Camadas e erros

Status: Aceita

## Contexto

O pacote `raio_x` reúne HTTP, CLI, orquestração, regras de qualificação e adaptadores. A extração de JSON de respostas de IA vivia em `verificacao_evidencia`, o que obrigava `provedores_ia` a importar a verificação dentro de uma função para contornar a dependência circular. Na borda HTTP, os handlers de exceção ficavam misturados com as rotas.

## Decisão

- `import-linter` verifica a direção dos imports entre as camadas existentes, rejeita ciclos entre módulos irmãos e proíbe qualquer dependência de `web` em `raio_x.db`, direta ou indireta. As exceções legadas de direção são nominais e não afrouxam os outros contratos.
- `sanitizacao` é independente de domínio e infraestrutura. A extração de JSON fica nela; a verificação mantém seu reexport legado.
- Falhas esperadas do Sift derivam de `ErroSift`; as classes existentes conservam os tipos e nomes já usados pelos consumidores. Apenas o adaptador HTTP decide os status e os corpos dos erros que mapeia. Os erros específicos do protocolo HTTP e os não mapeados mantêm o tratamento anterior.

## Consequências

Módulos novos precisam ter camada declarada. O gate Python protege o grafo estático, e o snapshot de erros protege o contrato HTTP observado pelo cliente, inclusive a redação de detalhes sensíveis. Os desvios de direção e o procedimento estão em [Arquitetura de camadas](../engenharia/arquitetura-camadas.md). A divisão em Company, Establishment e Run fica para uma decisão posterior; esta decisão não migra armazenamento nem muda rotas.

## Histórico

- **Proposta** — EF.12: formalizar as fronteiras atuais e centralizar o mapeamento sem alterar a API.
- **Aceita** — preservar a organização legada com exceções pontuais, com verificação automatizada dos imports e snapshot das respostas HTTP.
