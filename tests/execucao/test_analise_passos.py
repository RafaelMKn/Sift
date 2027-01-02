"""Provas da parte B da #326 com as portas em memória e provedores simulados."""

import json
from dataclasses import replace
from datetime import timedelta

import pytest
from analise_sintetica import (
    AGORA,
    CIDADE,
    CNPJ,
    CPF,
    EMAIL,
    FILIAL,
    MARCA,
    NOME,
    OFERTA,
    resposta_da_oferta,
    OUTRO,
    PERFIL,
    TEL,
    TRECHO,
    WS,
    criar,
    pagina,
)
from raio_x import proposicao_ia
from raio_x.evidencias import SituacaoDoSite
from raio_x.execucao import analise_passos
from raio_x.execucao.analise_modelo import Passo
from raio_x.oportunidades import EstadoDaOportunidade, MotivoDoEstado, Proposicao
from raio_x.portfolio import Portfolio
from raio_x.rubricas import TipoDeNegocio
from raio_x.site.extracao import extrair

pytestmark = pytest.mark.contrato


def acoes(p):
    return (
        p.preparar_analise,
        p.registrar_cadastro,
        *(lambda sid=sid: p.registrar_claims(sid) for sid in p.arm.dados.snapshot_ids),
        p.avaliar_cobertura,
        p.avaliar_fit,
        lambda: p.montar_oportunidade("oferta"),
    )


def rodar(p):
    itens = [f() for f in acoes(p)]
    assert [i.resultado.passo for i in itens if i.resultado.estado != "concluido"] == []
    return [i.conteudo for i in itens]


def campos(p):
    return [o["campo"] for o in p.arm.observacoes.values() if o["alvo_tipo"] is None]


@pytest.mark.parametrize(
    ("tipo", "schema"),
    [
        ("clinica", "MedicalClinic"),
        ("ecommerce", "OnlineStore"),
        ("saas", "Organization"),
        ("b2b_servicos", "ProfessionalService"),
    ],
)
def test_quatro_segmentos(tipo, schema):
    p = criar(pagina(tipo=schema), tipo=TipoDeNegocio(tipo))
    plano, _, site, cobertura, (fit,), montagem = rodar(p)
    assert site.registro.registradas and cobertura.tipo_negocio == tipo
    assert fit.fit.nota == 10 and montagem.entrada.alvo == plano.alvo
    assert montagem.leitura.estado == EstadoDaOportunidade.FUNDAMENTADA
    assert montagem.briefing.fatos and montagem.leitura.codigo_da_ia == "proposta"


@pytest.mark.parametrize("corte", range(1, 6))
def test_retomada_e_repeticao(corte):
    p = criar(pagina(), com_cadastro=True)
    antes = [f() for f in acoes(p)[:corte]]
    assert len(p.arm.itens) == corte
    p.arm.dados = replace(p.arm.dados, ofertas=())
    nova = replace(p)
    itens = [f() for f in acoes(nova)]
    assert itens[:corte] == antes
    assert itens[-1].conteudo.leitura.estado == "fundamentada"
    obs = p.arm.observacoes.copy()
    assert [f() for f in acoes(nova)] == itens
    assert p.arm.observacoes == obs and len(p.arm.itens) == 6
    assert [nome for nome, _ in p.tokens.pedidos] == ["fit", "proposta"]


@pytest.mark.parametrize(
    ("cnpj", "codigo", "texto"),
    [
        (CNPJ, "outro_cnpj", "O site mostra outro CNPJ."),
        (
            None,
            "cnpj_sem_vinculo",
            "O site mostra um CNPJ que não foi possível ligar a esta empresa.",
        ),
    ],
)
def test_divergente_sem_claim(cnpj, codigo, texto):
    p = criar(pagina(f"CNPJ {OUTRO} Telefone {TEL}"), cnpj=cnpj)
    site = rodar(p)[2]
    assert site.situacao_do_site == SituacaoDoSite.DIVERGENTE
    assert site.codigo == codigo and site.codigo.texto == texto
    assert not campos(p) and not site.registro.registradas


def test_sem_cnpj_desconhecido():
    p = criar(pagina(f"Telefone {TEL}"), cnpj=None, tipo=None)
    plano, _, site, cobertura, _, _ = rodar(p)
    assert plano.resolucao.identidade == "desconhecida"
    assert site.situacao_do_site == "sem_cnpj" and "telefone" in campos(p)
    assert cobertura is None and '"tipo_negocio": null' in p.tokens.pedidos[0][1]


@pytest.mark.parametrize("inverter", [False, True])
@pytest.mark.parametrize("citado", [CNPJ, FILIAL, "Rua Sintética 10"])
def test_filiais_nas_duas_ordens(inverter, citado):
    paginas = [
        pagina(f"CNPJ {CNPJ}"),
        pagina(f"CNPJ {FILIAL}</p><p>{citado} Telefone: {TEL}"),
    ]
    p = criar(*(paginas[::-1] if inverter else paginas))
    sites = rodar(p)[2:4]
    assert all(s.situacao_do_site == "varias_unidades" for s in sites)
    assert ("telefone" in campos(p)) == (citado == CNPJ)
    valores = [o["valor"] for o in p.arm.observacoes.values()]
    assert CNPJ in valores and FILIAL not in valores


@pytest.mark.parametrize("tamanho", [159, 160, 161])
def test_contexto_bruto_com_espacos(tamanho, monkeypatch):
    html = pagina(f"CNPJ {CNPJ} Telefone: {TEL}")
    p = criar(html, pagina(f"CNPJ {FILIAL}"))

    def ler(url, conteudo):
        dados = extrair(url, conteudo)
        if conteudo != html:
            return dados
        (t,) = dados.telefones
        origem = replace(t.origem, trecho=t.origem.trecho.ljust(tamanho))
        return replace(dados, telefones=(replace(t, origem=origem),))

    # A #297 confere o mesmo contexto na releitura. Simulamos a saída bruta nas duas fronteiras.
    monkeypatch.setattr(analise_passos, "extrair", ler)
    monkeypatch.setattr("raio_x.evidencias.servico.extrair", ler)
    site = rodar(p)[2]
    assert ("telefone" in campos(p)) == (tamanho == 159)
    for r in site.registro.registradas:
        if r.campo == "telefone":
            assert p.evidencias.obter_evidencia(WS, r.evidence_id).trecho == TEL


def test_segundo_cnpj_depois_do_corte():
    html = pagina(f"CNPJ {CNPJ} Telefone {TEL} " + "x" * 170 + f" CNPJ {FILIAL}")
    p = criar(html)
    bruto = extrair("https://empresa.example/", html).telefones[0].origem.trecho
    assert CNPJ in bruto and FILIAL not in bruto and len(bruto) == 160
    assert rodar(p)[2].situacao_do_site == "varias_unidades"
    assert "telefone" not in campos(p)


@pytest.mark.parametrize("completa", [True, False])
def test_identidade_da_outra_pagina(completa):
    p = criar(
        pagina(f"CNPJ {CNPJ} Telefone {TEL}"),
        pagina(TRECHO if completa else "CNPJ 00.000.000/0000-00"),
    )
    site = rodar(p)[2]
    assert (
        site.identidade_completa is completa and site.situacao_do_site == "confirmada"
    )
    assert ("telefone" in campos(p)) == completa and "razao_social" in campos(p)


@pytest.mark.parametrize("colecao", [True, False])
def test_item_invalido_sem_lote(monkeypatch, caplog, colecao):
    p = criar(
        pagina(f"CNPJ {CNPJ} Telefone {TEL}"),
        pagina(f"CNPJ {FILIAL}"),
        com_cadastro=True,
    )
    p.preparar_analise()
    p.registrar_cadastro()
    antes = p.arm.observacoes.copy()

    def ler(url, html):
        dados = extrair(url, html)
        c = dados.cnpjs[0]
        return replace(
            dados, cnpjs=(c, replace(c, valor=MARCA), c) if colecao else MARCA
        )

    monkeypatch.setattr(analise_passos, "extrair", ler)
    item = p.registrar_claims(p.arm.dados.snapshot_ids[0])
    assert item.resultado.codigo == "registrar_claims_falhou" and item.conteudo is None
    assert antes and antes == p.arm.observacoes and len(p.arm.itens) == 2
    assert not campos(p)
    sem_eco(repr(item.resultado) + caplog.text)


def sem_eco(texto):
    for marca in (CNPJ, TEL, EMAIL, NOME, TRECHO, CPF, PERFIL):
        assert marca not in texto


def test_minimizacao_nos_dois_pedidos(caplog):
    texto = (
        f"{TRECHO}</p><p>{CNPJ} {CPF} {TEL} {EMAIL} @{PERFIL} "
        f'<a href="https://social.example/{PERFIL}">{PERFIL}</a>'
    )
    p = criar(pagina(texto, nome=NOME + " " + CPF), com_cadastro=True)
    itens = rodar(p)
    fit, proposta = p.tokens.pedidos
    assert fit[0] == "fit" and proposta[0] == "proposta"
    for _, pedido in (fit, proposta):
        for marca in (CNPJ, CPF, TEL, "5555-0101", EMAIL, PERFIL):
            assert marca not in pedido
    assert "6201501" in proposta[1] and CIDADE in proposta[1] and NOME in proposta[1]
    assert TRECHO in fit[1] and "***.***.***-**" in fit[1]
    sem_eco(repr(itens) + repr(p) + repr(p.arm.itens) + caplog.text)


@pytest.mark.parametrize("nota", [0, "nenhum", None, 5, 10])
def test_corte_de_fit_sem_reserva(nota):
    p = criar(pagina())
    p.tokens.nota = nota
    *_, (fit,), montagem = rodar(p)
    assert fit.fit.nota == (0 if nota == "nenhum" else nota)
    if nota == 0:
        assert (
            fit.fit.estado == "proibido" and montagem.leitura.estado == "contraindicada"
        )
    chama = nota in (5, 10)
    assert [a for a, _ in p.tokens.eventos] == ["reservar", "confirmar"] * (
        2 if chama else 1
    )
    assert [a for a, _ in p.tokens.pedidos] == (
        ["fit", "proposta"] if chama else ["fit"]
    )
    assert montagem.leitura.codigo_da_ia == (
        "proposta" if chama else "fit_abaixo_do_minimo"
    )


@pytest.mark.parametrize(
    "codigo", ["ia_nao_configurada", "provedor_sem_teto", "sem_orcamento_de_tokens"]
)
def test_bloqueio_antes_do_fit(codigo):
    p = criar(pagina())
    if codigo == "ia_nao_configurada":
        p = replace(p, ia=None)
    elif codigo == "provedor_sem_teto":
        p = replace(p, ia=replace(p.ia, provedor="sem-teto"))
    else:
        p.tokens.saldo = 0
    *_, (fit,), montagem = rodar(p)
    assert fit.fit.nota is None and not fit.registro_do_fit.evidence_ids
    assert fit.registro_do_fit.codigo == montagem.leitura.codigo_da_ia == codigo
    assert not p.tokens.pedidos and not p.tokens.em_voo
    assert len(p.tokens.eventos) == int(codigo == "sem_orcamento_de_tokens")


@pytest.mark.parametrize("codigo", ["provedor_sem_teto", "sem_orcamento_de_tokens"])
def test_bloqueio_antes_da_proposta(codigo):
    p = criar(pagina())
    for f in acoes(p)[:-1]:
        f()
    if codigo == "provedor_sem_teto":
        p = replace(p, ia=replace(p.ia, provedor="sem-teto"))
    else:
        p.tokens.saldo = 0
    montagem = p.montar_oportunidade("oferta").conteudo
    assert montagem.entrada.fit.nota == 10 and montagem.leitura.codigo_da_ia == codigo
    assert len(p.tokens.pedidos) == 1 and not p.tokens.em_voo


@pytest.mark.parametrize("valido", [True, False])
def test_referencia_do_fit(valido):
    p = criar(pagina())
    if not valido:
        p.tokens.trecho = "Essa frase não existe na página"
    *_, (fit,), montagem = rodar(p)
    assert montagem.registro_do_fit == fit.registro_do_fit
    if valido:
        (eid,) = fit.registro_do_fit.evidence_ids
        ev = p.evidencias.obter_evidencia(WS, eid)
        assert ev.snapshot_id == p.arm.dados.snapshot_ids[0] and ev.trecho == TRECHO
        assert fit.fit.nota == 10
    else:
        assert fit.fit.nota is None and fit.registro_do_fit.evidence_ids == ()


def test_so_telefone():
    p = criar(f"<p>{TRECHO}</p><p>Telefone {TEL}</p>")
    montagem = rodar(p)[-1]
    assert campos(p) == ["telefone"] and montagem.entrada.fit.nota == 10
    # O contato entra na oportunidade como fato observado, mas não vai à IA.
    assert [f.campo for f in montagem.briefing.fatos] == ["telefone"]
    assert MotivoDoEstado.SEM_HIPOTESE in montagem.leitura.motivos
    assert montagem.leitura.estado == "pendente" and len(p.tokens.pedidos) == 1


@pytest.mark.parametrize("indice", range(6))
def test_falha_por_passo(indice, caplog):
    p = criar(pagina(), com_cadastro=True)
    passo = list(Passo)[indice]
    p.arm.falhar = passo
    for f in acoes(p)[:indice]:
        assert f().resultado.estado == "concluido"
    antes = (
        p.arm.itens.copy(),
        p.arm.observacoes.copy(),
        p.arm.ev._claims.copy(),
        p.arm.ev._evidencias.copy(),
    )
    falha = acoes(p)[indice]()
    assert antes == (
        p.arm.itens,
        p.arm.observacoes,
        p.arm.ev._claims,
        p.arm.ev._evidencias,
    )
    assert falha.resultado.codigo == f"{passo}_falhou"
    assert falha.resultado.encerra == (indice in (0, 5))
    sem_eco(repr(falha) + repr(falha.resultado) + repr(p.arm.itens) + caplog.text)
    if not falha.resultado.encerra:
        for f in acoes(p)[indice + 1 :]:
            final = f()
            assert final.resultado.estado == "concluido"
        if passo == Passo.FIT:
            assert final.conteudo.entrada.fit.nota is None


def test_texto_recusado_sem_proposta(caplog):
    p = criar(pagina())
    p.tokens.frase = f"<b>{MARCA}</b>"
    montagem = rodar(p)[-1]
    assert montagem.leitura.codigo_da_ia == "texto_recusado"
    assert (
        montagem.proposta.proposicao == Proposicao() and not montagem.proposta.claim_ids
    )
    assert (
        montagem.oportunidade.hipotese is None and montagem.leitura.estado == "pendente"
    )
    assert p.tokens.eventos[-1][1] == p.tokens.eventos[-2][1]
    sem_eco(repr(montagem) + repr(montagem.leitura) + caplog.text)


def test_libera_sem_tentativa(monkeypatch):
    p = criar(pagina())

    def esgotar(*args, **kwargs):
        instantes = iter([0, 121])
        return propor(*args, **kwargs, relogio=lambda: next(instantes))

    propor = proposicao_ia.propor
    monkeypatch.setattr(proposicao_ia, "propor", esgotar)
    montagem = rodar(p)[-1]
    assert montagem.leitura.codigo_da_ia == "prazo_esgotado"
    assert p.tokens.eventos[-1] == ("liberar", 0) and len(p.tokens.pedidos) == 1


def test_so_avalia_as_ofertas_que_faltam():
    p = criar(pagina())
    *_, (fit,), montagem = rodar(p)
    p.arm.cache[WS, fit.registro_do_fit.chave_do_fit] = fit
    outra = replace(OFERTA, oferta_id="outra", nome="Planejamento")
    p.arm.dados = replace(p.arm.dados, ofertas=(OFERTA, outra, outra))
    # Uma nova execução de teste sobre os mesmos Snapshots e Claims.
    p.arm.itens = {}
    p.tokens.pedidos.clear()
    *_, (mesmo, faltava), nova = rodar(p)
    assert mesmo == fit and montagem.registro_do_fit == nova.registro_do_fit
    assert faltava.fit.nota is None and len(p.tokens.pedidos) == 2
    assert (
        outra.nome in p.tokens.pedidos[0][1]
        and OFERTA.nome not in p.tokens.pedidos[0][1]
    )
    p.arm.itens = {}
    p.arm.dados = replace(p.arm.dados, ofertas=(OFERTA,))
    p.tokens.pedidos.clear()
    assert rodar(p)[-2] == (fit,)
    assert [nome for nome, _ in p.tokens.pedidos] == ["proposta"]


def test_proveniencia_e_versao_do_fit():
    p = criar(pagina(TRECHO + " e outras equipes de atendimento"))
    *_, (antigo,), primeira = rodar(p)
    p.arm.cache[WS, antigo.registro_do_fit.chave_do_fit] = antigo
    p.arm.itens = {}
    p = replace(p, ia=replace(p.ia, modelo="outra-versao"))
    p.tokens.trecho = "outras equipes de atendimento"
    *_, (novo,), segunda = rodar(p)
    assert (antigo.fit.nota, antigo.fit.estado) == (novo.fit.nota, novo.fit.estado)
    assert primeira.registro_do_fit.chave_do_fit != segunda.registro_do_fit.chave_do_fit
    assert antigo.registro_do_fit.evidence_ids != novo.registro_do_fit.evidence_ids
    for registro in (primeira.registro_do_fit, segunda.registro_do_fit):
        assert p.evidencias.obter_evidencia(WS, registro.evidence_ids[0])
    assert rodar(p)[-1] == segunda


@pytest.mark.parametrize("referencias", [(), ("desconhecida",)])
def test_fit_salvo_sem_evidencia_nao_pontua(referencias):
    p = criar(pagina())
    *_, (fit,), _ = rodar(p)
    registro = replace(fit.registro_do_fit, evidence_ids=referencias)
    p.arm.cache[WS, registro.chave_do_fit] = replace(fit, registro_do_fit=registro)
    p.arm.itens = {}
    p.tokens.pedidos.clear()
    itens = [f() for f in acoes(p)]
    assert itens[-2].resultado.codigo == "avaliar_fit_falhou"
    assert itens[-1].conteudo.entrada.fit.nota is None and not p.tokens.pedidos


@pytest.mark.parametrize(
    "paginas,codigo", [((), "sem_pagina"), ((pagina("Erro 404"),), "pagina_de_erro")]
)
def test_sem_pagina_util(paginas, codigo):
    p = criar(*paginas)
    montagem = rodar(p)[-1]
    assert montagem.leitura.codigo_da_ia == codigo
    assert not p.tokens.pedidos and not p.tokens.eventos


def test_falha_do_provedor_sem_eco(caplog):
    def falhar(*args):
        raise RuntimeError(MARCA)

    p = criar(pagina())
    p = replace(p, ia=replace(p.ia, cliente_fit=falhar))
    montagem = rodar(p)[-1]
    assert montagem.leitura.codigo_da_ia == "falha_do_provedor"
    assert montagem.entrada.fit.nota is None and p.tokens.eventos[-1][0] == "confirmar"
    sem_eco(repr(montagem) + repr(montagem.leitura) + caplog.text)


def test_evidencia_da_mascara_sozinha_nao_vale():
    p = criar(pagina(f"{TRECHO} CPF {CPF}"))
    p.tokens.trecho = "CPF ***.***.***-**"
    *_, (fit,), montagem = rodar(p)
    assert not fit.registro_do_fit.evidence_ids and montagem.entrada.fit.nota is None


def test_recusa_de_origem():
    p = criar(pagina())
    for invalido in (
        replace(p, workspace_id="outro"),
        replace(p, investigacao="outra"),
    ):
        assert invalido.preparar_analise().resultado.codigo == "preparar_analise_falhou"
    assert p.registrar_cadastro().resultado.codigo == "registrar_cadastro_falhou"
    assert p.avaliar_fit().resultado.codigo == "avaliar_fit_falhou"
    assert not p.arm.itens and not p.arm.observacoes
    fonte = next(iter(p.arm.fontes.values()))
    fonte["execucao"] = "outra"
    assert p.preparar_analise().resultado.codigo == "preparar_analise_falhou"
    assert not p.arm.empresas


def test_fontes_independentes_e_restricao():
    p = criar(pagina(f"CNPJ {CNPJ} Telefone {TEL}"), pagina(f"CNPJ {FILIAL}"))
    a, b = p.arm.fontes.values()
    b["recurso_valor"] = "filial.example"
    b["politica_fonte"] = "restrita"
    sites = rodar(p)[2:4]
    assert sites[0].situacao_do_site == "confirmada" and "telefone" in campos(p)
    assert not sites[1].registro.registradas
    assert a["recurso_valor"] != b["recurso_valor"]


@pytest.mark.parametrize("porta", ["443", "invalida", "65536"])
def test_porta_na_origem_institucional(porta):
    no = {
        "@type": "Organization",
        "legalName": NOME,
        "url": f"https://empresa.example:{porta}/",
    }
    html = f'<html><script type="application/ld+json">{json.dumps(no)}</script><p>{TRECHO}</p></html>'
    p = criar(html)
    rodar(p)
    assert ("razao_social" in campos(p)) == (porta == "443")


@pytest.mark.parametrize("propria", [True, False])
def test_motivo_de_descarte_sem_valor(propria):
    nos = [
        {"@type": "Event", "organizer": {"@id": "#citada"}},
        {"@type": "Organization", "@id": "#citada", "legalName": NOME},
    ]
    if propria:
        nos.append(
            {
                "@type": "Organization",
                "url": "https://empresa.example/",
                "legalName": "Exemplo Próprio",
            }
        )
    html = "".join(
        f'<script type="application/ld+json">{json.dumps(n)}</script>' for n in nos
    )
    p = criar(f"<html><head>{html}</head><body>{TRECHO}</body></html>")
    site = rodar(p)[2]
    assert [(d.campo, d.motivo) for d in site.registro.descartadas] == [
        ("razao_social", "organizacao_citada")
    ]
    assert NOME not in repr(site.registro)
    assert all(o["valor"] != NOME for o in p.arm.observacoes.values())


@pytest.mark.parametrize("tipo", ["oferta", "pagina", "conteudo"])
def test_preparacao_recusa_sem_efeito(tipo):
    p = criar(pagina())
    if tipo == "oferta":
        p.arm.dados = replace(
            p.arm.dados, ofertas=(replace(OFERTA, workspace_id="outro"),)
        )
    elif tipo == "pagina":
        p.arm.dados = replace(p.arm.dados, snapshot_ids=("inexistente",))
    else:
        p.arm.bytes.clear()
    assert p.preparar_analise().resultado.encerra
    assert not p.arm.empresas and not p.arm.itens


def test_sem_pagina_de_outro_workspace():
    p = criar(pagina())
    p.preparar_analise()
    assert (
        p.registrar_claims("inexistente").resultado.codigo == "registrar_claims_falhou"
    )
    assert not campos(p)


def test_perda_de_extracao_retem_contato():
    p = criar(pagina(f"CNPJ {CNPJ} Telefone {TEL}"), " " * 15)
    p.preparar_analise()
    a, b = p.arm.dados.snapshot_ids
    site = p.registrar_claims(a).conteudo
    assert not site.identidade_completa
    assert p.registrar_claims(b).resultado.codigo == "registrar_claims_falhou"
    assert "telefone" not in campos(p) and "razao_social" in campos(p)


def test_com_conclusao_entre_leituras(monkeypatch):
    p = criar(pagina())
    esperado = p.preparar_analise()
    respostas = iter([None, esperado])
    monkeypatch.setattr(p.arm, "obter", lambda chave: next(respostas))
    assert p.preparar_analise() is esperado and len(p.arm.itens) == 1


def test_fonte_restrita_na_inicial():
    p = criar(pagina())
    next(iter(p.arm.fontes.values()))["politica_fonte"] = "restrita"
    montagem = rodar(p)[-1]
    assert montagem.leitura.codigo_da_ia == "sem_pagina"
    assert not campos(p) and not p.tokens.pedidos and not p.tokens.eventos


def test_alvo_ambiguo_sem_oportunidade():
    p = criar(pagina())
    for i in range(2):
        p.empresas.registrar_company(WS, f"Sintética {i}", cnpj_raiz=CNPJ[:8])
    plano = p.preparar_analise().conteudo
    assert plano.resolucao.situacao == "ambiguo" and plano.resolucao.alvo is None
    assert p.montar_oportunidade("oferta").resultado.encerra
    assert len(p.arm.itens) == 1 and not p.tokens.pedidos


def test_citacao_excede_o_maximo():
    p = criar(pagina("a" * 4001))
    p.tokens.trecho = "a" * 4001
    montagem = rodar(p)[-1]
    assert (
        montagem.entrada.fit.nota is None and not montagem.registro_do_fit.evidence_ids
    )


@pytest.mark.parametrize("zero", [0x0660, 0x06F0, 0xFF10])
def test_documentos_e_contato_com_digitos_unicode(zero):
    def converter(texto):
        return "".join(chr(zero + int(c)) if c.isdecimal() else c for c in texto)

    marcas = (CNPJ, CPF, TEL)
    texto = " | ".join(map(converter, marcas))
    p = criar(
        pagina(f"{TRECHO}</p><p>{texto}", nome=NOME + " " + converter(CPF)),
        com_cadastro=True,
    )
    montagem = rodar(p)[-1]
    assert montagem.leitura.codigo_da_ia == "proposta" and len(p.tokens.pedidos) == 2
    for _, pedido in p.tokens.pedidos:
        for marca in marcas:
            assert marca not in pedido and converter(marca) not in pedido


@pytest.mark.parametrize(
    "nomes",
    [
        ("Plano 12345678", "Plano 87654321"),
        ("Plano básico", "Plano avançado"),
    ],
)
@pytest.mark.parametrize("inverter", [False, True])
@pytest.mark.parametrize("inverter_resposta", [False, True])
def test_issue_374_notas_por_oferta(tmp_path, nomes, inverter, inverter_resposta):
    portfolio = Portfolio(tmp_path)
    ofertas = []
    for nome in nomes:
        o = portfolio.criar(nome, OFERTA.descricao, *OFERTA.criterios)
        ofertas.append(replace(OFERTA, nome=o["nome"], oferta_id=o["id"]))

    p = criar(pagina())
    lote = ofertas[::-1] if inverter else ofertas
    notas = {ofertas[0].oferta_id: "nenhum", ofertas[1].oferta_id: 10}
    p.arm.dados = replace(p.arm.dados, ofertas=tuple(lote))

    def avaliar(sistema, usuario):
        resposta = json.loads(p.tokens.fit(sistema, usuario))
        produtos = json.JSONDecoder().raw_decode(usuario[usuario.index("{") :])[0][
            "produtos"
        ]
        resposta["fit"] = [
            resposta_da_oferta(produto["nome"], notas[oferta.oferta_id])
            for produto, oferta in zip(produtos, lote, strict=True)
        ]
        if inverter_resposta:
            resposta["fit"].reverse()
        return json.dumps(resposta)

    p = replace(p, ia=replace(p.ia, cliente_fit=avaliar))
    for acao in acoes(p)[:-1]:
        item = acao()
        assert item.resultado.estado == "concluido"
    assert len(item.conteudo) == 2
    notas = dict(zip(notas, (0, 10), strict=True))
    assert {c.fit.oferta_id: c.fit.nota for c in item.conteudo} == notas
    resultados = [p.montar_oportunidade(o.oferta_id).conteudo for o in ofertas]
    assert [m.leitura.codigo_da_ia for m in resultados] == [
        "fit_abaixo_do_minimo",
        "proposta",
    ]
    assert [a for a, _ in p.tokens.pedidos] == ["fit", "proposta"]
    for _, pedido in p.tokens.pedidos:
        assert "12345678" not in pedido and "87654321" not in pedido


@pytest.mark.parametrize("caminho", ["novo", "salvo", "retomada"])
@pytest.mark.parametrize(
    "atraso", [timedelta(0), timedelta(microseconds=1), timedelta(days=1)]
)
@pytest.mark.parametrize("dias", [14, 30])
def test_issue_374_prazo_do_fit(caminho, atraso, dias):
    p = criar(pagina(), pagina("Outra página com informação institucional"))
    sid = p.arm.dados.snapshot_ids[0]
    if dias == 30:  # Reproduz o prazo injetado na primeira revisão.
        campos = dict(p.politica.campos, evidencia_de_fit=30)
        p = replace(p, politica=replace(p.politica, versao="sintetica", campos=campos))
    assert p.politica.prazo("evidencia_de_fit", "site").dias == dias
    p.arm.snapshots[WS, sid]["capturado_em"] = (
        AGORA - timedelta(days=dias)
    ).isoformat()
    if caminho != "novo":
        for acao in acoes(p)[:-1]:
            item = acao()
        (fit,) = item.conteudo
        assert fit.fit.nota == 10
        if caminho == "salvo":
            p.arm.cache[WS, fit.registro_do_fit.chave_do_fit] = fit
            p.arm.itens.clear()
        p.tokens.pedidos.clear()
        p.tokens.eventos.clear()
    p = replace(p, agora=lambda: AGORA + atraso)
    *_, (atual,), montagem = rodar(p)
    nota = None if atraso else 10
    assert atual.fit.nota == montagem.entrada.fit.nota == nota
    assert bool(atual.registro_do_fit.evidence_ids) == (nota == 10)
    assert montagem.registro_do_fit == atual.registro_do_fit
    if atraso:
        assert montagem.leitura.estado != "fundamentada"
        assert not p.tokens.pedidos and not p.tokens.eventos
    else:
        assert montagem.leitura.estado == "fundamentada"
        assert [a for a, _ in p.tokens.pedidos] == (
            ["fit", "proposta"] if caminho == "novo" else ["proposta"]
        )


def test_issue_374_vencimento_durante_consulta():
    p = criar(pagina(), pagina("Sinal recente"))
    sid = p.arm.dados.snapshot_ids[0]
    p.arm.snapshots[WS, sid]["capturado_em"] = (AGORA - timedelta(days=14)).isoformat()
    instante = AGORA

    def avaliar(sistema, usuario):
        nonlocal instante
        instante += timedelta(microseconds=1)
        return p.tokens.fit(sistema, usuario)

    p = replace(p, agora=lambda: instante, ia=replace(p.ia, cliente_fit=avaliar))
    *_, (atual,), montagem = rodar(p)
    assert atual.fit.nota is None and not atual.registro_do_fit.evidence_ids
    assert montagem.leitura.estado != "fundamentada"
    assert [a for a, _ in p.tokens.pedidos] == ["fit"]
    assert [e for e, _ in p.tokens.eventos] == ["reservar", "confirmar"]


def test_issue_374_politica_nova_na_releitura():
    p = criar(pagina(), pagina("Sinal recente"))
    sid = p.arm.dados.snapshot_ids[0]
    p.arm.snapshots[WS, sid]["capturado_em"] = (AGORA - timedelta(days=8)).isoformat()
    for acao in acoes(p)[:-1]:
        item = acao()
    (fit,) = item.conteudo
    assert fit.fit.nota == 10
    p.tokens.pedidos.clear()
    p.tokens.eventos.clear()
    politica = replace(p.politica, versao="sintetica", fontes={"site": 7})
    p = replace(p, politica=politica)
    montagem = p.montar_oportunidade(OFERTA.oferta_id).conteudo
    assert (
        montagem.entrada.fit.nota is None and not montagem.registro_do_fit.evidence_ids
    )
    assert not p.tokens.pedidos and not p.tokens.eventos
    assert fit.fit.nota == 10 and fit.registro_do_fit.evidence_ids
