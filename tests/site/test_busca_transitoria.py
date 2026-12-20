"""Busca transitória (#230), com DNS, busca e leitura simulados e Policy Gate real."""

import json
import logging
from dataclasses import asdict, replace
from unittest.mock import Mock, call

import pytest
from catalogo_sintetico import cnpj_sintetico
from site_conector import CNPJ, CNPJ_OUTRO, PUBLICO, formatado, html

from raio_x import arquivos, exportar
from raio_x.db.sqlite_execucao import ExecucaoSqlite
from raio_x.db.sqlite_grafo import GrafoSqlite
from raio_x.empresas import normalizar_cnpj
from raio_x.pistas import (
    DIREITOS_PADRAO,
    Clue,
    Direitos,
    Edge,
    EvidenciaRef,
    Node,
    Origem,
    PolicyGate,
    Relacao,
    Roteador,
)
from raio_x.site.busca_transitoria import Confirmacao, Desconhecido, buscar_dominio
from raio_x.site.conector import LIMITE_DE_CANDIDATOS
from raio_x.site.extracao import DadosDoSite, extrair
from raio_x.site.manifesto import FONTE_SITES

ALVO = Clue(Node("cnpj", CNPJ), "completo")
BUSCA = "Busca web"
LIVRE = Direitos("permitido", executar=True, repassar=True)
DIREITOS = {**DIREITOS_PADRAO, BUSCA: LIVRE}
MARCA = "pista-exclusiva-230"
URL = f"https://www.example.com/{MARCA}?posicao=1"
OUTRA = "https://example.org/"
PAGINA = "https://example.com/sobre"


def pagina(url=PAGINA, texto=None):
    if texto is None:
        texto = f"CNPJ {formatado(CNPJ)}"
    return extrair(url, html(f"<p>{texto}</p>").decode())


def executar(consultar, ler_site, alvo=ALVO, **opcoes):
    return buscar_dominio(
        alvo,
        consultar=consultar,
        ler_site=ler_site,
        resolvedor=opcoes.pop("resolvedor", lambda _: [PUBLICO]),
        guardrail_url=opcoes.pop("guardrail_url", lambda _: {"decisao": "APROVADA"}),
        **opcoes,
    )


def descoberta(fonte, alvo=ALVO):
    de = Node("dominio", "example.net")
    origem = Origem("adaptador", fonte, de)
    aresta = Edge(Relacao.DECLARA, de, alvo.recurso, origem, EvidenciaRef("referencia"))
    return replace(alvo, aresta=aresta)


@pytest.mark.parametrize(
    ("opcoes", "motivo"),
    [
        ({}, "destino_sem_direito"),
        ({"direitos": {BUSCA: replace(LIVRE, repassar=False)}}, "origem_sem_direito"),
        ({"direitos": {BUSCA: replace(LIVRE, executar=False)}}, "destino_sem_direito"),
        (
            {"direitos": {BUSCA: replace(LIVRE, condicao="consulta_avulsa")}},
            "fonte_condicional_sem_contexto",
        ),
        ({"direitos": DIREITOS, "alvo": descoberta("Instagram")}, "origem_sem_direito"),
        (
            {"direitos": DIREITOS, "alvo": descoberta("inexistente")},
            "origem_desconhecida",
        ),
        (
            {
                "direitos": DIREITOS,
                "alvo": Clue(Node("dominio", "example.org"), "completo"),
            },
            "alvo_invalido",
        ),
        (
            {
                "direitos": DIREITOS,
                "alvo": replace(
                    descoberta(FONTE_SITES), recurso=Node("cnpj", CNPJ_OUTRO)
                ),
            },
            "alvo_invalido",
        ),
        (
            {
                "direitos": DIREITOS,
                "alvo": Clue(
                    Node("cnpj", CNPJ[:-1] + str((int(CNPJ[-1]) + 1) % 10)), "completo"
                ),
            },
            "identidade_invalida",
        ),
    ],
)
def test_sem_consulta_nem_leitura(opcoes, motivo):
    busca, leitor, dns = Mock(), Mock(), Mock()
    assert executar(busca, leitor, resolvedor=dns, **opcoes) == Desconhecido(motivo)
    for operacao in busca, leitor, dns:
        operacao.assert_not_called()


@pytest.mark.parametrize(
    ("url", "opcoes", "motivo"),
    [
        (URL, {"direitos": {BUSCA: LIVRE}}, "destino_desconhecido"),
        (
            URL,
            {"direitos": {**DIREITOS, FONTE_SITES: replace(LIVRE, executar=False)}},
            "destino_sem_direito",
        ),
        (
            URL,
            {
                "guardrail_url": lambda url: {
                    "decisao": "REVISAR" if MARCA in url else "APROVADA"
                }
            },
            "url_exige_revisao",
        ),
        (
            URL,
            {
                "resolvedor": lambda host: [
                    "127.0.0.1" if host == "example.com" else PUBLICO
                ]
            },
            "dns_resolve_para_interno",
        ),
        ("https://localhost/", {}, "host_privado_ou_reservado"),
        ("", {}, "identidade_invalida"),
        ("file:///pista", {}, "identidade_invalida"),
        ("https://example.org/\na", {}, "identidade_invalida"),
    ],
)
def test_inelegivel_nao_chama_leitor(url, opcoes, motivo):
    leitor = Mock()
    opcoes = {"direitos": DIREITOS, **opcoes}
    assert executar(lambda _: [url], leitor, **opcoes) == Desconhecido(motivo)
    leitor.assert_not_called()


def test_proveniencia_e_ordem(monkeypatch):
    passos = []
    avaliar = PolicyGate.avaliar

    def observar(gate, acao, manifesto, pista):
        passos.append((pista.origem.fonte, manifesto.politica, acao.recurso.valor))
        return avaliar(gate, acao, manifesto, pista)

    monkeypatch.setattr(PolicyGate, "avaliar", observar)
    alvo = descoberta("Dados abertos RFB/CNPJ")

    def consultar(cnpj):
        passos.append(("busca", cnpj))
        return [URL]

    def ler(dominio):
        passos.append(("leitura", dominio))
        return pagina()

    assert executar(consultar, ler, alvo, direitos=DIREITOS) == Confirmacao(
        "example.com", PAGINA
    )
    assert passos == [
        ("Dados abertos RFB/CNPJ", BUSCA, CNPJ),
        ("busca", CNPJ),
        (BUSCA, FONTE_SITES, URL),
        (BUSCA, FONTE_SITES, "example.com"),
        ("leitura", "example.com"),
    ]


@pytest.mark.parametrize(
    ("dados", "motivo"),
    [
        (None, "site_indisponivel"),
        (pagina(texto="Clínica Teste"), "sem_evidencia"),
        (pagina(texto=f"CNPJ {formatado(CNPJ_OUTRO)}"), "cnpj_divergente"),
        (
            pagina(texto=f"CNPJ {formatado(CNPJ)} e CNPJ {formatado(CNPJ_OUTRO)}"),
            "cnpj_ambiguo",
        ),
        (pagina(OUTRA), "redirect_para_fora"),
        (pagina("http://example.com/"), "esquema_rebaixado"),
        (replace(pagina(OUTRA), url=PAGINA), "cnpj_ambiguo"),
        (
            pagina(
                texto='<script type="application/ld+json">{"@type":"Organization","name":"Clínica Teste","url":"https://example.com/"}</script>'
            ),
            "sem_cnpj_confirmado",
        ),
    ],
)
def test_sem_prova_inequivoca(dados, motivo):
    assert executar(
        lambda _: [URL], lambda _: dados, direitos=DIREITOS
    ) == Desconhecido(motivo)


@pytest.mark.parametrize(
    ("segunda", "motivo"),
    [
        (pagina(OUTRA), "mais_de_um_dominio_com_o_cnpj"),
        (None, "site_indisponivel"),
        (RuntimeError(MARCA), "falha_na_verificacao"),
    ],
)
def test_nao_publica_primeira_prova_parcial(segunda, motivo):
    leitor = Mock(side_effect=[pagina(), segunda])
    resultado = executar(lambda _: [URL, OUTRA], leitor, direitos=DIREITOS)
    assert resultado == Desconhecido(motivo)
    assert leitor.call_args_list == [call("example.com"), call("example.org")]


def test_limite_repeticao_e_url_coincidente():
    leitor = Mock(return_value=pagina())
    busca = Mock(return_value=[PAGINA, URL] + [URL] * (LIMITE_DE_CANDIDATOS - 2))
    for _ in range(2):
        assert executar(busca, leitor, direitos=DIREITOS) == Confirmacao(
            "example.com", PAGINA, FONTE_SITES
        )
    assert leitor.call_args_list == [call("example.com")] * 2
    assert busca.call_args_list == [call(CNPJ)] * 2
    busca.return_value.append(OUTRA)
    assert executar(busca, leitor, direitos=DIREITOS) == Desconhecido(
        "limite_de_candidatos"
    )
    assert leitor.call_count == 2
    assert executar(lambda _: [], leitor, direitos=DIREITOS) == Desconhecido(
        "sem_candidato"
    )


def test_resposta_interrompida_nao_inicia_leitura():
    def buscar(_):
        yield URL
        raise OSError(MARCA)

    leitor = Mock()
    assert executar(buscar, leitor, direitos=DIREITOS) == Desconhecido(
        "falha_na_verificacao"
    )
    leitor.assert_not_called()


@pytest.mark.parametrize(
    ("caso", "esperado"),
    [
        ("sucesso", Confirmacao("example.com", PAGINA, FONTE_SITES)),
        ("recusa", Desconhecido("sem_evidencia")),
        ("parcial", Desconhecido("identidade_incompleta")),
        ("busca", Desconhecido("falha_na_verificacao")),
        ("leitura", Desconhecido("falha_na_verificacao")),
    ],
)
def test_pista_nao_sai_da_consulta(
    caso, esperado, monkeypatch, caplog, capsys, tmp_path
):
    bruto = {
        "url": URL,
        "nome": "Clínica Teste",
        "posicao": 1,
        "trecho": f"{MARCA} CNPJ {CNPJ}",
    }

    def consultar(_):
        if caso == "busca":
            raise RuntimeError(bruto)
        return [bruto["url"]]

    def ler(dominio):
        if caso == "leitura":
            raise OSError(URL)
        if caso == "parcial":
            return pagina(
                texto=f'CNPJ {CNPJ}<script type="application/ld+json">{{</script>'
            )
        return pagina(texto="Clínica Teste" if caso == "recusa" else None)

    escritas = Mock()
    for destino, metodo in [
        (Roteador, "receber"),
        (Roteador, "iniciar"),
        (GrafoSqlite, "gravar_nos"),
        (GrafoSqlite, "gravar_arestas"),
        (GrafoSqlite, "vincular_acao"),
        (GrafoSqlite, "registrar_descarte"),
        (ExecucaoSqlite, "inserir_work_item"),
        (ExecucaoSqlite, "acrescentar_evento"),
        (arquivos, "gravar_bytes_atomico"),
        (exportar, "gerar_csv"),
    ]:
        monkeypatch.setattr(destino, metodo, escritas)
    monkeypatch.chdir(tmp_path)
    caplog.set_level(logging.DEBUG)
    leitor = Mock(side_effect=ler)
    resultado = executar(consultar, leitor, direitos=DIREITOS)
    assert resultado == esperado
    assert MARCA not in repr(
        (
            asdict(resultado),
            leitor.call_args_list,
            caplog.records,
            caplog.text,
            capsys.readouterr(),
            escritas.mock_calls,
        )
    )
    escritas.assert_not_called()
    assert not list(tmp_path.iterdir())


def bloco(objeto):
    return f'<script type="application/ld+json">{json.dumps(objeto)}</script>'


def organizacao(**campos):
    return {"@type": "Organization", **campos}


def com_identidade(conteudo):
    return extrair(PAGINA, html(f"<p>CNPJ {formatado(CNPJ)}</p>{conteudo}").decode())


def decidir(dados):
    return executar(lambda _: [URL], lambda _: dados, direitos=DIREITOS)


def grafias(cnpj):
    a, b, c, d, e = cnpj[:2], cnpj[2:5], cnpj[5:8], cnpj[8:12], cnpj[12:]
    espacos = f"{a} . {b} . {c} / {d} - {e}"
    canonico = formatado(cnpj)
    return [
        espacos,
        espacos.replace(" ", "\u00a0"),
        canonico.replace("/", " /"),
        canonico.replace("-", "- "),
        f"{a} {b} {c} {d} {e}",
        canonico.replace("/", "\u00a0/"),
        canonico.replace("-", "-\u00a0"),
        canonico.replace(".", ". ", 1),
        canonico.replace(".", " .", 1),
        canonico.replace("/", "/ "),
        canonico.replace("-", " -"),
        canonico,
        cnpj,
    ]


def paragrafo_cnpj(valor):
    return f"<p>CNPJ: {valor}</p>"


@pytest.mark.parametrize("segundo", grafias(CNPJ_OUTRO))
@pytest.mark.parametrize("invertido", [False, True])
def test_issue_230_cnpj_divergente_com_separadores(segundo, invertido):
    assert normalizar_cnpj(segundo) == CNPJ_OUTRO != CNPJ
    alvo, outro = paragrafo_cnpj(formatado(CNPJ)), paragrafo_cnpj(segundo)
    dados = extrair(PAGINA, html(outro + alvo if invertido else alvo + outro).decode())
    assert decidir(dados) == Desconhecido("cnpj_ambiguo")
    assert dados.identidade_completa is True
    assert {campo.valor for campo in dados.cnpjs} == {CNPJ, CNPJ_OUTRO}


@pytest.mark.parametrize("valor", grafias(CNPJ))
def test_mesmo_cnpj_unico_e_repetido_nao_cria_conflito(valor):
    assert normalizar_cnpj(valor) == CNPJ
    for repeticao in ("", paragrafo_cnpj(CNPJ)):
        dados = extrair(PAGINA, html(paragrafo_cnpj(valor) + repeticao).decode())
        assert dados.identidade_completa is True
        assert [c.valor for c in dados.cnpjs] == [CNPJ]
        assert decidir(dados) == Confirmacao("example.com", PAGINA)


@pytest.mark.parametrize(
    "trecho",
    [
        f"{CNPJ[:7]} {CNPJ[7:]}",
        f"{CNPJ[:8]} {CNPJ[8:]}",
        f"{CNPJ[:2]}. {CNPJ[2:]}",
        grafias(CNPJ)[4],
        " ".join(CNPJ),
    ],
)
def test_numeros_independentes_nao_viram_prova(trecho):
    assert normalizar_cnpj(trecho) == CNPJ
    dados = pagina(texto=f"Referências: {trecho}")
    assert not dados.cnpjs
    assert decidir(dados) == Desconhecido("identidade_incompleta")
    parcial = com_identidade(f"<p>Referências: {trecho}</p>")
    assert decidir(parcial) == Desconhecido("identidade_incompleta")


def test_nao_junta_paragrafos_ou_rotulos_nem_aproveita_numero_maior():
    for texto in (
        f"<p>{CNPJ[:7]}</p><p>{CNPJ[7:]}</p>",
        f"<p>Item {CNPJ[:8]} lote {CNPJ[8:]}</p>",
        f"<p>Protocolo 1{CNPJ}</p>",
        f"<p>CNPJ {formatado(CNPJ)}0</p>",
    ):
        dados = extrair(PAGINA, html(texto).decode())
        assert not dados.cnpjs
        assert decidir(dados) == Desconhecido("sem_evidencia")


def test_formato_nao_interpretavel_nao_prova_unicidade():
    segundo = CNPJ_OUTRO[:6] + " " + CNPJ_OUTRO[6:]
    assert normalizar_cnpj(segundo) == CNPJ_OUTRO
    dados = com_identidade(paragrafo_cnpj(segundo))
    assert [c.valor for c in dados.cnpjs] == [CNPJ]
    assert decidir(dados) == Desconhecido("identidade_incompleta")


@pytest.mark.parametrize("total", [20, 21])
@pytest.mark.parametrize("primeiro", [False, True])
def test_issue_230_conflito_no_limite_de_blocos(total, primeiro):
    neutros = bloco(organizacao()) * (total - 1)
    outro = bloco(organizacao(taxID=CNPJ_OUTRO))
    dados = com_identidade(outro + neutros if primeiro else neutros + outro)
    assert (CNPJ_OUTRO in {c.valor for c in dados.cnpjs}) == (primeiro or total == 20)
    assert decidir(dados) == Desconhecido(
        "cnpj_ambiguo" if total == 20 else "identidade_incompleta"
    )
    assert dados.identidade_completa is (total == 20)


def aninhar(niveis, valor):
    for _ in range(niveis):
        valor = {"filho": valor}
    return valor


@pytest.mark.parametrize(
    ("completo", "parcial"),
    [
        (
            bloco(organizacao()) * 20,
            bloco(organizacao()) * 20 + bloco(organizacao(taxID=CNPJ_OUTRO)),
        ),
        (
            bloco(organizacao(taxID=[CNPJ] * 20)),
            bloco(organizacao(taxID=[CNPJ] * 20 + [CNPJ_OUTRO])),
        ),
        (
            bloco({"@graph": [{}] * 499 + [organizacao(taxID=CNPJ)]}),
            bloco({"@graph": [{}] * 500 + [organizacao(taxID=CNPJ_OUTRO)]}),
        ),
        (
            bloco(aninhar(8, organizacao(taxID=CNPJ))),
            bloco(aninhar(9, organizacao(taxID=CNPJ_OUTRO))),
        ),
        (
            bloco([organizacao(name=str(i)) for i in range(59)]),
            bloco(
                [organizacao(name=str(i)) for i in range(59)]
                + [organizacao(taxID=CNPJ_OUTRO)]
            ),
        ),
    ],
    ids=["blocos", "lista", "nos", "profundidade", "campos"],
)
def test_identidade_exatamente_no_limite_e_apos_corte(completo, parcial):
    controle = com_identidade(completo)
    assert controle.identidade_completa is True
    assert decidir(controle) == Confirmacao("example.com", PAGINA)
    dados = com_identidade(parcial)
    assert dados.identidade_completa is False
    assert decidir(dados) == Desconhecido("identidade_incompleta")


@pytest.mark.parametrize("total", [5, 6])
def test_cinco_campos_nao_provam_completude(total):
    dados = pagina(
        texto=" ".join(
            f"CNPJ {formatado(cnpj_sintetico(n))}" for n in range(11, 11 + total)
        )
    )
    assert len(dados.cnpjs) == 5
    assert dados.identidade_completa is (total == 5)
    assert decidir(dados) == Desconhecido(
        "cnpj_ambiguo" if total == 5 else "identidade_incompleta"
    )


@pytest.mark.parametrize(
    "conteudo",
    [
        '<script type="application/ld+json">{"taxID":</script>',
        '<script type="application/ld+json">{"x":NaN}</script>',
        bloco(organizacao(taxID=CNPJ_OUTRO)).replace(
            "application/ld+json", "Application/ld+json; charset=utf-8"
        ),
        bloco(organizacao(taxID="incompleto")),
        '<script type="application/ld+json">{"@type":"Organization","taxID":"'
        + CNPJ_OUTRO
        + '","taxID":"'
        + CNPJ
        + '"}</script>',
        bloco({"taxID": CNPJ_OUTRO}),
        bloco(organizacao(taxID={"@value": CNPJ_OUTRO})),
        bloco(organizacao(taxID="x" * 301 + CNPJ_OUTRO)),
        bloco([organizacao(), None]),
        bloco(42),
        "<div>" * 300 + f"CNPJ {CNPJ_OUTRO}" + "</div>" * 300,
        "CNPJ " + CNPJ_OUTRO[:6] + "\ufffd" + CNPJ_OUTRO[7:],
        "CNPJ " + CNPJ_OUTRO[:-1] + str((int(CNPJ_OUTRO[-1]) + 1) % 10),
    ],
)
def test_identidade_ilegivel_nao_valida_o_resumo(conteudo):
    dados = com_identidade(conteudo)
    assert CNPJ in {c.valor for c in dados.cnpjs}
    assert dados.identidade_completa is False
    assert decidir(dados) == Desconhecido("identidade_incompleta")


def test_leitor_sem_prova_ou_segunda_pagina_parcial_invalida_o_conjunto():
    dados = pagina()
    resumo = DadosDoSite(PAGINA, cnpjs=dados.cnpjs)
    for leitura in [resumo, replace(dados, identidade_completa=1), object()]:
        assert decidir(leitura) == Desconhecido("identidade_incompleta")
    leitor = Mock(side_effect=[dados, DadosDoSite(OUTRA)])
    assert executar(lambda _: [URL, OUTRA], leitor, direitos=DIREITOS) == Desconhecido(
        "identidade_incompleta"
    )
    assert decidir(dados) == Confirmacao("example.com", PAGINA)


def test_taxid_so_no_json_ld_completo_confirma():
    dados = pagina(texto=bloco(organizacao(taxID=CNPJ)))
    assert dados.identidade_completa is True
    assert decidir(dados) == Confirmacao("example.com", PAGINA)
