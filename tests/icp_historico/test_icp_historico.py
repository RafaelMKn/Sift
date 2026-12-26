"""Histórico comercial sintético. Nenhum dado vem de cadastro ou coleta."""

from dataclasses import asdict
from datetime import date

import pytest
from catalogo_sintetico import cnpj_sintetico

from raio_x.icp_historico import (
    Contagem,
    Descarte,
    Empresa,
    ErroHistorico,
    Resultado,
    avaliar_criterios,
    ler_csv_historico,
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
    assert a.empresa == Empresa("loja", "dominio", "example.com")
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
    h = ler_csv_historico("x", texto.encode())
    a, b, c, d = h.registros
    assert a.empresa == b.empresa == Empresa("x", "cnpj", cnpj)
    assert a.empresa != c.empresa and a.dominio == c.dominio == "example.com"
    assert d.empresa.tipo == "dominio"
    assert h.descartes == (Descarte(3, "repetido"),)
    assert len(h.registros) + len(h.descartes) == h.total == 5
    atributos = {a.empresa: {"sinal": True}}
    for oferta, contagens in [("A", (2, 1)), ("B", (0, 1)), (None, (0, 0))]:
        amostra = avaliar_criterios(
            h, atributos, ("sinal",), minimo_amostra=2, oferta=oferta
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
    h = ler_csv_historico("x", texto.encode())
    assert [r.linha for r in h.registros] == [4]
    assert h.descartes == (
        Descarte(2, "conflito"),
        Descarte(3, "conflito"),
        Descarte(5, "conflito"),
        Descarte(6, "resultado_invalido"),
    )
    assert len(h.registros) + len(h.descartes) == h.total == 5
    assert (
        avaliar_criterios(h, {}, ("sinal",), minimo_amostra=1, oferta="A").ganhos == 0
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
    a = avaliar_criterios(
        h,
        {h.registros[0].empresa: {"Sigiloso": True}},
        ("Sigiloso",),
        minimo_amostra=1,
        oferta="Privada",
    )
    with pytest.raises(ErroHistorico) as erro:
        ler_csv_historico("x", (texto + f'"Sigiloso;{cnpj};example.org').encode())
    assert (erro.value.codigo, erro.value.linha) == ("csv_invalido", 10)
    for dado in (cnpj, invalido, "example.com", "example.org", "Sigiloso", "Privada"):
        assert dado not in repr((h, a, erro.value, vars(erro.value), caplog.text))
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
    return ler_csv_historico("loja", "\n".join(linhas).encode())


def test_separacao_e_apoiadores():
    h = _historico()
    a, b, c, d = (r.empresa for r in h.registros)
    atributos = {
        e: {"porte": e in (a, b, c), "regiao": e in (c, d)} for e in (a, b, c, d)
    }
    amostra = avaliar_criterios(h, atributos, ("porte", "regiao"), minimo_amostra=4)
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
        avaliar_criterios(h, atributos, ("porte", "regiao"), minimo_amostra=4)
        == amostra
    )


@pytest.mark.parametrize(
    "valores", [(True, False, True, False, True, False), (True,) * 6, (False,) * 6]
)
def test_mesma_proporcao(valores):
    h = _historico(2, 4)
    atributos = {r.empresa: {"x": v} for r, v in zip(h.registros, valores, strict=True)}
    (x,) = avaliar_criterios(h, atributos, ("x",), minimo_amostra=6).criterios
    assert x.aviso is None and not x.pode_ser_obrigatorio and not x.pode_ser_impeditivo


def test_desconhecido():
    h = _historico(3, 3)
    a, b, c, d, e, _ = (r.empresa for r in h.registros)
    atributos = {a: {"x": True}, b: {"x": False}, c: {"x": None}, d: {"x": True}, e: {}}
    (x, y) = avaliar_criterios(h, atributos, ("x", "y"), minimo_amostra=3).criterios
    assert x.ganhos == Contagem((a,), 1, 1)
    assert x.perdidos == Contagem((d,), 0, 2)
    assert x.pode_ser_impeditivo
    assert y.ganhos == y.perdidos == Contagem((), 0, 3)
    assert y.aviso == "insuficiente"
    (x,) = avaliar_criterios(h, atributos, ("x",), minimo_amostra=4).criterios
    assert x.aviso == "insuficiente" and not x.pode_ser_impeditivo


@pytest.mark.parametrize(("minimo", "aviso"), [(4, None), (5, "insuficiente")])
def test_minimo_configuravel(minimo, aviso):
    h = _historico()
    atributos = {r.empresa: {"x": r.resultado == Resultado.GANHO} for r in h.registros}
    amostra = avaliar_criterios(h, atributos, ("x",), minimo_amostra=minimo)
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
            h, {h.registros[0].empresa: {"x": valor}}, criterios, minimo_amostra=minimo
        )


def test_workspace():
    with pytest.raises(ErroHistorico, match="^workspace_invalido$"):
        ler_csv_historico("inválido", b"")
    outro = Empresa("outro", "cnpj", cnpj_sintetico(0))
    with pytest.raises(ErroHistorico, match="^workspace_divergente$"):
        avaliar_criterios(_historico(), {outro: {"x": True}}, ("x",), minimo_amostra=1)


def test_data_sem_formato_e_atributos_invalidos():
    h = ler_csv_historico(
        "loja",
        b"""site,status,data
example.com,ganho,ontem""",
    )
    assert h.descartes == (Descarte(2, "data_invalida"),)
    with pytest.raises(ErroHistorico, match="^atributos_invalidos$"):
        avaliar_criterios(h, None, ("x",), minimo_amostra=1)


def test_repeticao_nao_infla_minimo():
    dados = b"""Site,Resultado
example.org,ganho
example.org,ganho
example.com,perdido"""
    h = ler_csv_historico("loja", dados)
    assert ler_csv_historico("loja", dados) == h
    assert h.descartes == (Descarte(3, "repetido"),)
    assert avaliar_criterios(h, {}, ("x",), minimo_amostra=3).aviso == "insuficiente"
