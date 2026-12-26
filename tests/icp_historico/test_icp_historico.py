"""Histórico comercial sintético. Nenhum dado vem de cadastro ou coleta."""

from dataclasses import asdict
from datetime import date

import pytest
from catalogo_sintetico import cnpj_sintetico

from raio_x.empresas import Alvo
from raio_x.icp_historico import (
    Contagem,
    Descarte,
    ErroHistorico,
    Referencia,
    Resultado,
    avaliar_criterios,
    ler_csv_historico,
    resolver_historico,
)


@pytest.mark.parametrize(
    ("codec", "sep", "cabecalho"),
    [
        ("utf-8-sig", ";", ("Site", "Resultado", "Oferta", "Data")),
        ("latin-1", ",", ("DOMÍNIO", "Situação", "Serviço", "Data de fechamento")),
        ("utf-8", "\t", ("url_bruta", "Status", "Produto", "Data da venda")),
        ("utf-8", "|", ("Website", "Outcome", "Offer", "Close Date")),
    ],
)
def test_planilhas(codec, sep, cabecalho):
    texto = sep.join((*cabecalho, '"Notas, valor; nome"')) + "\r\n"
    texto += (
        sep.join(
            (
                "https://www.example.com/p?x=interno",
                " GANHA ",
                "Ação",
                "29/02/2024",
                "ignorar",
            )
        )
        + "\r\n"
    )
    texto += sep.join(("example.org", "lost", "", "2025-01-01", "ignorar"))
    h = ler_csv_historico("loja", texto.encode(codec))
    a, b = h.registros
    assert h.total == 2 and not h.descartes
    assert a.referencia == Referencia("loja", "dominio", "example.com")
    assert (a.resultado, a.oferta, a.data) == (
        Resultado.GANHO,
        "Ação",
        date(2024, 2, 29),
    )
    assert (b.resultado, b.oferta, b.data) == (
        Resultado.PERDIDO,
        None,
        date(2025, 1, 1),
    )
    for valor in ("Notas", "ignorar", "interno"):
        assert valor not in str(asdict(h))


def _resolver(planilha):
    refs = dict.fromkeys(r.referencia for r in planilha.registros)
    return resolver_historico(
        planilha,
        {ref: (Alvo("company", f"cliente-{i}"),) for i, ref in enumerate(refs)},
    )


def test_cnpj_site_e_ofertas():
    cnpj = cnpj_sintetico(1)
    mascara = f"{cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}"
    texto = (
        "CNPJ completo,Link,Desfecho,oferta_id\n"
        f"{mascara},example.com,ganho,A\n"
        f"{cnpj},,ganho,A\n"
        f"{cnpj},,perdido,B\n"
        f"{cnpj_sintetico(2)},example.com,perdido,A\n"
        ",example.org,ganho,A\n"
    )
    planilha = ler_csv_historico("x", texto.encode())
    h = _resolver(planilha)
    a, b, c, d = h.registros
    assert planilha.registros[0].referencia == Referencia("x", "cnpj", cnpj)
    assert (
        planilha.registros[0].dominio == planilha.registros[3].dominio == "example.com"
    )
    assert planilha.registros[4].referencia.tipo == "dominio"
    assert a.alvo == b.alvo and len({a.alvo, c.alvo, d.alvo}) == 3
    assert h.descartes == (Descarte(3, "repetido"),)
    assert len(h.registros) + len(h.descartes) == h.total == 5
    atributos = {a.alvo: {"sinal": True}}
    for oferta, contagens in [("A", (2, 1)), ("B", (0, 1)), (None, (0, 0))]:
        amostra = avaliar_criterios(
            h,
            atributos,
            ("sinal",),
            workspace_id=h.workspace_id,
            minimo_amostra=2,
            oferta=oferta,
        )
        assert (amostra.ganhos, amostra.perdidos) == contagens
        assert amostra.criterios[0].perdidos.presentes == int(oferta == "B")


@pytest.mark.parametrize(
    "resultados", [("ganho", "ganho", "perdido"), ("perdido", "ganho", "ganho")]
)
def test_conflito_descarta_grupo_inteiro(resultados):
    texto = (
        "Site;Status;Oferta\n"
        f"example.com;{resultados[0]};A\n"
        f"www.example.com;{resultados[1]};A\n"
        "example.com;ganho;B\n"
        f"https://example.com/;{resultados[2]};A\n"
        "example.com;aberto;B\n"
    )
    planilha = ler_csv_historico("x", texto.encode())
    h = _resolver(planilha)
    assert [r.linha for r in h.registros] == [4]
    assert h.descartes == (
        Descarte(2, "conflito"),
        Descarte(3, "conflito"),
        Descarte(5, "conflito"),
        Descarte(6, "resultado_invalido"),
    )
    assert len(h.registros) + len(h.descartes) == h.total == 5
    assert (
        avaliar_criterios(
            h, {}, ("sinal",), workspace_id=h.workspace_id, minimo_amostra=1, oferta="A"
        ).ganhos
        == 0
    )


def test_descartes_sem_eco(caplog):
    cnpj = cnpj_sintetico(3)
    invalido = cnpj[:-1] + str((int(cnpj[-1]) + 1) % 10)
    texto = (
        "CNPJ;Site;Resultado;Oferta;Data;Nome\n"
        f'{cnpj};example.com;ganho;Privada;;"Nome\nSigiloso"\n'
        ";;ganho;;;Sigiloso\n"
        f"{invalido};;ganho;;;Sigiloso\n"
        ";example.org;;Privada;;Sigiloso\n"
        ";example.org;perdido;;2025-02-29;Sigiloso\n"
        ";example.org;ganho\n"
        "\n"
    )
    h = ler_csv_historico("loja", texto.encode())
    assert h.total == 7 and len(h.registros) == 1
    assert h.descartes == tuple(
        Descarte(i, codigo)
        for i, codigo in enumerate(
            (
                "sem_identidade",
                "identidade_invalida",
                "resultado_invalido",
                "data_invalida",
                "largura_invalida",
                "largura_invalida",
            ),
            4,
        )
    )
    assert "Sigiloso" not in str(asdict(h))
    bruto = h
    h = _resolver(bruto)
    a = avaliar_criterios(
        h,
        {h.registros[0].alvo: {"Sigiloso": True}},
        ("Sigiloso",),
        workspace_id=h.workspace_id,
        minimo_amostra=1,
        oferta="Privada",
    )
    with pytest.raises(ErroHistorico) as erro:
        ler_csv_historico("x", (texto + f'"Sigiloso;{cnpj};example.org').encode())
    assert (erro.value.codigo, erro.value.linha) == ("csv_invalido", 10)
    for dado in (cnpj, invalido, "example.com", "example.org", "Sigiloso", "Privada"):
        assert dado not in repr(
            (bruto, h, a, erro.value, vars(erro.value), caplog.text)
        )
        assert dado not in str(asdict(h.descartes[0]))


@pytest.mark.parametrize(
    "site",
    [
        "example.com:abc",
        "https://example.org:65536",
        "//example.com:0",
        "example.com:",
        "nome@example.com",
        "ftp://example.net",
        "sem dominio",
        "https://[",
    ],
)
def test_site_invalido(site):
    h = ler_csv_historico("x", f"Site,Status\n{site},ganho".encode())
    assert not h.registros and h.descartes == (Descarte(2, "identidade_invalida"),)


@pytest.mark.parametrize(
    ("dados", "codigo"),
    [
        (b"", "csv_vazio"),
        (None, "csv_vazio"),
        (b"\x00", "csv_invalido"),
        (b"a" * (5 * 1024 * 1024 + 1), "csv_grande"),
        (b"CNPJ,Site", "cabecalho_invalido"),
        (b"Nome,Resultado", "cabecalho_invalido"),
        (b"Site,Status,Resultado", "coluna_duplicada"),
        (b"Site,Status", "sem_registros"),
        (b'"Site,Resultado', "cabecalho_invalido"),
    ],
    ids=[
        "vazio",
        "ausente",
        "nul",
        "grande",
        "sem-resultado",
        "sem-identidade",
        "ambiguo",
        "so-cabecalho",
        "aspas",
    ],
)
def test_arquivo_invalido(dados, codigo):
    with pytest.raises(ErroHistorico) as erro:
        ler_csv_historico("x", dados)
    assert str(erro.value) == codigo


def _historico(ganhos=2, perdas=2):
    linhas = ["CNPJ,Resultado"]
    for i in range(ganhos + perdas):
        resultado = "ganho" if i < ganhos else "perdido"
        linhas.append(f"{cnpj_sintetico(i)},{resultado}")
    return _resolver(ler_csv_historico("loja", "\n".join(linhas).encode()))


def test_separacao_e_apoiadores():
    h = _historico()
    a, b, c, d = (r.alvo for r in h.registros)
    atributos = {
        e: {"porte": e in (a, b, c), "regiao": e in (c, d)} for e in (a, b, c, d)
    }
    amostra = avaliar_criterios(
        h, atributos, ("porte", "regiao"), workspace_id=h.workspace_id, minimo_amostra=4
    )
    porte, regiao = amostra.criterios
    assert (amostra.ganhos, amostra.perdidos) == (2, 2)
    assert porte.ganhos == Contagem((a, b), 0, 0)
    assert porte.perdidos == Contagem((c,), 1, 0)
    assert (porte.ganhos.presentes, porte.perdidos.presentes) == (2, 1)
    assert porte.pode_ser_obrigatorio and not porte.pode_ser_impeditivo
    assert regiao.ganhos == Contagem((), 2, 0)
    assert regiao.perdidos == Contagem((c, d), 0, 0)
    assert regiao.pode_ser_impeditivo and not regiao.pode_ser_obrigatorio
    assert (
        avaliar_criterios(
            h,
            atributos,
            ("porte", "regiao"),
            workspace_id=h.workspace_id,
            minimo_amostra=4,
        )
        == amostra
    )


@pytest.mark.parametrize(
    "valores", [(True, False, True, False, True, False), (True,) * 6, (False,) * 6]
)
def test_mesma_proporcao(valores):
    h = _historico(2, 4)
    atributos = {r.alvo: {"x": v} for r, v in zip(h.registros, valores, strict=True)}
    (x,) = avaliar_criterios(
        h, atributos, ("x",), workspace_id=h.workspace_id, minimo_amostra=6
    ).criterios
    assert x.aviso is None and not x.pode_ser_obrigatorio and not x.pode_ser_impeditivo


def test_desconhecido():
    h = _historico(3, 3)
    a, b, c, d, e, _ = (r.alvo for r in h.registros)
    atributos = {a: {"x": True}, b: {"x": False}, c: {"x": None}, d: {"x": True}, e: {}}
    (x, y) = avaliar_criterios(
        h, atributos, ("x", "y"), workspace_id=h.workspace_id, minimo_amostra=3
    ).criterios
    assert x.ganhos == Contagem((a,), 1, 1)
    assert x.perdidos == Contagem((d,), 0, 2)
    assert x.pode_ser_impeditivo
    assert y.ganhos == y.perdidos == Contagem((), 0, 3)
    assert y.aviso == "insuficiente"
    (x,) = avaliar_criterios(
        h, atributos, ("x",), workspace_id=h.workspace_id, minimo_amostra=4
    ).criterios
    assert x.aviso == "insuficiente" and not x.pode_ser_impeditivo


@pytest.mark.parametrize(("minimo", "aviso"), [(4, None), (5, "insuficiente")])
def test_minimo_configuravel(minimo, aviso):
    h = _historico()
    atributos = {r.alvo: {"x": r.resultado == Resultado.GANHO} for r in h.registros}
    amostra = avaliar_criterios(
        h, atributos, ("x",), workspace_id=h.workspace_id, minimo_amostra=minimo
    )
    (x,) = amostra.criterios
    assert amostra.aviso == x.aviso == aviso
    assert x.pode_ser_obrigatorio == (aviso is None)


@pytest.mark.parametrize(
    ("minimo", "criterios", "valor", "codigo"),
    [
        (True, ("x",), True, "minimo_invalido"),
        (0, ("x",), True, "minimo_invalido"),
        (1, ("x", "x"), True, "criterios_invalidos"),
        (1, (" ",), True, "criterios_invalidos"),
        (1, ("x",), 1, "atributo_invalido"),
    ],
)
def test_avaliacao_invalida(minimo, criterios, valor, codigo):
    h = _historico()
    with pytest.raises(ErroHistorico, match=f"^{codigo}$"):
        avaliar_criterios(
            h,
            {h.registros[0].alvo: {"x": valor}},
            criterios,
            workspace_id=h.workspace_id,
            minimo_amostra=minimo,
        )


def test_workspace():
    with pytest.raises(ErroHistorico, match="^workspace_invalido$"):
        ler_csv_historico("inválido", b"")
    alvo = Alvo("company", "cliente-0")
    outro = Referencia("outro", "cnpj", cnpj_sintetico(0))
    planilha = ler_csv_historico("loja", f"CNPJ,Status\n{outro.valor},ganho".encode())
    with pytest.raises(ErroHistorico, match="^workspace_divergente$"):
        resolver_historico(planilha, {outro: (alvo,)})
    with pytest.raises(ErroHistorico, match="^workspace_divergente$"):
        avaliar_criterios(
            _historico(),
            {alvo: {"x": True}},
            ("x",),
            workspace_id="outro",
            minimo_amostra=1,
        )
    with pytest.raises(ErroHistorico, match="^historico_nao_resolvido$"):
        avaliar_criterios(planilha, {}, ("x",), workspace_id="loja", minimo_amostra=1)


def test_data_sem_formato_e_atributos_invalidos():
    h = ler_csv_historico(
        "loja",
        b"""site,status,data
example.com,ganho,ontem""",
    )
    assert h.descartes == (Descarte(2, "data_invalida"),)
    with pytest.raises(ErroHistorico, match="^atributos_invalidos$"):
        avaliar_criterios(
            _resolver(h), None, ("x",), workspace_id=h.workspace_id, minimo_amostra=1
        )


def test_repeticao_nao_infla_minimo():
    dados = b"""Site,Resultado
example.org,ganho
example.org,ganho
example.com,perdido"""
    h = ler_csv_historico("loja", dados)
    assert ler_csv_historico("loja", dados) == h
    h = _resolver(h)
    assert h.descartes == (Descarte(3, "repetido"),)
    assert (
        avaliar_criterios(
            h, {}, ("x",), workspace_id=h.workspace_id, minimo_amostra=3
        ).aviso
        == "insuficiente"
    )


@pytest.mark.parametrize(
    "titulo", ["Cliente", "Cliente,Site,Status", "Cliente,Site,Status,Site"]
)
@pytest.mark.parametrize("tamanho", [1, 150_000])
def test_issue_318_coluna_ignorada(titulo, tamanho):
    base = ler_csv_historico(
        "x",
        b"""Site;Resultado
example.org;ganho
example.com;aberto""",
    )
    dados = f"""Site;Resultado;{titulo}
example.org;ganho;{"z" * tamanho}
example.com;aberto;nao-guardar"""
    assert ler_csv_historico("x", dados.encode()) == base
    assert base.total == 2 and len(base.registros) == 1
    assert base.descartes == (Descarte(3, "resultado_invalido"),)


def test_issue_318_limite_do_arquivo():
    prefixo = b"""site;resultado;observacoes
example.org;ganho;"""
    dados = prefixo.ljust(5 * 1024 * 1024, b"z")
    assert ler_csv_historico("x", dados) == ler_csv_historico("x", prefixo)
    with pytest.raises(ErroHistorico, match="^csv_grande$"):
        ler_csv_historico("x", dados + b"z")


def test_issue_318_separador_ambiguo():
    dados = b"""Site;Resultado;Cliente,Site,Status
example.org;ganho;dado,example.com,perdido"""
    with pytest.raises(ErroHistorico, match="^separador_ambiguo$"):
        ler_csv_historico("x", dados)


def test_issue_318_aspas_quebras_e_campo_final():
    dados = b'''Site;Resultado;Oferta;Notas\r
example.org;ganho;"A;""B""";"um\rdois\r\ntres"
example.com;perdido;;'''
    planilha = ler_csv_historico("x", dados)
    a, b = planilha.registros
    assert (a.linha, a.oferta, b.linha, b.oferta) == (2, 'A;"B"', 5, None)
    with pytest.raises(ErroHistorico, match="^csv_invalido$"):
        ler_csv_historico("x", dados + b'"truncado"x')


@pytest.mark.parametrize("inverter", [False, True])
@pytest.mark.parametrize("segundo", ["ganho", "perdido"])
def test_issue_318_identidade_mista(inverter, segundo):
    linhas = [
        f"{cnpj_sintetico(5)},example.com,ganho,A",
        f",www.example.com,{segundo},A",
    ]
    if inverter:
        linhas.reverse()
    linhas.append(",example.com,perdido,B")
    dados = "CNPJ,Site,Resultado,Oferta\n" + "\n".join(linhas)
    planilha = ler_csv_historico("x", dados.encode())
    alvo = Alvo("establishment", "unidade-sigilosa")
    vinculos = {r.referencia: (alvo,) for r in planilha.registros}
    h = resolver_historico(planilha, vinculos)
    assert h.total == len(h.registros) + len(h.descartes) == 3
    a = avaliar_criterios(
        h, {alvo: {"x": True}}, ("x",), workspace_id="x", minimo_amostra=2, oferta="A"
    )
    assert a.aviso == "insuficiente"
    assert h.registros[-1].oferta == "B" and h.registros[-1].alvo == alvo
    assert "unidade-sigilosa" not in repr((h, a))
    if segundo == "ganho":
        assert (a.ganhos, a.perdidos) == (1, 0)
        assert a.criterios[0].ganhos.apoiadores == (alvo,)
        assert h.descartes == (Descarte(3, "repetido"),)
    else:
        assert (a.ganhos, a.perdidos) == (0, 0)
        assert h.descartes == (Descarte(2, "conflito"), Descarte(3, "conflito"))


def test_issue_318_dominio_compartilhado():
    dados = f"""CNPJ;Site;Resultado
{cnpj_sintetico(1)};example.org;ganho
;example.org;perdido
{cnpj_sintetico(2)};example.org;perdido
;example.com;ganho"""
    p = ler_csv_historico("loja", dados.encode())
    r1, site, r2, _ = p.registros
    a, b = Alvo("establishment", "a"), Alvo("establishment", "b")
    h = resolver_historico(
        p, {r1.referencia: (a,), r2.referencia: (b,), site.referencia: (a, b)}
    )
    assert [r.alvo for r in h.registros] == [a, b]
    assert h.descartes == (
        Descarte(3, "alvo_ambiguo"),
        Descarte(5, "alvo_nao_resolvido"),
    )
    assert h.total == len(h.registros) + len(h.descartes) == 4
    amostra = avaliar_criterios(
        h,
        {a: {"x": True}, b: {"x": False}},
        ("x",),
        workspace_id="loja",
        minimo_amostra=2,
    )
    assert (amostra.ganhos, amostra.perdidos, amostra.aviso) == (1, 1, None)
    assert amostra.criterios[0].ganhos.apoiadores == (a,)


def test_issue_318_sem_inferencia_por_site():
    dados = f"""cnpj,site,status
{cnpj_sintetico(9)},example.org,ganho
,example.org,perdido"""
    p = ler_csv_historico("loja", dados.encode())
    alvo = Alvo("company", "id-local")
    h = resolver_historico(p, {p.registros[0].referencia: (alvo,)})
    assert h.descartes == (Descarte(3, "alvo_nao_resolvido"),)
    assert h.registros[0].alvo == alvo
    assert not resolver_historico(p, {}).registros
    with pytest.raises(ErroHistorico, match="^atributos_invalidos$"):
        avaliar_criterios(
            h,
            {p.registros[0].referencia: {}},
            ("x",),
            workspace_id="loja",
            minimo_amostra=2,
        )


@pytest.mark.parametrize(
    ("alvos", "codigo"),
    [
        (None, "vinculos_invalidos"),
        (("invalido",), "alvo_invalido"),
        ((Alvo("company", ""),), "alvo_invalido"),
    ],
)
def test_issue_318_vinculo_invalido(alvos, codigo):
    p = ler_csv_historico("loja", f"CNPJ,Status\n{cnpj_sintetico(2)},ganho".encode())
    with pytest.raises(ErroHistorico, match=f"^{codigo}$"):
        resolver_historico(p, {p.registros[0].referencia: alvos})


def _exigir_duplicada(dados, caplog):
    with pytest.raises(ErroHistorico, match="^coluna_duplicada$") as erro:
        ler_csv_historico("x", dados.encode())
    assert vars(erro.value) == {"linha": 1, "codigo": "coluna_duplicada"}
    assert "example" not in repr((erro.value, caplog.text))
    assert "sigiloso" not in caplog.text and cnpj_sintetico(8) not in caplog.text


@pytest.mark.parametrize(
    "sep,extra", [(";", ","), (",", ";"), ("|", "\t"), ("\t", "|")]
)
@pytest.mark.parametrize(
    "cabecalho,campos",
    [
        (("Site", "Status", "Resultado"), ("example.org", "ganho", "ganho")),
        (
            ("Site", "Site da empresa", "Desfecho"),
            ("example.org", "example.org", "ganho"),
        ),
        (
            ("CNPJ", "CNPJ Empresa", "Resultado"),
            (cnpj_sintetico(8), cnpj_sintetico(8), "ganho"),
        ),
    ],
)
@pytest.mark.parametrize("inverter", [False, True])
def test_issue_318_duplicada_com_perda_ficticia(
    sep, extra, cabecalho, campos, inverter, caplog
):
    titulo = extra.join(("Cliente", "Site", "Status"))
    prefixo = sep.join((*cabecalho, ""))
    linha = sep.join((*campos, "texto"))
    _exigir_duplicada(f"{prefixo}Cliente\n{linha}", caplog)
    _exigir_duplicada(f"{prefixo}{titulo}\n{linha}", caplog)
    falsa = extra.join((linha, "example.net", "perdido"))
    outra = linha.replace("example.org", "example.com")
    linhas = [outra, falsa] if inverter else [falsa, outra]
    _exigir_duplicada("\n".join([prefixo + titulo, *linhas]), caplog)


@pytest.mark.parametrize("inverter", [False, True])
@pytest.mark.parametrize("sep,extra", [(";", ","), (",", ";")])
def test_issue_318_duplicada_basta_um_registro_logico(sep, extra, inverter, caplog):
    cabecalho = sep.join(
        ("Site", "Status", "Resultado", extra.join(("Nota", "Site", "Status")))
    )
    # Só a linha com a quebra entre aspas tem os quatro campos. Nenhuma
    # das suas linhas físicas tem a largura completa nem resultado válido.
    apoio = sep.join(("example.org", '"sigiloso\ncontinua"', "aberto", "texto"))
    falsa = sep.join(
        ("example.com", "ganho", extra.join(("texto", "example.net", "perdido")))
    )
    linhas = [falsa, apoio] if inverter else [apoio, falsa]
    _exigir_duplicada("\n".join([cabecalho, *linhas]), caplog)


@pytest.mark.parametrize("sep,extra", [(";", ","), (",", ";")])
@pytest.mark.parametrize("alias", ["Site", "Resultado"])
def test_issue_318_separador_com_aspas_e_alias_duplicado(sep, extra, alias, caplog):
    titulo = extra.join(("Cliente", "Site", "Status", alias))
    observacao = extra.join("abcd")
    cabecalho = sep.join(("Site", "Resultado", titulo))
    linha = sep.join(("example.org", "ganho", observacao))
    _exigir_duplicada(f"{cabecalho}\n{linha}", caplog)
    # Uma observação protegida na primeira linha não oculta o suporte na próxima.
    protegida = sep.join(("example.com", "ganho", f'"{observacao}"'))
    _exigir_duplicada(f"{cabecalho}\n{protegida}\n{linha}", caplog)
    curta = sep.join(("example.com", "ganho", f'a{extra}"b'))
    _exigir_duplicada(f"{cabecalho}\n{curta}\n{linha}", caplog)


def test_issue_318_todos_cabecalhos_duplicados(caplog):
    _exigir_duplicada("Site;Status;Resultado;Cliente,Site,Status,Site\ntexto", caplog)


@pytest.mark.parametrize("sep,extra", [(";", ","), (",", ";")])
@pytest.mark.parametrize("alias", ["Site", "Resultado"])
@pytest.mark.parametrize(
    "aspas,nota",
    [
        (False, "texto"),
        (False, 'a,"b'),
        (True, "texto"),
        (True, "a,b,c,d"),
        (True, 'sigiloso\r\na,b,c,d\r\n""fim""'),
    ],
)
def test_issue_318_duplicada_so_no_titulo(sep, extra, alias, aspas, nota):
    titulo = extra.join(("Cliente", "Site", "Status", alias))
    nota = nota.replace(",", extra)
    if aspas:
        titulo, nota = f'"{titulo}"', f'"{nota}"'
    cabecalho = sep.join(("Site", "Resultado", titulo))
    linha = sep.join(("example.org", "ganho", nota))
    p = ler_csv_historico("x", f"{cabecalho}\n{linha}".encode())
    assert p.total == len(p.registros) == 1 and not p.descartes
    ref = Referencia("x", "dominio", "example.org")
    assert p.registros[0].referencia == ref and "sigiloso" not in str(asdict(p))
    h = resolver_historico(p, {ref: (Alvo("company", "cliente"),)})
    a = avaliar_criterios(h, {}, ("x",), workspace_id="x", minimo_amostra=1)
    assert (a.ganhos, a.perdidos, a.aviso) == (1, 0, None)


def test_issue_318_mesmo_id_em_workspaces_distintos():
    dados = b"""Site,Status
example.org,ganho"""
    alvo = Alvo("company", "id-local")
    for workspace, valor in (("a", True), ("b", False)):
        p = ler_csv_historico(workspace, dados)
        h = resolver_historico(p, {p.registros[0].referencia: (alvo, alvo)})
        a = avaliar_criterios(
            h, {alvo: {"x": valor}}, ("x",), workspace_id=workspace, minimo_amostra=1
        )
        assert a.workspace_id == workspace
        assert a.criterios[0].ganhos.presentes == int(valor)
    with pytest.raises(ErroHistorico, match="^vinculos_invalidos$"):
        resolver_historico(p, None)


@pytest.mark.parametrize("titulo", ["Cliente,Site,Status", '"Cliente,Site,Status"'])
@pytest.mark.parametrize("sep,extra", [(";", ","), (",", ";"), ("|", "\t")])
@pytest.mark.parametrize("outro", ["perdido", "ganho"])
def test_issue_318_largura_majoritaria_nao_decide(titulo, sep, extra, outro, caplog):
    titulo = titulo.replace(",", extra)
    dados = (
        f"Site{sep}Resultado{sep}{titulo}\n"
        f"example.org{sep}ganho{sep}texto{extra}example.net{extra}{outro}\n"
        f"example.com{sep}ganho{sep}campo{sep}extra{extra}example.net{extra}{outro}"
    )
    with pytest.raises(ErroHistorico, match="^separador_ambiguo$") as erro:
        ler_csv_historico("x", dados.encode())
    assert vars(erro.value) == {"linha": 1, "codigo": "separador_ambiguo"}
    assert "example" not in repr((erro.value, caplog.text))


@pytest.mark.parametrize(
    "titulo,observacao,extra",
    [
        ("Cliente", "texto,example.net,perdido", "extra,example.net,perdido"),
        (
            '"Cliente,Site,Status"',
            '"texto,example.net,perdido"',
            '"extra,example.net,perdido"',
        ),
        (
            '"Cliente,Site,Status,Fim"',
            '"texto,example.net,perdido,x"',
            '"extra,example.net,perdido,x"',
        ),
        ("Cliente,Site,Status", "texto,example.net,aberto", "extra,example.net,aberto"),
        (
            "Cliente,Site,Status",
            "texto,sem dominio,perdido",
            "extra,sem dominio,perdido",
        ),
    ],
)
def test_issue_318_leitura_inequivoca(titulo, observacao, extra):
    dados = f"""Site;Resultado;{titulo}
example.org;ganho;{observacao}
example.com;ganho;campo;{extra}"""
    p = ler_csv_historico("x", dados.encode())
    ref = Referencia("x", "dominio", "example.org")
    assert [(r.referencia, r.resultado) for r in p.registros] == [
        (ref, Resultado.GANHO)
    ]
    assert p.descartes == (Descarte(3, "largura_invalida"),)
    alvo = Alvo("company", "correto")
    h = resolver_historico(p, {ref: (alvo,)})
    assert h.total == p.total == 2 and h.descartes == p.descartes
    assert [(r.alvo, r.resultado) for r in h.registros] == [(alvo, Resultado.GANHO)]


@pytest.mark.parametrize(
    "titulo,padrao,valor",
    [
        ("CNPJ da empresa", "CNPJ", cnpj_sintetico(11)),
        ("CNPJ Empresa", "CNPJ", cnpj_sintetico(11)),
        ("Site da empresa", "Site", "example.org"),
    ],
)
def test_issue_318_cabecalhos_de_empresa(titulo, padrao, valor):
    def ler(cabecalho):
        return ler_csv_historico("x", f"{cabecalho},Resultado\n{valor},ganho".encode())

    p = ler(titulo)
    assert p == ler(padrao)
    assert len(_resolver(p).registros) == 1
    with pytest.raises(ErroHistorico, match="^coluna_duplicada$"):
        ler(f"{titulo},{padrao}")


@pytest.mark.parametrize("cnpj", ["CNPJ", "CNPJ da empresa", "CNPJ Empresa"])
@pytest.mark.parametrize("site", ["Site", "Site da empresa"])
@pytest.mark.parametrize("inverter", [False, True])
def test_issue_318_prioridade_do_cnpj(cnpj, site, inverter):
    numero = cnpj_sintetico(12)
    colunas = [(cnpj, numero), (site, "example.org")]
    if inverter:
        colunas.reverse()
    nomes, valores = zip(*colunas, strict=True)
    dados = f"{','.join(nomes)},Status\n{','.join(valores)},ganho"
    p = ler_csv_historico("x", dados.encode())
    ref = Referencia("x", "cnpj", numero)
    (linha,) = p.registros
    assert (linha.referencia, linha.dominio) == (ref, "example.org")
    alvo = Alvo("establishment", "unidade")
    h = resolver_historico(p, {ref: (alvo,)})
    assert [r.alvo for r in h.registros] == [alvo] and not h.descartes


def test_issue_318_aspas_internas_nao_justificam_perda():
    dados = b"""Site;Resultado;Cliente,Site,Status
example.org;ganho;texto,"example.net",perdido"""
    with pytest.raises(ErroHistorico, match="^separador_ambiguo$"):
        ler_csv_historico("x", dados)


def test_issue_318_mesmos_registros_e_descartes():
    dados = b"""Site;Resultado;Cliente,Site,Status
example.org;ganho;texto,example.org,ganho"""
    p = ler_csv_historico("x", dados)
    assert p == ler_csv_historico(
        "x",
        b"""Site;Resultado
example.org;ganho""",
    )


def test_issue_318_sem_registro_valido_preserva_motivo():
    dados = b"""Site;Resultado;Cliente,Site,Status
example.org;aberto;texto"""
    p = ler_csv_historico("x", dados)
    assert p.descartes == (Descarte(2, "resultado_invalido"),)
    assert not p.registros and p.total == 1
