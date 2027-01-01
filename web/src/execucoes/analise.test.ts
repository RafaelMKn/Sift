// A análise que vem depois da investigação (issue 512): o que a tela lê de `analise`, quando ela
// para de consultar e o texto de cada código fixo. Só dados sintéticos.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { analiseFalsa } from "../test/servidorDaInvestigacao";
import {
  analiseAindaMuda,
  criarEsperaPelaAnalise,
  ESPERA_PELA_ANALISE_MS,
  lerAnalise,
  situacaoDaAnalise,
} from "./analise";
import {
  desfechoDoPasso,
  fraseDaIa,
  fraseDoAlvo,
  fraseDoCodigo,
  fraseDoMotivo,
  fraseDoSite,
  nomeDoPasso,
  resumoDaAnalise,
  rotuloDaOferta,
} from "./analiseFrases";
import { lerInvestigacao } from "./investigacao";
import { FRASE_DESCONHECIDA } from "./investigacaoFrases";

const COMPLETA = analiseFalsa("concluida", {
  situacao_do_site: "confirmada",
  passos: [
    { passo: "preparar_analise", estado: "concluido", codigo: null },
    { passo: "registrar_claims", estado: "concluido", codigo: "outro_cnpj" },
    { passo: "registrar_claims", estado: "falhou", codigo: "conteudo_ausente" },
  ],
  ofertas: [
    {
      oferta_id: "oferta-1",
      estado: "pendente",
      motivos: ["sem_sinal", "sem_pergunta"],
      codigo_da_ia: "sem_sinal",
    },
  ],
});

describe("leitura do campo analise", () => {
  it("lê estado, situações, passos e ofertas, com uma chave por passo", () => {
    const lida = lerAnalise(COMPLETA);
    expect(lida).toMatchObject({
      estado: "concluida",
      situacao_do_alvo: "resolvido",
      situacao_do_site: "confirmada",
      passos: [
        { passo: "preparar_analise", estado: "concluido", codigo: null },
        {
          passo: "registrar_claims",
          estado: "concluido",
          codigo: "outro_cnpj",
        },
        {
          passo: "registrar_claims",
          estado: "falhou",
          codigo: "conteudo_ausente",
        },
      ],
      ofertas: [
        {
          estado: "pendente",
          motivos: ["sem_sinal", "sem_pergunta"],
          codigo_da_ia: "sem_sinal",
        },
      ],
    });
    const chaves = lida?.passos.map((p) => p.chave) ?? [];
    expect(new Set(chaves).size).toBe(3);
  });

  it("chega pelo bloco da investigação, e sem ele é nulo", () => {
    expect(lerInvestigacao({ analise: COMPLETA }).analise?.estado).toBe(
      "concluida",
    );
    expect(lerInvestigacao({ analise: null }).analise).toBeNull();
    expect(lerInvestigacao({}).analise).toBeNull();
  });

  // Cada caso vai dentro de um array: solto, o `[]` seria lido como "sem argumentos".
  it.each([[undefined], [null], ["texto"], [3], [[]]])(
    "%j é análise nenhuma",
    (v) => {
      expect(lerAnalise(v)).toBeNull();
    },
  );

  it("um campo fora do formato não derruba a leitura", () => {
    expect(
      lerAnalise({
        estado: "novo",
        passos: [null, {}, "x", { passo: "avaliar_fit" }],
        ofertas: "y",
      }),
    ).toMatchObject({
      estado: "desconhecido",
      situacao_do_alvo: null,
      situacao_do_site: null,
      passos: [{ passo: "avaliar_fit", estado: "desconhecido", codigo: null }],
      ofertas: [],
    });
    const [oferta] =
      lerAnalise({ estado: "rodando", ofertas: [{ motivos: "x" }] })?.ofertas ??
      [];
    expect(oferta).toMatchObject({
      estado: "desconhecido",
      motivos: [],
      codigo_da_ia: null,
    });
  });
});

const analise = (estado: string) => lerAnalise(analiseFalsa(estado));

describe("quando parar de consultar", () => {
  it.each([
    ["rodando", null, true, false, "antes_do_fim", true],
    ["desconhecido", null, true, false, "antes_do_fim", true],
    ["cancelada", null, true, false, "sem_conclusao", false],
    ["falhou", null, true, false, "sem_conclusao", false],
    ["concluida", null, true, false, "aguardando", true],
    ["concluida", null, null, false, "aguardando", true],
    ["concluida", null, true, true, "nao_apareceu", false],
    ["concluida", null, false, false, "leitura_desligada", false],
    ["concluida", "na_fila", true, false, "em_andamento", true],
    ["concluida", "rodando", true, true, "em_andamento", true],
    ["concluida", "concluida", true, false, "encerrada", false],
    ["concluida", "falhou", true, false, "encerrada", false],
    ["concluida", "cancelada", false, false, "encerrada", false],
  ] as const)(
    "investigação %s, análise %s, leitor %s, vencida %s: %s",
    (estado, daAnalise, leituraAtiva, vencida, esperada, muda) => {
      const situacao = situacaoDaAnalise(
        estado,
        daAnalise && analise(daAnalise),
        { leituraAtiva, vencida },
      );
      expect(situacao).toBe(esperada);
      expect(analiseAindaMuda(situacao)).toBe(muda);
    },
  );
});

describe("a espera pela análise", () => {
  const AGORA = "2026-01-10T12:00:00Z";
  const adiantar = (ms: number) => vi.setSystemTime(Date.now() + ms);
  const haMinutos = (minutos: number) =>
    new Date(Date.parse(AGORA) - minutos * 60_000).toISOString();

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(AGORA));
  });
  afterEach(() => vi.useRealTimers());

  it("é de cinco minutos", () => {
    expect(ESPERA_PELA_ANALISE_MS).toBe(300_000);
  });

  it("conta a partir do fim que a tela viu, mesmo com data antiga no servidor", () => {
    const vencida = criarEsperaPelaAnalise();
    expect(vencida("a", "rodando", null)).toBe(false);
    expect(vencida("a", "concluida", haMinutos(90))).toBe(false);
    adiantar(ESPERA_PELA_ANALISE_MS - 1);
    expect(vencida("a", "concluida", haMinutos(90))).toBe(false);
    adiantar(1);
    expect(vencida("a", "concluida", haMinutos(90))).toBe(true);
  });

  it("aberta já terminada há mais de cinco minutos, vence na hora", () => {
    const vencida = criarEsperaPelaAnalise();
    expect(vencida("a", "concluida", haMinutos(5))).toBe(true);
  });

  it("aberta já terminada há pouco, espera só o que falta", () => {
    const vencida = criarEsperaPelaAnalise();
    expect(vencida("a", "concluida", haMinutos(4))).toBe(false);
    adiantar(59_999);
    expect(vencida("a", "concluida", haMinutos(4))).toBe(false);
    adiantar(1);
    expect(vencida("a", "concluida", haMinutos(4))).toBe(true);
  });

  it.each([null, "não é data", "2027-01-01T00:00:00Z"])(
    "com a data do fim %s, conta a partir de quando a viu",
    (terminadaEm) => {
      const vencida = criarEsperaPelaAnalise();
      expect(vencida("a", "concluida", terminadaEm)).toBe(false);
      adiantar(ESPERA_PELA_ANALISE_MS);
      expect(vencida("a", "concluida", terminadaEm)).toBe(true);
    },
  );

  it("cada execução tem a sua espera", () => {
    const vencida = criarEsperaPelaAnalise();
    expect(vencida("a", "concluida", null)).toBe(false);
    adiantar(ESPERA_PELA_ANALISE_MS);
    expect(vencida("b", "concluida", null)).toBe(false);
    expect(vencida("a", "concluida", null)).toBe(true);
  });
});

describe("um texto por código fixo", () => {
  it.each([
    ["preparar_analise", "Preparar a análise"],
    ["registrar_cadastro", "Consultar o cadastro da empresa"],
    ["registrar_claims", "Registrar o que uma página afirma"],
    ["avaliar_cobertura", "Conferir o que falta saber"],
    ["avaliar_fit", "Calcular o Fit"],
    ["montar_oportunidade", "Montar a oportunidade"],
    ["qualificar", "Conferir o perfil de cliente ideal"],
    ["ordenar", "Definir a prioridade"],
  ])("passo %s", (passo, texto) => {
    expect(nomeDoPasso(passo)).toBe(texto);
  });

  it.each([
    ["concluido", "feito"],
    ["falhou", "falhou"],
  ])("passo %s", (estado, texto) => {
    expect(desfechoDoPasso(estado)).toBe(texto);
  });

  it.each([
    ["preparar_analise_falhou", "Não foi possível preparar a análise."],
    [
      "registrar_cadastro_falhou",
      "Não foi possível consultar o cadastro. A análise segue sem ele.",
    ],
    [
      "registrar_claims_falhou",
      "Não foi possível anotar uma página. A análise segue sem ela.",
    ],
    [
      "avaliar_cobertura_falhou",
      "Não foi possível conferir o que falta saber. A análise segue sem esse resumo.",
    ],
    [
      "avaliar_fit_falhou",
      "Não foi possível calcular o Fit. A análise segue sem a nota.",
    ],
    ["montar_oportunidade_falhou", "Não foi possível montar a oportunidade."],
    [
      "qualificar_falhou",
      "Não foi possível comparar com o perfil de cliente ideal.",
    ],
    ["ordenar_falhou", "Não foi possível ordenar as oportunidades."],
    [
      "conteudo_vencido",
      "O conteúdo da página foi descartado por prazo. Analisar de novo pede uma nova leitura do site.",
    ],
    ["conteudo_ausente", "O conteúdo da página não está mais guardado."],
    [
      "conteudo_ilegivel",
      "Não foi possível ler o conteúdo guardado da página.",
    ],
    [
      "conteudo_alterado",
      "O conteúdo guardado da página mudou e não pode ser usado.",
    ],
    ["outro_cnpj", "O site mostra outro CNPJ."],
    [
      "cnpj_sem_vinculo",
      "O site mostra um CNPJ que não foi possível ligar a esta empresa.",
    ],
  ])("código de passo %s", (codigo, frase) => {
    expect(fraseDoCodigo(codigo)).toBe(frase);
  });

  it.each([
    ["confirmada", "O site mostra o CNPJ desta empresa."],
    [
      "sem_cnpj",
      "O site não mostra CNPJ. As informações dele não confirmam a identidade da empresa.",
    ],
    [
      "varias_unidades",
      "O site mostra CNPJs de mais de uma unidade desta empresa.",
    ],
    [
      "divergente",
      "O site mostra um CNPJ que não foi possível ligar a esta empresa.",
    ],
  ])("situação do site %s", (situacao, frase) => {
    expect(fraseDoSite(situacao)).toBe(frase);
  });

  it("alvo ambíguo é explicado; resolvido não precisa de texto", () => {
    expect(fraseDoAlvo("ambiguo")).toBe(
      "Há mais de uma empresa que pode ser esta, e o Sift não escolhe sozinho. Por isso não há oportunidade.",
    );
    expect(fraseDoAlvo("resolvido")).toBeNull();
  });

  it.each([
    ["fundamentada", "Fundamentada", "ok"],
    ["pendente", "Pendente", "warn"],
    ["contraindicada", "Contraindicada", "warn"],
  ])("oportunidade %s", (estado, texto, classe) => {
    expect(rotuloDaOferta(estado)).toEqual({ texto, classe });
  });

  it.each([
    ["completa", "Análise completa."],
    [
      "contraindicacao_sustentada",
      "O site mostra um motivo concreto para não oferecer isto a esta empresa.",
    ],
    [
      "fit_proibido",
      "O site mostra uma venda que não é permitida, então esta oferta não se aplica a esta empresa.",
    ],
    [
      "fit_nulo",
      "Não deu para calcular o Fit (o quanto a oferta combina com a empresa).",
    ],
    ["sem_sinal", "Nenhum sinal foi encontrado nas fontes desta empresa."],
    ["sem_hipotese", "Falta uma hipótese de como a oferta ajudaria."],
    [
      "sem_pergunta",
      "Falta uma pergunta para confirmar a necessidade com a empresa.",
    ],
  ])("motivo %s", (motivo, frase) => {
    expect(fraseDoMotivo(motivo)).toBe(frase);
  });

  it.each([
    ["ia_nao_configurada", "A IA não está configurada neste servidor."],
    ["sem_orcamento_de_tokens", "O limite confirmado de tokens de IA acabou."],
    [
      "fit_abaixo_do_minimo",
      "O Fit não chegou ao mínimo para pedir uma proposta à IA.",
    ],
    ["sem_pagina", "Não havia texto do site para a IA ler."],
    ["pagina_de_erro", "A página lida era uma página de erro."],
    [
      "sem_trecho_valido",
      "Não há um trecho válido do site para sustentar o Fit.",
    ],
    ["sem_dados", "O site não tinha informação suficiente para avaliar o Fit."],
    ["avaliado", "O Fit foi avaliado."],
    ["proposta", "A IA fez uma proposta."],
    ["sem_proposta", "A IA não devolveu proposta."],
    [
      "sem_sinal",
      "Sem sinal citável, a IA não foi consultada para a proposta.",
    ],
    [
      "provedor_sem_teto",
      "O provedor de IA não permite limitar o gasto, então não foi consultado.",
    ],
    ["limite_de_tokens", "O pedido ficou grande demais para o limite da IA."],
    [
      "criterios_demais",
      "O portfólio tem produtos ou critérios demais para uma análise. Arquive produtos ou reduza critérios.",
    ],
    ["prazo_esgotado", "A IA demorou demais para responder."],
    ["falha_do_provedor", "O serviço de IA falhou."],
    ["resposta_invalida", "A IA respondeu fora do formato esperado."],
    [
      "citacao_fora_da_entrada",
      "A IA citou algo que não estava no que recebeu, e a resposta foi descartada.",
    ],
    [
      "texto_recusado",
      "O texto da IA foi recusado (por exemplo, por copiar um contato).",
    ],
  ])("código da IA %s", (codigo, frase) => {
    expect(fraseDaIa(codigo)).toBe(frase);
  });

  it("código que a tela não conhece tem um texto neutro, sem o código", () => {
    for (const novo of [
      "codigo_novo",
      "toString",
      "__proto__",
      "constructor",
    ]) {
      expect(fraseDoCodigo(novo)).toBe(FRASE_DESCONHECIDA);
      expect(fraseDoMotivo(novo)).toBe(FRASE_DESCONHECIDA);
      expect(fraseDaIa(novo)).toBe(FRASE_DESCONHECIDA);
      expect(fraseDoSite(novo)).toBe(FRASE_DESCONHECIDA);
      expect(fraseDoAlvo(novo)).toBe(FRASE_DESCONHECIDA);
      expect(nomeDoPasso(novo)).toBe("Um passo que esta tela não reconhece");
      expect(desfechoDoPasso(novo)).toBe("situação não reconhecida");
      expect(rotuloDaOferta(novo)).toEqual({
        texto: "Situação não reconhecida",
        classe: "neutral",
      });
    }
    expect(FRASE_DESCONHECIDA).not.toMatch(/_/);
  });
});

describe("o resumo que o leitor de tela ouve", () => {
  it.each([
    ["na_fila", "A análise está na fila. Começa sozinha."],
    ["pausando", "A análise está pausando."],
    ["pausada", "A análise está pausada."],
    ["cancelando", "A análise está sendo cancelada."],
    ["desconhecido", "Situação da análise não reconhecida."],
  ])("análise %s", (estado, texto) => {
    expect(resumoDaAnalise("em_andamento", analise(estado))).toBe(texto);
  });

  it.each([
    ["concluida", "Análise concluída."],
    ["falhou", "A análise falhou."],
    ["cancelada", "A análise foi cancelada."],
  ])("análise encerrada %s", (estado, texto) => {
    expect(resumoDaAnalise("encerrada", analise(estado))).toBe(texto);
  });

  it("em andamento, diz o último passo encerrado", () => {
    const emCurso = lerAnalise(
      analiseFalsa("rodando", {
        passos: [
          { passo: "preparar_analise", estado: "concluido", codigo: null },
          {
            passo: "avaliar_fit",
            estado: "falhou",
            codigo: "avaliar_fit_falhou",
          },
        ],
      }),
    );
    expect(resumoDaAnalise("em_andamento", emCurso)).toBe(
      "Análise em andamento. Último passo: Calcular o Fit (falhou).",
    );
    expect(resumoDaAnalise("em_andamento", analise("rodando"))).toBe(
      "Análise em andamento.",
    );
  });

  it.each([
    ["antes_do_fim", "A análise começa quando a investigação terminar."],
    [
      "sem_conclusao",
      "Sem análise: só uma investigação concluída é analisada.",
    ],
    [
      "aguardando",
      "A investigação terminou. Esperando a análise começar; pode demorar quando há outras na fila.",
    ],
    [
      "leitura_desligada",
      "Sem análise: a leitura de sites está desligada neste servidor.",
    ],
    [
      "nao_apareceu",
      "A análise ainda não apareceu. A tela parou de conferir sozinha.",
    ],
  ] as const)("sem análise: %s", (situacao, texto) => {
    expect(resumoDaAnalise(situacao, null)).toBe(texto);
  });
});
