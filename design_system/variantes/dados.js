// Dados de exemplo FICTÍCIOS para os protótipos do Sift (design_system/variantes).
// Domínios usam o TLD reservado .example; nenhum lead, contato ou número é real.
// Formato espelha web/src/api.ts (Fila / Loja). Compartilhado pelas 3 versões.

(function () {
  const coleta = "2026-12-05T14:32:00-03:00";
  const rodada = { rodada_id: "rd-2026-12-05-1430", iniciada_em: "2026-12-05T14:30:00-03:00", versao_codigo: "a3f91c2", modelo_verificacao: "claude-haiku-5-5" };
  const ev = (trecho, tipo = "observado") => ({ trecho, tipo });
  const lib = (...evs) => ({ estado: "liberada", motivo: null, evidencias: evs });
  const pend = (motivo) => ({ estado: "pendente", motivo, evidencias: [] });
  const nao = () => ({ estado: "nao_avaliada", motivo: null, evidencias: [] });
  const vazio = { telefones: [], emails: [] };

  function lead(o) {
    const dims = o.dimensoes;
    return Object.assign({
      url_limpa: "https://" + o.dominio, url_final: "https://www." + o.dominio + "/",
      status_coleta: "ok", decisao_guardrail: "permitido", coletado_em: coleta,
      fonte: "https://www." + o.dominio + "/", tem_markdown: true, contatos: vazio,
      alertas: [], pendencias: [], hil: false, tipo_negocio: null, potencial: null,
      potencial_justificativa: null, segmento: null, porte: null,
      segmento_porte_justificativa: null, segmento_porte_trecho: null, fit: null, rodada,
      posicao: null, motivo_status: null,
      dimensoes_liberadas: Object.values(dims).filter((d) => d.estado === "liberada").length,
    }, o);
  }

  const leads = [
    lead({
      id: "L001", url_bruta: "www.casaterracota.example", dominio: "casaterracota.example",
      status: "liberada", posicao: 1, tipo_negocio: "ecommerce", potencial: 86, porte: "medio",
      segmento: "Casa e decoração",
      potencial_justificativa: "Catálogo amplo, frete próprio e checkout com três meios de pagamento indicam operação madura.",
      segmento_porte_justificativa: "Mais de 1.200 produtos e centro de distribuição próprio.",
      segmento_porte_trecho: "Enviamos de nosso centro de distribuição em Contagem para todo o Brasil",
      contatos: { telefones: [{ numero: "(31) 4000-0000", e164: "+553140000000", whatsapp: "https://wa.me/553140000000", celular: false }], emails: [{ email: "atendimento@casaterracota.example", mailto: "mailto:atendimento@casaterracota.example" }] },
      dimensoes: {
        comercial: lib(ev("Parcele em até 10x sem juros no cartão"), ev("Frete grátis acima de R$ 299 para Sul e Sudeste")),
        cs: lib(ev("Troca fácil em até 30 dias após o recebimento")),
        suporte: lib(ev("Atendimento de segunda a sábado, das 8h às 20h, por chat e WhatsApp")),
        risco: lib(ev("CNPJ 00.000.000/0001-00 · Casa Terracota Comércio Ltda", "estimado")),
      },
      alertas: [{ texto: "Política de privacidade não cita o encarregado de dados.", origem: "G20", gravidade: "info", fonte: "https://www.casaterracota.example/privacidade", trecho: "Seus dados são tratados conforme a legislação vigente" }],
      fit: [
        { produto: "Checkout transparente", estado: "pontuado", nota: 10, por_que: "Já parcela em 10x e vende acima de R$ 299 com frequência.", evidencias: [{ trecho: "Parcele em até 10x sem juros no cartão", fonte: "https://www.casaterracota.example/" }] },
        { produto: "Antifraude", estado: "pontuado", nota: 7, por_que: "Ticket alto e envio nacional.", o_que_falta: "Volume mensal não informado na página." },
        { produto: "Recuperação de carrinho", estado: "revisao", nota: null, por_que: "Há carrinho persistente, mas não foi possível confirmar e-mail de lembrete." },
      ],
    }),
    lead({
      id: "L002", url_bruta: "clinicasorrisoleve.example/agendar", dominio: "clinicasorrisoleve.example",
      status: "liberada", posicao: 2, tipo_negocio: "clinica", potencial: 74, porte: "pequeno",
      segmento: "Odontologia",
      potencial_justificativa: "Agenda online e três unidades, mas sem pagamento digital.",
      segmento_porte_justificativa: "Três unidades na mesma cidade.",
      segmento_porte_trecho: "Unidades Centro, Batel e Água Verde",
      contatos: { telefones: [{ numero: "(41) 99999-0000", e164: "+5541999990000", whatsapp: "https://wa.me/5541999990000", celular: true }], emails: [] },
      dimensoes: {
        comercial: lib(ev("Agende sua avaliação gratuita pelo site")),
        cs: lib(ev("Retorno de manutenção a cada 6 meses com lembrete por WhatsApp")),
        suporte: lib(ev("Fale com a recepção de segunda a sexta, 8h às 19h")),
        risco: lib(ev("Responsável técnico: CRO-PR 00000", "estimado")),
      },
      fit: [{ produto: "Link de pagamento", estado: "pontuado", nota: 7, por_que: "Cobra avaliação e procedimentos presencialmente." }],
    }),
    lead({
      id: "L003", url_bruta: "https://atlasconsultoria.example", dominio: "atlasconsultoria.example",
      status: "parcial", posicao: 3, tipo_negocio: "b2b_servicos", potencial: 61, porte: "pequeno",
      segmento: "Consultoria tributária",
      potencial_justificativa: "Atende empresas de médio porte, mas não mostra canal de contratação online.",
      motivo_status: "Suporte e Risco sem evidência suficiente.",
      dimensoes: {
        comercial: lib(ev("Planos mensais a partir de 15 empresas atendidas")),
        cs: lib(ev("Cada cliente tem um consultor dedicado")),
        suporte: pend("A página não informa canal nem horário de atendimento."),
        risco: pend("Não foi encontrado CNPJ ou razão social."),
      },
      pendencias: [{ dimensao: "suporte", motivo: "Canal de atendimento não identificado." }, { dimensao: "risco", motivo: "Identidade jurídica não confirmada." }],
      alertas: [{ texto: "Domínio registrado há menos de 6 meses.", origem: "guardrails de URL", gravidade: "atencao", fonte: null, trecho: null }],
    }),
    lead({
      id: "L004", url_bruta: "pedalurbano.example", dominio: "pedalurbano.example",
      status: "parcial", posicao: 4, tipo_negocio: "ecommerce", potencial: 58, porte: "micro",
      segmento: "Bicicletas e acessórios",
      potencial_justificativa: "Catálogo pequeno e frete só regional.",
      dimensoes: {
        comercial: lib(ev("Entregamos em Porto Alegre e região metropolitana")),
        cs: pend("Política de troca não encontrada."),
        suporte: lib(ev("WhatsApp (51) 98888-0000")),
        risco: lib(ev("Pedal Urbano ME · CNPJ 00.000.000/0001-11", "estimado")),
      },
      pendencias: [{ dimensao: "cs", motivo: "Política de troca ausente." }],
    }),
    lead({
      id: "L005", url_bruta: "nuvemcontabil.example", dominio: "nuvemcontabil.example",
      status: "liberada", posicao: 5, tipo_negocio: "saas", potencial: 55, porte: "pequeno",
      segmento: "Software contábil",
      potencial_justificativa: "Assinatura mensal com teste grátis; público de escritórios pequenos.",
      dimensoes: {
        comercial: lib(ev("Teste grátis por 14 dias, sem cartão")),
        cs: lib(ev("Onboarding guiado com especialista")),
        suporte: lib(ev("Suporte por chat dentro do sistema")),
        risco: lib(ev("Dados hospedados no Brasil", "estimado")),
      },
    }),
    lead({
      id: "L006", url_bruta: "modaserena.example", dominio: "modaserena.example",
      status: "aguardando_verificacao", tipo_negocio: "ecommerce",
      dimensoes: { comercial: nao(), cs: nao(), suporte: nao(), risco: nao() },
    }),
    lead({
      id: "L007", url_bruta: "graosdoquintal.example", dominio: "graosdoquintal.example",
      status: "aguardando_verificacao", tipo_negocio: "ecommerce",
      dimensoes: { comercial: nao(), cs: nao(), suporte: nao(), risco: nao() },
    }),
    lead({
      id: "L008", url_bruta: "vitalispet.example", dominio: "vitalispet.example",
      status: "revisao_humana", hil: true, tipo_negocio: "clinica",
      motivo_status: "Nome da empresa na página diverge do domínio.",
      dimensoes: { comercial: pend("Identidade divergente."), cs: pend("Identidade divergente."), suporte: pend("Identidade divergente."), risco: pend("Identidade divergente.") },
      pendencias: [{ dimensao: "linha", motivo: "A página se apresenta como \"Clínica Bicho Feliz\"; confirmar se é o mesmo lead." }],
      alertas: [{ texto: "Razão social da página não corresponde ao domínio.", origem: "verificação", gravidade: "atencao", fonte: "https://www.vitalispet.example/sobre", trecho: "Clínica Bicho Feliz, cuidando do seu pet desde 2009" }],
    }),
    lead({
      id: "L009", url_bruta: "lojaxpto.example/promo", dominio: "lojaxpto.example",
      status: "falhou", status_coleta: "timeout", tem_markdown: false, fonte: null, coletado_em: null,
      motivo_status: "A página não respondeu em 30 segundos (3 tentativas).",
      dimensoes: { comercial: nao(), cs: nao(), suporte: nao(), risco: nao() },
      alertas: [{ texto: "Coleta interrompida por tempo esgotado.", origem: "coleta", gravidade: "bloqueio", fonte: null, trecho: null }],
    }),
    lead({
      id: "L010", url_bruta: "bit.ly/ofertaxyz", dominio: null, url_limpa: null, url_final: null,
      status: "falhou", status_coleta: null, decisao_guardrail: "bloqueado", tem_markdown: false, fonte: null, coletado_em: null,
      motivo_status: "Encurtador de URL bloqueado pelos guardrails.",
      dimensoes: { comercial: nao(), cs: nao(), suporte: nao(), risco: nao() },
      alertas: [{ texto: "URL de encurtador não é coletada.", origem: "guardrails de URL", gravidade: "bloqueio", fonte: null, trecho: null }],
    }),
    lead({
      id: "L011", url_bruta: "https://www.casaterracota.example/", dominio: "casaterracota.example",
      status: "duplicada", tem_markdown: false, motivo_status: "Repete o lead L001.",
      dimensoes: { comercial: nao(), cs: nao(), suporte: nao(), risco: nao() },
    }),
    lead({
      id: "L012", url_bruta: "estudioalecrim.example", dominio: "estudioalecrim.example",
      status: "revisao_humana", hil: true, tipo_negocio: "b2b_servicos",
      motivo_status: "Conteúdo atrás de login.",
      dimensoes: { comercial: pend("Página exige login."), cs: nao(), suporte: nao(), risco: nao() },
      pendencias: [{ dimensao: "linha", motivo: "Conteúdo restrito; coletar manualmente ou descartar." }],
    }),
  ];

  const por_status = { liberada: 0, parcial: 0, aguardando_verificacao: 0, revisao_humana: 0, falhou: 0, duplicada: 0 };
  leads.forEach((l) => por_status[l.status]++);

  window.SIFT_DADOS = {
    aviso: "Dados de exemplo — fictícios",
    status_ia: { configurado: true, motivo_indisponivel: "Nenhuma chave de API configurada para o provedor escolhido." },
    fila: {
      resumo: {
        lote: { lote_id: "lt-0007", arquivo_original: "leads-dezembro.csv", criado_em: "2026-12-05T14:28:00-03:00", total_urls: 12, ignoradas: 1, estado: "concluido", ativo: true },
        total: leads.length, por_status, com_alerta: leads.filter((l) => l.alertas.length).length, rodada,
        criterio_fila: "provisório: potencial comercial, depois número de dimensões liberadas",
      },
      lojas: leads,
    },
    rotulos: {
      status: { liberada: ["Liberada", "ok"], parcial: ["Liberada em parte", "p"], aguardando_verificacao: ["Aguardando verificação", "info"], revisao_humana: ["Revisão humana", "warn"], falhou: ["Falhou", "err"], duplicada: ["Duplicada", "neutral"] },
      dimensao: { comercial: "Comercial", cs: "Customer Success", suporte: "Suporte", risco: "Risco" },
      sigla: { comercial: "C", cs: "CS", suporte: "S", risco: "R" },
      estado_dim: { liberada: "liberada", pendente: "pendente", nao_avaliada: "não avaliada" },
      tipo_negocio: { ecommerce: "E-commerce", b2b_servicos: "B2B Serviços", clinica: "Clínica", saas: "SaaS", outro: "Outro" },
      porte: { micro: "Micro", pequeno: "Pequeno", medio: "Médio", grande: "Grande" },
      gravidade: { info: "Info", atencao: "Atenção", bloqueio: "Bloqueio" },
      fit: { pontuado: "Pontuado", proibido: "Não indicado", revisao: "Revisão", sem_dados: "Sem dados" },
    },
    // Texto coletado de exemplo para o painel "Conteúdo coletado" do L001.
    markdown: {
      L001: "# Casa Terracota\n\nMóveis e objetos para uma casa com calma.\n\nParcele em até 10x sem juros no cartão. Frete grátis acima de R$ 299 para Sul e Sudeste.\n\nEnviamos de nosso centro de distribuição em Contagem para todo o Brasil.\n\n## Trocas\nTroca fácil em até 30 dias após o recebimento.\n\n## Atendimento\nAtendimento de segunda a sábado, das 8h às 20h, por chat e WhatsApp.\n\n---\nCNPJ 00.000.000/0001-00 · Casa Terracota Comércio Ltda",
    },
  };
})();
