# Gates da qualificação

`raio_x.execucao.gates.montar` transforma o que a [análise](analise.md) já gravou na entrada dos oito gates, para o motor de [qualificação](qualificacao.md) avaliar. É uma função pura: não lê banco, não usa rede e não grava. É a parte A da #327.

## Como chamar

`montar(dados, chave_de_marca=..., politica=..., em=...)` devolve `Montada(entrada, valida_ate)`. O `valida_ate` é o segundo argumento que `qualificar` recebe, fora da entrada.

`DadosDaMontagem` leva o alvo, a oferta, o CNPJ e a empresa do alvo, o domínio do site, o tipo de negócio, os Claims na situação atual (`situacao_por_politica`), o ICP ativo, o Fit e as Evidences dele, a análise vigente e os bloqueios. `claims_do_site` são os ids registrados pela regra da análise, que só guarda o que é da própria empresa.

## Gates

Um Claim só conta quando é `fato`, está `observado` e não venceu.

| Gate | Passa | Falha | Desconhecido | Referência |
| --- | --- | --- | --- | --- |
| identidade | o site mostra o CNPJ do alvo | uma pessoa corrigiu esse CNPJ para outro | site sem CNPJ, com outro ou não lido; alvo sem CNPJ | Evidence do site |
| cadastro_ativo | situação `ativa` | outra situação | sem Claim, vencido, em conflito ou com respostas diferentes | Claim |
| icp | regra do motor | regra do motor | sem ICP ativo ou critério sem avaliação | Claims dos critérios |
| fit | nota no limiar ou acima | nota abaixo, inclusive 0 | sem nota, sem Evidence, Evidence vencida ou restrita | Evidences do Fit |
| oportunidade | `fundamentada` | `contraindicada` | `pendente`, vencida, ausente ou com Claim citado que mudou | Claims citados |
| contato | ao menos um telefone ou e-mail elegível | não ocorre | nenhum elegível | Claims dos contatos |
| abordagem | há briefing e os Claims citados não mudaram | não ocorre | os demais casos | Claims citados |
| bloqueios | conferência feita sem achado | não ocorre; um bloqueio marca o gate como `bloqueado` | conferência não feita ou contato ilegível | nenhuma |

- **E-mail elegível:** do domínio do site (ou de um subdomínio dele) ou de um provedor da lista fechada `PROVEDORES_PUBLICOS`. E-mail de outro domínio pode ser de quem fez o site.
- **Bloqueios:** são conferidos todos os telefones e e-mails do alvo, em qualquer estado, inclusive o valor anterior a uma correção, e o domínio do site. Um bloqueado basta.
- **Outro dono:** dado de outro Workspace, alvo ou oferta é recusado com `MontagemRecusada` (bloqueio de outro Workspace, com `ListaRecusada`). Nunca vira desconhecido.

## Critérios do ICP

`raio_x.execucao.criterios_icp` lê a forma `campo:operador:valor`. A tela de estratégia valida com a mesma função, `ler`.

| Operador | Exemplo | Atendido | Não atendido |
| --- | --- | --- | --- |
| `um_de` | `uf:um_de:RJ,SP` | valor observado na lista | observado fora dela |
| `comeca_com` | `cnae_principal:comeca_com:86` | o prefixo confere | não confere |
| `presente` | `perfil_social:presente` | há Claim observado | nunca: ausência não é fato |

Campos: `uf`, `municipio_codigo`, `cnae_principal`, `perfil_social`, `telefone`, `email` e `tipo_negocio`. Texto fora da forma fica sem avaliação. Em campo de um só valor, valores que dão respostas diferentes ou um Claim em conflito também ficam sem avaliação.

`tipo_negocio` vem da pesquisa, não de um Claim, e não tem o que citar. O motor não deixa passar critério atendido sem referência: exigido como obrigatório, esse critério deixa o gate `icp` desconhecido mesmo quando atendido. Ele reprova normalmente.

## Marcas e validade

- **Claim:** SHA-256 do campo, do valor vigente e do estado. Reler o mesmo valor não muda a marca.
- **Claim de telefone ou e-mail:** HMAC-SHA256 com a chave recebida, de pelo menos 32 bytes. Sem ela, nada é montado. A montagem não gera nem guarda chave.
- **Evidence:** o `trecho_sha256` dela.
- **`valida_ate`:** o menor vencimento entre as referências. Num Claim, é o vencimento dado por `situacao_por_politica`; na identidade, o do Claim do CNPJ; no Fit, o de cada Evidence. Referência já vencida não é criada.
