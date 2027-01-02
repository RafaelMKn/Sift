"""Critérios de aceite da #414 sobre SQLite, com sites, catálogo e IA sintéticos."""

import json

import pytest
from analise_sintetica import CNPJ, FILIAL, TRECHO
from duravel_sintetico import WS
from prospeccao_sintetica import (
    Contador,
    dados_do_candidato,
    gravar_prospeccao,
    novo_servico,
)
from test_analise_duravel import (
    PAGINA,
    Ia,
    Queda,
    analisar,
    contar,
    correr,
    investigar,
    orcamento,
    relogio,
    reservas,
)
from test_investigacao_servico import A, B, Servidor, servico, site

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.erros import ExecucaoInvalida
from raio_x.execucao.analise import ServicoAnalise
from raio_x.execucao.investigacao_modelo import OrcamentoDaInvestigacao
from raio_x.oportunidades.servico import ServicoOportunidades

pytestmark = pytest.mark.integracao


def investigar_varios(arm, agora, candidatos, paginas, *, tokens=0, prospeccao="p-1"):
    """Uma prospecção com os candidatos dados (domínio, tipo, CNPJ), já investigada."""
    dados = []
    for n, (dominio, tipo, cnpj) in enumerate(candidatos, 1):
        d = dados_do_candidato(n)
        d["candidato"].update(dominio=dominio, tipo_negocio=tipo, cnpj=cnpj)
        dados.append((f"osm:node:{n}", d))
    sha = prospeccao[-1] * 64  # outro plano, outra investigação
    gravar_prospeccao(arm, WS, run_id=prospeccao, candidatos=dados, plano_sha256=sha)
    runs = [
        run
        for _, run in novo_servico(arm, None, WS, gerar_id=Contador(prospeccao))
        .selecionar(prospeccao, modo="automatica", identidades=None)
        .execucoes
    ]
    s = servico(arm, Servidor(**paginas), agora=agora, ia_com_limite=tokens > 0)
    s.iniciar(
        prospeccao,
        orcamento=OrcamentoDaInvestigacao(
            8 * len(dados), 10 * 1024**2 * len(dados), tokens
        ),
        sites=[site(n, c[0]) for n, c in enumerate(candidatos, 1)],
    )
    for run in runs:
        s.executar(run)
        assert s.ler(run).estado == "concluida"
    return runs


def pagina(nome, texto):
    return (
        '<script type="application/ld+json">'
        f'{{"@type":"Organization","legalName":"{nome}"}}</script><p>{texto}</p>'
    )


@pytest.mark.parametrize(
    ("tipo", "texto"),
    [
        ("clinica", "Agende sua consulta com nossa equipe de atendimento"),
        ("ecommerce", "Adicione ao carrinho e acompanhe seu pedido"),
        ("saas", "Software por assinatura para equipes que controlam pedidos"),
        ("b2b_servicos", "Consultoria para empresas que terceirizam operações"),
    ],
)
def test_criterio_1_cada_tipo_de_negocio_chega_a_oportunidade(
    arm: ArmazenamentoSqlite, tipo: str, texto: str
) -> None:
    agora = relogio()
    (run,) = investigar_varios(
        arm, agora, [(A, tipo, None)], {A: pagina("Negócio Modelo", texto)}
    )
    s = analisar(arm, agora)
    correr(s)
    lida = servico(arm, analise=s).ler(run).como_dict()["analise"]
    assert lida["estado"] == "concluida", lida
    assert [o["oferta_id"] for o in lida["ofertas"]] == ["oferta"]
    assert contar(arm, "oportunidade") == 1
    assert contar(arm, "claim") >= 1


def test_criterio_4_duas_filiais_viram_uma_company_e_duas_unidades(
    arm: ArmazenamentoSqlite,
) -> None:
    agora = relogio()
    investigar_varios(
        arm,
        agora,
        [(A, "saas", CNPJ), (B, "saas", FILIAL)],
        {A: PAGINA, B: PAGINA},
    )
    correr(analisar(arm, agora))
    assert contar(arm, "company") == 1
    assert contar(arm, "establishment") == 2


@pytest.mark.parametrize(("saldo", "chamam"), [("um", 1), ("dois", 2)])
def test_criterio_5_duas_analises_ao_mesmo_tempo_nao_passam_do_limite(
    arm: ArmazenamentoSqlite, tmp_path, saldo: str, chamam: int
) -> None:
    agora = relogio()
    # Primeiro mede o que a chamada reserva, para o saldo não depender de um número mágico.
    medida = {}
    sonda = Ia()
    run = investigar(arm, agora, tokens=400_000)

    def medir(*args):
        (medida["reserva"],) = arm.tx.execute(
            "SELECT estimativa_tokens FROM orcamento_reserva"
        ).fetchone()
        return sonda.sim.fit(*args)

    sonda.ia = type(sonda.ia)("anthropic", "simulado", medir, sonda.propor)
    s = analisar(arm, agora, sonda.ia)
    correr(s)
    assert s.ler(run).estado == "concluida"

    limite = medida["reserva"] * (1 if saldo == "um" else 4)
    with ArmazenamentoSqlite.abrir(tmp_path / "outro") as novo:
        runs = investigar_varios(
            novo,
            agora,
            [(A, "saas", None), (B, "saas", None)],
            {A: PAGINA, B: PAGINA},
            tokens=limite,
        )
        primeira, segunda = Ia(), Ia()
        dentro = []
        with ArmazenamentoSqlite.abrir(tmp_path / "outro") as paralelo:
            outra = analisar(paralelo, agora, segunda.ia)

            def fit_com_a_outra_no_meio(*args):
                # A primeira está com a reserva aberta: a segunda roda inteira agora.
                if not dentro:
                    dentro.append(True)
                    outra.criar(runs[1])
                    outra.executar(runs[1])
                return primeira.sim.fit(*args)

            com_pausa = type(primeira.ia)(
                "anthropic", "simulado", fit_com_a_outra_no_meio, primeira.propor
            )
            um = analisar(novo, agora, com_pausa)
            um.criar(runs[0])
            um.executar(runs[0])
            assert dentro
            assert um.ler(runs[0]).estado == "concluida"
            assert um.ler(runs[1]).estado == "concluida"
        chamaram = sum(bool(i.sim.pedidos) for i in (primeira, segunda))
        assert chamaram == chamam
        assert orcamento(novo) <= limite
        assert reservas(novo) == 0


def codigos(s, run):
    return [o.codigo_da_ia for o in s.ler(run).ofertas]


def duas_prospeccoes(arm, agora, ia_da_primeira, ia_da_segunda):
    """A mesma empresa e a mesma página, analisadas em duas prospecções."""
    saida = []
    for prospeccao, ia in (("p-1", ia_da_primeira), ("p-2", ia_da_segunda)):
        (run,) = investigar_varios(
            arm,
            agora,
            [(A, "saas", CNPJ)],
            {A: PAGINA},
            tokens=200_000,
            prospeccao=prospeccao,
        )
        s = analisar(arm, agora, ia)
        correr(s)
        assert s.ler(run).estado == "concluida", s.ler(run)
        saida.append(codigos(s, run))
        agora.avancar(seconds=60)
    return saida


def test_criterio_7_ia_configurada_depois_grava_a_segunda_analise(
    arm: ArmazenamentoSqlite,
) -> None:
    ia = Ia()
    saida = duas_prospeccoes(arm, relogio(), None, ia.ia)
    assert saida == [["ia_nao_configurada"], ["proposta"]]
    assert contar(arm, "oportunidade") == 2


def test_criterio_7_par_a_mesma_ia_duas_vezes_grava_uma(
    arm: ArmazenamentoSqlite,
) -> None:
    ia = Ia()
    saida = duas_prospeccoes(arm, relogio(), ia.ia, ia.ia)
    assert saida == [["proposta"], ["proposta"]]
    assert contar(arm, "oportunidade") == 1
    # Critério 8, par: a resposta existia, nenhuma chamada nova de proposta.
    assert [p[0] for p in ia.sim.pedidos].count("proposta") == 1


def test_criterio_8_provedor_volta_e_a_analise_seguinte_chama_a_ia(
    arm: ArmazenamentoSqlite,
) -> None:
    fora = Ia()

    def falhar(*args, **kwargs):
        raise ConnectionError("fora do ar")

    caida = type(fora.ia)("anthropic", "simulado", fora.fit, falhar)
    de_volta = Ia()
    saida = duas_prospeccoes(arm, relogio(), caida, de_volta.ia)
    assert saida == [["falha_do_provedor"], ["proposta"]]
    assert [p[0] for p in de_volta.sim.pedidos].count("proposta") == 1


def test_criterio_8_ia_configurada_e_fora_do_ar_mostra_a_falha(
    arm: ArmazenamentoSqlite,
) -> None:
    fora = Ia()

    def falhar(*args, **kwargs):
        raise ConnectionError("fora do ar")

    caida = type(fora.ia)("anthropic", "simulado", fora.fit, falhar)
    saida = duas_prospeccoes(arm, relogio(), None, caida)
    assert saida == [["ia_nao_configurada"], ["falha_do_provedor"]]


def test_pausa_e_cancelamento_entre_passos(
    arm: ArmazenamentoSqlite, monkeypatch: pytest.MonkeyPatch
) -> None:
    agora = relogio()
    run = investigar(arm, agora)
    s = analisar(arm, agora)
    analise = s.criar(run)
    assert analise is not None
    s.ciclo.pedir_pausa(WS, analise)
    assert s.pendente() is None
    s.executar(run)
    assert s.ler(run).passos == ()
    s.ciclo.pedir_cancelamento(WS, analise)
    s.executar(run)
    assert s.ler(run).estado == "cancelada"
    assert contar(arm, "oportunidade") == 0


def test_criterio_12_leitura_e_log_sem_dado_privado(
    arm: ArmazenamentoSqlite, caplog: pytest.LogCaptureFixture
) -> None:
    agora = relogio()
    (run,) = investigar_varios(arm, agora, [(A, "saas", CNPJ)], {A: PAGINA})
    s = analisar(arm, agora)
    correr(s)
    monitor = servico(arm, analise=s).ler(run)
    exposto = repr(s.ler(run)) + str(monitor.como_dict()["analise"]) + caplog.text
    for privado in (CNPJ, "Oficina Modelo", "Atendimento dedicado"):
        assert privado not in exposto


def test_criterio_2_so_investigacao_de_prospeccao_concluida_ganha_analise(
    arm: ArmazenamentoSqlite,
) -> None:
    agora = relogio()
    s = analisar(arm, agora)
    for tipo in ("avulsa", "lote"):
        try:
            arm.execucao.inserir_execucao(
                WS, f"run-{tipo}", tipo, None, agora().isoformat()
            )
        except ExecucaoInvalida:
            continue
        assert s.criar(f"run-{tipo}") is None
    assert s.pendente() is None
    assert contar(arm, "company") == 0


PERFIL = "perfilamostra"
PAGINA_COM_CONTATO = (
    '<script type="application/ld+json">'
    '{"@type":"Organization","legalName":"Oficina Modelo",'
    f'"sameAs":["https://www.instagram.com/{PERFIL}"]}}</script>'
    "<p>Atendimento dedicado a equipes que controlam pedidos</p>"
)


def test_gravador_recebe_os_contatos_e_recusa_a_copia_deles(
    arm: ArmazenamentoSqlite, monkeypatch: pytest.MonkeyPatch
) -> None:
    agora = relogio()
    run = investigar(arm, agora, tokens=400_000, pagina=PAGINA_COM_CONTATO)
    ia = Ia()
    ia.sim.frase = f"A equipe do instagram {PERFIL} pode organizar melhor os pedidos"
    recebidos: list[set[str]] = []
    original = ServicoOportunidades.registrar_analise

    def anotar(self, entrada, **kw):
        recebidos.append({s.claim.campo for s in entrada.claims})
        return original(self, entrada, **kw)

    monkeypatch.setattr(ServicoOportunidades, "registrar_analise", anotar)
    s = analisar(arm, agora, ia.ia)
    correr(s)

    assert recebidos and all("perfil_social" in campos for campos in recebidos)
    pedidos = [texto for tipo, texto in ia.sim.pedidos if tipo == "proposta"]
    assert pedidos and not any(PERFIL in texto for texto in pedidos)
    assert [o.codigo_da_ia for o in s.ler(run).ofertas] == ["texto_recusado"]
    (hipotese,) = arm.tx.execute(
        "SELECT hipotese FROM oportunidade_proposicao"
    ).fetchone()
    assert hipotese is None
    assert contar(arm, "briefing_versao") == 0  # nada de texto livre de pessoa


def test_evidencia_de_outro_alvo_nao_sustenta_o_fit(
    arm: ArmazenamentoSqlite, monkeypatch: pytest.MonkeyPatch
) -> None:
    agora = relogio()
    investigar_varios(
        arm,
        agora,
        [(A, "saas", CNPJ), (B, "saas", None)],
        {A: PAGINA, B: pagina("Loja Exemplo", TRECHO)},
        tokens=400_000,
    )
    ia = Ia()
    original = ServicoAnalise._fazer

    def parar_antes_de_montar(passos, item):
        if item.acao == "montar_oportunidade" and contar(arm, "oportunidade"):
            raise Queda
        return original(passos, item)

    monkeypatch.setattr(ServicoAnalise, "_fazer", staticmethod(parar_antes_de_montar))
    s = analisar(arm, agora, ia.ia)
    with pytest.raises(Queda):
        correr(s)
    monkeypatch.undo()
    (alheia,) = arm.tx.execute(
        "SELECT evidence_id FROM oportunidade_fit_evidencia"
    ).fetchone()
    feitas = arm.tx.execute(
        "SELECT work_item_id,investigation_run_id,resultado_parcial FROM work_item"
        " WHERE acao='avaliar_fit'"
    ).fetchall()
    gravada = contar(arm, "oportunidade")
    trocadas = 0
    for item, _, bruto in feitas:
        dados = json.loads(bruto)
        for fit in dados["conteudo"]:
            if fit["evidence_ids"] and alheia not in fit["evidence_ids"]:
                fit["evidence_ids"] = [alheia]
                for criterio in fit["criterios"]:
                    criterio["evidence_id"] = alheia
                trocadas += 1
                arm.tx.execute(
                    "UPDATE work_item SET resultado_parcial=? WHERE work_item_id=?",
                    (json.dumps(dados), item),
                )
    assert trocadas == 1
    agora.avancar(seconds=421)
    outro = analisar(arm, agora, ia.ia)
    outro.ciclo.recuperar_apos_reinicio([WS])
    correr(outro)
    assert contar(arm, "oportunidade") == gravada == 1
