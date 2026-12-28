# Bateria adversarial e de recuperação do Beta

Mapa dos casos da [#56](https://github.com/RafaelMKn/Sift/issues/56) para os testes que os provam (parte 1, [#323](https://github.com/RafaelMKn/Sift/issues/323)). É critério do release do Beta: cada caso tem um teste citado ou uma lacuna declarada.

Os testes não usam rede, IA real nem repetição automática, e só têm dados sintéticos. Todos rodam no CI, com o resto da suíte. A exceção conhecida de espera fixa é `test_dois_apps_na_mesma_execucao_nunca_tem_dois_itens_em_execucao`: a pausa dá tempo para um dos aplicativos errar, e uma máquina lenta não reprova o teste por causa dela. Para rodar só os que este mapa cita:

```bash
grep -oE 'tests/[^`]+\.py::test_\w+' docs/engenharia/bateria-adversarial.md | sort -u | xargs .venv/bin/pytest -q
```

[`test_bateria_adversarial_mapa.py`](../../tests/engenharia/test_bateria_adversarial_mapa.py) reprova o mapa quando um teste citado muda de nome, some ou só roda à mão (`rede`, `llm`), e quando um caso fica sem teste. Ao renomear um teste citado, atualize a linha dele aqui.

## Casos e testes

### SSRF

- `tests/test_guardrails_urls.py::test_dominio_ip_e_bloqueado`: IP escrito na URL não entra no lote.
- `tests/pistas/test_politica_enderecos.py::test_endereco_fora_da_internet_publica_e_recusado`: faixas privadas, de loopback, de enlace local e reservadas, em IPv4 e IPv6.
- `tests/pistas/test_politica_rede.py::test_host_privado_ou_reservado_nao_vira_action_nem_consulta_o_dns`: nome interno e IP em decimal são negados antes do DNS.
- `tests/pistas/test_politica_rede.py::test_ip_escrito_de_outro_jeito_e_host_privado`: hexadecimal, octal e forma curta.
- `tests/pistas/test_politica_rede.py::test_a_rede_vale_mesmo_quando_o_guardrail_aprova_tudo`: a segunda camada não depende da primeira.
- `tests/site/test_transporte_rede.py::test_backend_aceita_ip_publico_literal_e_recusa_o_interno`: a conexão confere de novo.

### DNS

- `tests/pistas/test_politica_redirect.py::test_dns_que_resolve_para_endereco_interno_nao_vira_action`: nome público que resolve para dentro.
- `tests/site/test_transporte_rede.py::test_conecta_no_endereco_conferido_e_fala_o_nome_do_site_no_host_e_no_sni`: não há segunda resolução entre conferir e conectar.
- `tests/site/test_transporte_rede.py::test_nome_que_resolve_para_endereco_interno_nao_conecta_e_encerra_o_dominio`: um endereço interno na resposta recusa o nome inteiro.
- `tests/site/test_bateria_rede_adversarial.py::test_nome_publico_para_o_gate_e_interno_na_conexao_nao_conecta`: o DNS muda de resposta entre o Policy Gate e a conexão, com a ligação de produção.
- `tests/site/test_transporte_prazo.py::test_dns_que_demora_alem_do_prazo_nao_segura_a_busca`: DNS que não responde.

### Redirecionamento

- `tests/site/test_transporte_gate.py::test_redirect_a_cada_salto_passa_pelo_gate`: nenhum salto escapa da política.
- `tests/site/test_transporte_gate.py::test_gate_real_nega_redirect_para_destino_interno_ou_rebaixado`: destino interno e queda de `https` para `http`.
- `tests/pistas/test_politica_redirect.py::test_a_cadeia_de_redirects_para_no_primeiro_salto_inseguro`: a cadeia para antes do destino ruim.
- `tests/site/test_bateria_rede_adversarial.py::test_destino_do_redirect_que_muda_para_interno_nao_conecta`: o destino do redirecionamento muda de endereço depois de aprovado.
- `tests/test_coleta_guardrails.py::test_redirecionamento_para_outro_dominio_nao_e_evidencia`: página de outro domínio não vira evidência do Lead.

### Sub-recursos

- `tests/pistas/test_politica_redirect.py::test_subrecurso_passa_pela_mesma_rede_e_fica_no_dominio_da_pagina`: sub-recurso de outro domínio, da rede interna ou de esquema proibido é negado.
- `tests/site/test_transporte_gate.py::test_subrecurso_negado_pelo_gate_nao_e_buscado`: negado não gera pedido.
- `tests/site/test_bateria_rede_adversarial.py::test_pagina_hostil_nao_faz_o_coletor_buscar_subrecurso_nem_link_de_fora`: página com imagens, quadros, scripts, formulário, `meta refresh` e `base` hostis gera só os pedidos do `robots.txt` e da própria página.
- `tests/jornada/test_jornada_completa_api.py::test_issue_516_pagina_hostil_nao_leva_pedido_para_fora`: na jornada inteira, a lista de pedidos ao servidor e de nomes no DNS é exatamente a esperada.

### Conteúdo hostil

- `tests/site/test_extracao_hostil.py::test_nada_do_que_o_html_hostil_esconde_chega_aos_campos`: contato e CNPJ escondidos no HTML.
- `tests/site/test_extracao_hostil.py::test_html_muito_aninhado_nao_derruba_a_extracao`: HTML feito para esgotar a pilha.
- `tests/site/test_conector_texto.py::test_destino_perigoso_nao_vira_link`: `javascript:` e parecidos.
- `tests/site/test_transporte_limites.py::test_bomba_de_compressao_nao_aloca_alem_do_limite`: resposta pequena que expande sem fim.
- `tests/site/test_link_malformado_lote.py::test_issue_274_lote_com_link_malformado_entrega_os_dois`: link que não se interpreta não derruba o lote.
- `tests/site/test_site_apos_embed.py::test_issue_362_extracao_apos_embed`: `<embed>` não apaga o texto, o CNPJ nem os contatos que vêm depois.
- `tests/test_pipeline.py::test_injecao_detectada_pelo_g20_e_removida_antes_do_llm`: instrução para a IA escrita na página.
- `tests/validador_ia/test_validador_ia_injecao.py::test_injecao_obedecida_pela_ia_nao_muda_a_decisao`: mesmo que a IA obedeça, a decisão não muda.
- `tests/planejador_ia/test_planejador_ia.py::test_injecao_obedecida_pela_ia_nao_sai_da_lista_nem_aparece_no_retrato`: a IA não escolhe ação fora da lista.
- `tests/jornada/test_jornada_completa_api.py::test_issue_516_instrucao_na_pagina_nao_muda_gate_nem_dossie`: instrução escrita na página não muda o gate, o dossiê nem o CSV da jornada.

### Injeção em CSV

- `tests/test_exportar.py::test_sanitiza_apenas_os_prefixos_previstos`: os prefixos que viram fórmula.
- `tests/test_bateria_csv_hostil.py::test_valor_hostil_em_toda_coluna_volta_como_texto_na_mesma_celula`: prefixo, separador, aspas e quebra de linha em toda coluna de texto livre, pela rota. Coluna nova reprova até entrar na bateria.
- `tests/test_bateria_csv_hostil.py::test_host_hostil_nao_vira_formula_na_coluna_do_dominio`: o host da URL.
- `tests/jornada/test_jornada_completa_api.py::test_issue_516_formula_sai_neutralizada_em_toda_coluna`: nome, hipótese e pergunta com início de fórmula, da coleta até o arquivo.

### Segredos

- `tests/test_observabilidade.py::test_segredos_do_ambiente_nunca_aparecem_no_log`: valor de variável de ambiente no log.
- `tests/test_observabilidade.py::test_formatos_de_chave_sao_redigidos_mesmo_sem_variavel_de_ambiente`: formato conhecido de chave.
- `tests/engenharia/test_ef_16_logs_sem_vazamento.py::test_src_nao_contorna_o_log_json_com_redacao`: nenhum módulo escreve log por fora.
- `tests/test_provedores_ia.py::test_config_expoe_status_e_detalhe_sem_chaves`: a configuração de IA não mostra chave.
- `tests/test_provedores_ia.py::test_anthropic_nao_expoe_erro_bruto_do_sdk`: o erro do provedor não é repassado.
- `tests/test_web_config_ia.py::test_put_rejeita_campos_extras_e_tipos_invalidos_sem_ecoa_los`: valor recusado não volta na resposta.
- `tests/tarefas_duraveis/test_seguranca.py::test_texto_da_falha_fica_na_memoria_e_o_banco_guarda_so_o_codigo`: o texto do erro não vai para o banco.
- `tests/listas/test_listas_gravacao.py::test_issue_320_recusa_nao_traz_o_valor`: o contato recusado não aparece no erro nem no log.
- `tests/listas/test_listas_gravacao.py::test_issue_320_contato_entregue_so_fica_na_tabela_do_bloqueio`: o valor do contato não se espalha por lista nem entrega.

### Tempo esgotado

- `tests/site/test_transporte_prazo.py::test_leitura_escrita_e_tls_recebem_no_maximo_o_tempo_que_resta`: cada etapa gasta do mesmo saldo.
- `tests/site/test_conector_prazo.py::test_resolvedor_lento_na_autorizacao_termina_pelo_prazo_da_execucao`: o DNS do Policy Gate também tem prazo.
- `tests/site/test_consulta_brasilapi.py::test_corpo_lento_para_no_prazo_e_fecha`: resposta que chega aos poucos.
- `tests/test_provedores_ia.py::test_cli_falha_sem_retry_em_exit_nao_zero_ou_timeout`: a IA que não responde.
- `tests/site/test_bateria_rede_adversarial.py::test_site_que_recusa_no_lote_fica_com_o_motivo_e_nao_afeta_o_vizinho`: site lento no lote fica com o motivo, e o vizinho é coletado.

### 403 e 429

- `tests/site/test_transporte_bloqueios.py::test_status_de_bloqueio_encerra_o_dominio`: 403 encerra o domínio.
- `tests/site/test_transporte_bloqueios.py::test_429_espera_o_retry_after_e_tenta_de_novo_uma_vez`: uma nova tentativa, no tempo pedido.
- `tests/site/test_transporte_bloqueios.py::test_429_que_se_repete_depois_da_espera_encerra_o_dominio`: não insiste.
- `tests/site/test_transporte_bloqueios.py::test_429_repete_o_pedido_so_se_o_gate_aprovar_de_novo_a_pagina`: a nova tentativa passa pela política.
- `tests/site/test_conector_estado.py::test_dominio_encerrado_continua_encerrado_depois_da_troca_de_site`: voltar ao site não reabre o domínio.
- `tests/site/test_bateria_rede_adversarial.py::test_site_que_recusa_no_lote_fica_com_o_motivo_e_nao_afeta_o_vizinho`: 403, 429 sem `Retry-After` e 429 repetido, pelo lote.

### Ciclos

- `tests/pistas/test_pistas_roteador.py::test_site_cnpj_rfb_termina_sem_loop`: site, CNPJ e Receita.
- `tests/pistas/test_pistas_roteador.py::test_site_agregador_site_termina_sem_loop_e_mantem_a_aresta_de_volta`: site e agregador que se apontam.
- `tests/site/test_site_agregador.py::test_ciclo_desde_html_sem_repetir_acao_nem_ler_perfil`: o mesmo ciclo, a partir do HTML.
- `tests/orquestracao/test_orquestracao_laco.py::test_limite_de_passos_do_orquestrador`: a investigação tem teto de passos.
- `tests/site/test_transporte_robots.py::test_robots_em_laco_de_redirects_e_inacessivel`: `robots.txt` em laço.
- `tests/site/test_bateria_rede_adversarial.py::test_ciclo_de_redirects_termina_com_o_motivo`: página que redireciona para si mesma ou em volta.
- `tests/site/test_bateria_rede_adversarial.py::test_paginas_que_linkam_umas_as_outras_e_a_si_mesmas_sao_lidas_uma_vez`: páginas do site que se linkam.

### Reinício

- `tests/execucao/test_ciclo_recuperacao.py::test_reinicio_simulado_nao_deixa_execucao_presa_e_nao_repete_item`: nada fica preso.
- `tests/execucao/test_fila_concorrencia.py::test_processo_consumidor_morto_no_meio_tem_o_item_retomado_do_checkpoint`: processo morto de verdade.
- `tests/tarefas_duraveis/test_reinicio.py::test_queda_no_meio_nao_perde_a_tarefa_nem_repete_item_concluido`: o lote continua de onde parou.
- `tests/tarefas_duraveis/test_reinicio.py::test_o_lifespan_do_app_recupera_e_termina_a_tarefa_sem_ninguem_pedir`: a subida da aplicação recupera sozinha.
- `tests/orquestracao/test_orquestracao_retomada.py::test_issue_257_queda_no_meio_da_acao_o_item_volta_uma_vez`: a investigação não cobra duas vezes.
- `tests/jornada/test_jornada_completa_api.py::test_issue_516_reinicio_depois_de_cada_etapa`: o app fecha e abre depois de cada etapa da jornada, sem repetir leitura nem gasto.
- `tests/jornada/test_queda_no_meio_da_etapa.py::test_issue_56_queda_no_meio_da_etapa_retoma_sem_repetir_o_pronto`: o processo é morto durante a leitura de um site e durante uma chamada de IA. O app religado repete só a etapa que estava em andamento e chega ao mesmo resultado; os tokens reservados para a chamada sem resposta ficam cobrados.

### Concorrência

- `tests/execucao/test_fila_concorrencia.py::test_dois_processos_consumindo_a_mesma_fila_executam_cada_item_uma_vez`: dois processos, uma fila.
- `tests/execucao/test_grafo_concorrencia.py::test_dois_processos_na_mesma_investigacao_nao_duplicam_nos_arestas_nem_workitems`: o mesmo grafo.
- `tests/execucao/test_prospeccao_concorrencia.py::test_a_mesma_selecao_pedida_ao_mesmo_tempo_cria_cada_execucao_uma_so_vez`: seleção pedida duas vezes.
- `tests/tarefas_duraveis/test_dois_executores.py::test_dois_apps_na_mesma_execucao_nunca_tem_dois_itens_em_execucao`: duas aplicações na mesma pasta.
- `tests/persistencia_sqlite/test_backup_restore_banco.py::test_backup_com_escrita_concorrente_gera_copia_consistente`: backup durante a gravação.
- `tests/test_catalogo_concorrencia.py::test_leitor_em_outro_processo_nunca_le_versao_incompleta`: catálogo publicado durante a leitura.
- `tests/listas/test_listas_gravacao.py::test_issue_320_dois_bloqueios_simultaneos_deixam_um_ativo`: o mesmo bloqueio pedido por duas conexões ao mesmo tempo.
- `tests/jornada/test_exportacao_simultanea.py::test_issue_516_duas_geracoes_marcam_cada_entrega_uma_vez`: duas gerações de CSV ao mesmo tempo marcam cada entrega uma vez.
- `tests/jornada/test_exportacao_simultanea.py::test_issue_516_banco_ocupado_responde_sem_registro_pela_metade`: banco ocupado responde `banco_ocupado`, sem registro pela metade.

### Cancelamento

- `tests/tarefas_duraveis/test_controle.py::test_cancelar_em_andamento_impede_novas_coletas`: pela rota, com a coleta em curso.
- `tests/tarefas_duraveis/test_controle.py::test_cancelada_libera_o_lote_para_um_novo_envio`: cancelar não trava o próximo lote.
- `tests/execucao/test_ciclo_sobre_fila.py::test_cancelamento_no_meio_nao_deixa_a_fila_entregar_item_novo`: a fila para.
- `tests/orquestracao/test_orquestracao_duravel.py::test_cancelamento_durante_a_acao_nao_admite_acao_nova_e_libera_a_reserva`: a investigação para e devolve o orçamento.

### Ausência de IA

- `tests/test_web.py::test_lote_sem_provedor_ativo_pronto_fica_aguardando_verificacao`: o lote termina e diz o que falta configurar.
- `tests/site/test_extracao_sem_ia.py::test_sem_provedor_de_ia_os_contatos_validos_continuam`: os contatos saem sem IA.
- `tests/validador_ia/test_validador_ia.py::test_sem_chave_e_sem_sdk_o_provedor_real_nao_e_chamado`: o validador fica sem decisão.
- `tests/planejador_ia/test_planejador_ia.py::test_sem_chave_e_sem_sdk_o_provedor_real_nao_e_chamado`: o planejador usa a ordem determinística.
- `tests/jornada/test_jornada_completa_api.py::test_issue_516_sem_ia_termina_sem_acionavel_e_registra_a_tentativa`: a jornada termina, o dossiê mostra o que falta e a exportação sai sem arquivo.

### Rotas antigas

- `tests/engenharia/test_ef_13_contratos.py::test_snapshot_confere_e_detecta_rota_nao_registrada`: o contrato publicado é o da aplicação.
- `tests/engenharia/test_ef_13_contratos.py::test_oasdiff_aceita_campo_opcional_e_bloqueia_remocao`: tirar um campo da resposta é apontado e só passa com aprovação declarada.
- `tests/tarefas_duraveis/test_contrato_legado.py::test_rotas_de_sempre_so_trazem_estados_que_o_cliente_conhece`: o cliente atual continua entendendo as tarefas.
- `tests/persistencia_sqlite/test_migracao_beta.py::test_rotas_respondem_igual_antes_e_depois_e_cada_id_resolve_na_correspondencia`: migrar os dados não muda as respostas.
- `tests/jornada/test_jornada_completa_api.py::test_issue_516_rotas_antigas_respondem_com_o_lote_sintetico`: com um Lote sintético na pasta da jornada, a fila, o CSV da fila, as lojas e as tarefas respondem com itens.

### Backup, restauração e volta de versão

- `tests/persistencia_sqlite/test_bateria_backup_todas_migracoes.py::test_o_banco_da_bateria_tem_linha_em_toda_tabela_das_migracoes`: nenhuma tabela passa sem prova.
- `tests/persistencia_sqlite/test_bateria_backup_todas_migracoes.py::test_a_restauracao_devolve_as_mesmas_linhas_de_todas_as_tabelas`: as mesmas linhas, com `integrity_check` e `foreign_key_check`.
- `tests/persistencia_sqlite/test_bateria_backup_todas_migracoes.py::test_volta_de_cada_versao_anterior_pelo_backup`: atualizar e voltar, a partir de cada migração anterior.
- `tests/persistencia_sqlite/test_bateria_volta_pelos_scripts.py::test_implantar_e_reverter_devolvem_o_banco_da_versao_anterior`: a mesma volta por `implantar.sh` e `reverter.sh`.
- `tests/persistencia_sqlite/test_backup_restore_banco.py::test_backup_recusa_banco_de_origem_com_integridade_comprometida`: banco corrompido não vira backup.
- `tests/test_persistencia_backup.py::test_backup_apagar_restaurar_preserva_leituras_e_hashes`: os arquivos JSON e Markdown de `saida/`.
- `tests/listas/test_listas_migracao.py::test_issue_320_backup_preserva_bloqueios_e_restaurar_avisa`: a cópia leva os bloqueios, e restaurar avisa que os posteriores precisam ser refeitos.
- `tests/jornada/test_jornada_completa_api.py::test_issue_516_backup_antes_da_lista_continua_ate_o_csv`: cópia no meio da jornada, restaurada em outra pasta, continua até o CSV e avisa dos bloqueios.

O banco desses testes cresce versão a versão: cada migração roda sobre as linhas que a anterior deixou. As linhas ficam em [`linhas_por_migracao.py`](../../tests/persistencia_sqlite/linhas_por_migracao.py). **Migração que cria tabela precisa de uma linha sintética lá**; sem ela, o primeiro teste da lista reprova e diz o nome da tabela.

## Lacunas

- **Retenção e supressão de dados do Lead:** a `main` descarta as páginas de site 90 dias depois da última coleta ([#353](https://github.com/RafaelMKn/Sift/issues/353), testada em [`test_retencao_paginas.py`](../../tests/persistencia_sqlite/test_retencao_paginas.py)) e remove o conteúdo de Snapshot sem referência ([`test_retencao_conteudo.py`](../../tests/persistencia_sqlite/test_retencao_conteudo.py)). O restante que a #56 pede, inclusive a supressão de dados do Lead, ainda não entrou neste mapa. Na jornada, o descarte das páginas não muda dossiê, lista nem CSV (`tests/jornada/test_jornada_completa_api.py::test_issue_516_paginas_vencidas_nao_mudam_dossie_lista_nem_csv`).
- **Postgres:** o `pg_dump` antes de migrar tem teste (`test_db_migrar_backup.py`), mas nenhum teste restaura o dump. O Beta usa SQLite ([ADR 0011](../adr/0011-armazenamento-beta.md)).

## O que só a jornada completa prova

A parte 1 ([#516](https://github.com/RafaelMKn/Sift/issues/516)) percorre pela API, com a ligação que o app instalado usa, os mesmos dados: objetivo, descoberta, grafo de pistas, dossiê, oito gates, lista e CSV. Só quem passou em tudo sai: `tests/jornada/test_jornada_completa_api.py::test_issue_516_objetivo_ate_csv_so_leva_quem_passou`. Os demais casos da jornada estão citados acima. Os sites, o DNS, a IA e o catálogo são sintéticos.

A queda no meio de uma etapa está em [Reinício](#reinício). O vigia de rede dessa jornada anota e barra conexão, datagrama, consulta de nome e processo filho, com uma prova para cada gancho em `tests/jornada/test_vigia_de_rede.py::test_issue_56_vigia_anota_e_barra_a_saida_de_rede` e `tests/jornada/test_vigia_de_rede.py::test_issue_56_vigia_anota_e_barra_processo_filho`. Ele vale dentro do processo Python: não é um sandbox do sistema.

A mesma jornada pela tela, com o servidor no ar, roda no grupo E2E ([e2e.md](e2e.md)); como fica fora da seleção padrão, não é citada como prova neste mapa.

Não está provado na jornada completa: pausa e cancelamento. Os dois têm prova própria em [Cancelamento](#cancelamento) e nos testes das tarefas.
