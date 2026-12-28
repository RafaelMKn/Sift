"""#354: do extrato sintético à sugestão do OpenStreetMap, sem rede."""

import json
import socket
from pathlib import Path
from typing import Any

import duckdb
import osmium
import pytest
from catalogo_cli_sintetico import argumentos_importar, entradas
from catalogo_sintetico import (
    FONTE_OSM,
    FONTE_RFB,
    MUNICIPIOS,
    arvore,
    cnpj_sintetico,
    estabelecimento,
    ponto_osm,
)
from test_catalogo_osm import _anel, _fronteira, extrato_xml

from raio_x.catalogo import LoteRecusado, abrir, publicar, publicacao
from raio_x.catalogo import comandos, modelo, osm
from raio_x.discovery.catalogo import AdaptadorCatalogo
from raio_x.discovery.plano import QueryPlan
from raio_x.guardrails_url import DOMINIOS_SOCIAIS

CIDADE = "MUNICIPIO SINTETICO ALFA"
SITE = "https://loja.Example.com:443/caminho-sintetico?origem=teste#parte"
TELEFONE = "0000-1234"
EMAIL = "contato@example.invalid"
AVISO = "catalogo:osm_nao_consultado_sem_municipio"


def _extrato(
    pasta: Path, tags: dict[str, str], *cidades: str, tipo: str = "node"
) -> Path:
    nos, vias, uf = _fronteira()
    relacoes = [uf]
    ponto = {
        "shop": "books",
        "name": "Ponto sintético",
        "phone": TELEFONE,
        "contact:email": EMAIL,
        **tags,
    }
    if tipo == "node":
        nos.append((1, -43.8, -22.5, ponto))
    else:
        vertices, via = _anel(50, (-43.82, -22.52, -43.78, -22.48))
        nos.extend(vertices)
        vias.append((via[0], via[1], ponto if tipo == "way" else {"phone": TELEFONE}))
        if tipo == "relation":
            relacoes.append(
                (70, [("way", via[0], "outer")], {"type": "multipolygon", **ponto})
            )
    for i, nome in enumerate(cidades):
        vertices, via = _anel(100 + i * 50, (-43.95, -22.8, -43.55, -22.2))
        nos.extend(vertices)
        vias.append(via)
        relacoes.append(
            (
                via[0] + 1,
                [("way", via[0], "outer")],
                {
                    "type": "boundary",
                    "boundary": "administrative",
                    "admin_level": "8",
                    "name": nome,
                },
            )
        )
    arquivo = pasta / "sintetico.osm"
    arquivo.write_text(extrato_xml(nos, vias, relacoes), encoding="utf-8")
    return arquivo


@pytest.mark.parametrize(
    ("tags", "dominio", "descartes", "conflitos"),
    [
        ({"website": SITE}, "example.com", 0, 0),
        ({"contact:website": "www.example.org"}, "example.org", 0, 0),
        (
            {"website": SITE, "contact:website": "http://example.com"},
            "example.com",
            0,
            0,
        ),
        ({"website": SITE, "contact:website": "example.net"}, None, 0, 1),
        ({"website": SITE, "contact:website": "texto solto"}, "example.com", 1, 0),
        ({"website": "", "contact:website": " "}, None, 2, 0),
        ({"url": SITE, "contact:url": SITE, "sift:dominio": "example.org"}, None, 0, 0),
        ({}, None, 0, 0),
    ],
)
def test_issue_354_sugestao_e_origem(
    tmp_path: Path,
    tags: dict[str, str],
    dominio: str | None,
    descartes: int,
    conflitos: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def sem_consulta(*args: Any, **kwargs: Any) -> None:
        pytest.fail("sugestão sem confirmação tentou consultar a rede")

    monkeypatch.setattr(socket, "getaddrinfo", sem_consulta)
    monkeypatch.setattr(socket, "create_connection", sem_consulta)
    arquivo = _extrato(tmp_path, tags)
    antes = arvore(tmp_path)
    leitura = osm.ler_extrato(arquivo)
    assert arvore(tmp_path) == antes
    assert leitura.relatorio.pontos_com_site == int(dominio is not None)
    assert leitura.relatorio.sites_descartados == descartes
    assert leitura.relatorio.pontos_com_sites_divergentes == conflitos
    raiz = tmp_path / "catalogo"
    publicar(raiz, pontos_osm=leitura.pontos, fonte_pontos_osm=FONTE_OSM)
    with abrir(raiz) as versao:
        (ponto,) = versao.pontos_osm().itens
        candidato = AdaptadorCatalogo(versao).normalize(ponto)
        assert candidato.dominio == ponto.dominio == dominio
        assert [(o.fonte, o.chave) for o in candidato.origens] == [("osm", "node:1")]
        assert candidato.cnpj is None
        assert (
            versao.manifesto["tabelas"]["ponto_osm"]["atribuicao"]
            == FONTE_OSM.atribuicao
        )


def _credencial() -> str:
    usuario, valor = "rotulo", "sintetico"
    return f"https://{usuario}:{valor}@example.org/"


@pytest.mark.parametrize(
    "valor",
    [
        "http://192.168.0.1",
        "http://[::1]",
        "texto solto",
        _credencial(),
        "https://@example.org",
        "https://example.org:invalida",
        "https://example.org:65536",
        "//example.org:invalida",
        "example.org:abc",
        "https://example.org:80",
        "https://example.org/um;https://example.com/dois",
        "example.org:65536",
        "example.org:0",
        "https://example.org:",
        "https://[",
        "http://intranet.internal",
        "example.org;example.net",
        "ftp://example.net",
        "https://example.net/a b",
        "https://" + sorted(DOMINIOS_SOCIAIS)[0] + "/perfil",
    ],
    ids=lambda s: "recusado" if "@" in s else None,
)
def test_issue_354_descarte_sem_eco(
    tmp_path: Path, valor: str, capsys: pytest.CaptureFixture[str]
) -> None:
    leitura = osm.ler_extrato(_extrato(tmp_path, {"website": valor}))
    assert leitura.pontos[0]["dominio"] is None
    assert leitura.relatorio.sites_descartados == 1
    assert leitura.relatorio.pontos_com_site == 0
    assert valor not in repr(leitura)
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("tipo", ["node", "way", "relation"])
def test_issue_354_minimizacao_e_repeticao(
    tmp_path: Path, tipo: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    arquivo = _extrato(
        tmp_path,
        {"website": SITE, "contact:phone": TELEFONE, "email": EMAIL},
        tipo=tipo,
    )
    original = osm.reduzir_para_o_recorte
    proibidos = (TELEFONE, EMAIL, "caminho-sintetico", "https://")

    def conferir(*args: Any, **kwargs: Any) -> int:
        resultado = original(*args, **kwargs)
        for pbf in args[3].glob("*.osm.pbf"):
            for item in osmium.FileProcessor(str(pbf)):
                assert not any(v in str(dict(item.tags)) for v in proibidos)
        return resultado

    monkeypatch.setattr(osm, "reduzir_para_o_recorte", conferir)
    raiz = tmp_path / "catalogo"

    def carregar() -> publicacao.ResultadoPublicacao:
        return osm.importar_pontos_osm(raiz, arquivo, versao_fonte="v1")

    inicial = carregar()
    antes = arvore(raiz)
    de_novo = carregar()
    assert inicial.gravou and not de_novo.gravou
    assert (
        inicial.versao == de_novo.versao
        and inicial.entrada_sha256 == de_novo.entrada_sha256
    )
    assert arvore(raiz) == antes
    with abrir(raiz) as versao:
        (ponto,) = versao.pontos_osm().itens
        assert ponto.dominio == "example.com" and ponto.tipo_objeto == tipo
        assert ponto.etiquetas == {"name": "Ponto sintético", "shop": "books"}
    for arquivo_saida in raiz.rglob("*"):
        if arquivo_saida.is_file():
            dados = arquivo_saida.read_bytes()
            if arquivo_saida.suffix == ".parquet":
                dados = repr(
                    duckdb.read_parquet(str(arquivo_saida)).fetchall()
                ).encode()
            # O endereço da licença é texto fixo do crédito (#531), não dado da entrada.
            dados = dados.replace(
                b"https://opendatacommons.org/licenses/odbl/1-0/", b""
            )
            assert all(v.encode() not in dados for v in proibidos)


@pytest.mark.parametrize("valor", [SITE, "loja.example.org", "127.0.0.1", "", 31])
def test_issue_354_publicacao_recusa_dominio_bruto(
    tmp_path: Path, valor: object
) -> None:
    publicar(tmp_path, pontos_osm=[ponto_osm(1)], fonte_pontos_osm=FONTE_OSM)
    antes = arvore(tmp_path)
    with pytest.raises(LoteRecusado) as erro:
        publicar(
            tmp_path,
            pontos_osm=[ponto_osm(2, dominio=valor)],
            fonte_pontos_osm=FONTE_OSM,
        )
    assert erro.value.problemas[0].campo == "dominio"
    assert arvore(tmp_path) == antes


@pytest.mark.parametrize("codigo", ["9001", "9002"])
def test_issue_354_municipio_e_busca(tmp_path: Path, codigo: str) -> None:
    arquivo = _extrato(tmp_path, {"website": SITE}, CIDADE)
    recorte = [estabelecimento(2), estabelecimento(4), estabelecimento(1)]
    leitura = osm.ler_extrato(arquivo, estabelecimentos=iter(recorte))
    assert leitura.relatorio.pontos_sem_municipio == 0
    publicar(
        tmp_path,
        pontos_osm=leitura.pontos,
        fonte_pontos_osm=FONTE_OSM,
        estabelecimentos=recorte,
        fonte_estabelecimentos=FONTE_RFB,
    )
    with abrir(tmp_path) as versao:
        (ponto,) = versao.pontos_osm().itens
        assert (ponto.municipio_codigo, ponto.municipio_nome) == MUNICIPIOS[0]
        adaptador = AdaptadorCatalogo(versao)
        plano = QueryPlan(meta=1, orcamento=10, municipios=(codigo,))
        pagina = adaptador.discover(plano, limite=10, apos=None)
        assert not pagina.avisos
        assert bool(pagina.proximo) == (codigo == "9001")
        if pagina.proximo:
            segunda = adaptador.discover(plano, limite=10, apos=pagina.proximo)
            assert segunda.itens == (ponto,) and not segunda.avisos
            assert adaptador.normalize(ponto).municipio_nome == MUNICIPIOS[0][1]


@pytest.mark.parametrize(
    ("nomes", "troca", "esperado"),
    [
        ((), None, None),
        ((CIDADE, CIDADE), None, None),
        ((CIDADE, "Sem par"), None, None),
        (("Sem par",), None, None),
        (("",), None, None),
        ((CIDADE,), ('admin_level" v="8', 'admin_level" v="7'), None),
        ((CIDADE,), ('boundary" v="administrative', 'boundary" v="political'), None),
        ((CIDADE,), ('lon="-43.8"', 'lon="-43.51"'), None),
        ((CIDADE,), None, "9001"),
    ],
)
def test_issue_354_poligono_e_homonimos(
    tmp_path: Path,
    nomes: tuple[str, ...],
    troca: tuple[str, str] | None,
    esperado: str | None,
) -> None:
    arquivo = _extrato(tmp_path, {}, *nomes)
    if troca:
        texto = arquivo.read_text()
        assert troca[0] in texto
        arquivo.write_text(texto.replace(*troca, 1))
    recorte = [estabelecimento(2, uf="SP", municipio_codigo="7777"), estabelecimento(4)]
    leitura = osm.ler_extrato(arquivo, estabelecimentos=recorte)
    assert leitura.relatorio.pontos_sem_municipio == int(esperado is None)
    (ponto,) = leitura.pontos
    assert ponto["municipio_codigo"] == esperado
    assert ponto["municipio_nome"] == (MUNICIPIOS[0][1] if esperado else None)


@pytest.mark.parametrize("antigo", [True, False])
def test_issue_354_sem_municipio_avisa_antes_da_meta(
    tmp_path: Path, antigo: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    if antigo:
        colunas = publicacao.COLUNAS["ponto_osm"]
        monkeypatch.setitem(
            publicacao.COLUNAS,
            "ponto_osm",
            tuple(c for c in colunas if c[0] != "dominio"),
        )
    publicar(
        tmp_path,
        estabelecimentos=[estabelecimento(2)],
        fonte_estabelecimentos=FONTE_RFB,
        pontos_osm=[ponto_osm(1, municipio_codigo=None, municipio_nome=None)],
        fonte_pontos_osm=FONTE_OSM,
    )
    with abrir(tmp_path) as versao:
        adaptador = AdaptadorCatalogo(versao)
        (ponto,) = versao.pontos_osm().itens
        assert adaptador.normalize(ponto).dominio is None
        plano = QueryPlan(meta=1, orcamento=1, municipios=("9001",))
        pagina = adaptador.discover(plano, limite=1, apos=None)
        assert (
            pagina.lidos == 1 and pagina.proximo is None and pagina.avisos == (AVISO,)
        )
        geral = QueryPlan(meta=1, orcamento=1, ufs=("RJ",))
        assert not adaptador.discover(geral, limite=1, apos=None).avisos


@pytest.mark.parametrize(
    "caso", ["grafia", "dois_codigos", "buraco", "via", "incompleta"]
)
def test_issue_354_grafias_e_limites(
    tmp_path: Path, caso: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(
        osm.GRAFIAS_MUNICIPAIS, ("RJ", "alfa sintetica"), "municipio sintetico alfa"
    )
    recorte = [estabelecimento(2)]
    if caso == "dois_codigos":
        recorte.append(estabelecimento(4, municipio_codigo="9988"))
    nos, vias, uf = _fronteira()
    nos.append((1, -43.8, -22.5, {"shop": "books"}))
    vertices, externo = _anel(100, (-43.95, -22.8, -43.55, -22.2))
    nos.extend(vertices)
    tags = {"boundary": "administrative", "admin_level": "8", "name": "Alfa Sintética"}
    membros = [("way", externo[0], "outer")]
    if caso == "buraco":
        internos, via = _anel(600, (-43.85, -22.55, -43.75, -22.45))
        nos.extend(internos)
        vias.append(via)
        membros.append(("way", via[0], "inner"))
    if caso == "incompleta":
        membros.append(("way", 770, "outer"))
    relacoes = [uf]
    if caso == "via":
        vias.append((externo[0], externo[1], tags))
    else:
        vias.append(externo)
        relacoes.append((111, membros, {"type": "boundary", **tags}))
    arquivo = tmp_path / "limites.osm"
    arquivo.write_text(extrato_xml(nos, vias, relacoes), encoding="utf-8")
    leitura = osm.ler_extrato(arquivo, estabelecimentos=recorte)
    assert leitura.pontos[0]["municipio_codigo"] == (
        "9001" if caso in ("grafia", "via") else None
    )


@pytest.mark.parametrize("chave", ["website", "contact:website"])
def test_issue_354_encurtador_e_social_nao_vazam(tmp_path: Path, chave: str) -> None:
    for host in (sorted(modelo.ENCURTADORES)[0], sorted(DOMINIOS_SOCIAIS)[0]):
        arquivo = _extrato(tmp_path, {chave: f"https://www.{host}/perfil"})
        leitura = osm.ler_extrato(arquivo)
        assert leitura.relatorio.sites_descartados == 1
        assert host not in repr(leitura)
        assert leitura.pontos[0]["dominio"] is None


def test_issue_354_cli_resolve_e_conta(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rfb, _ = entradas(tmp_path)
    arquivo = _extrato(
        tmp_path, {"website": SITE, "contact:website": _credencial()}, CIDADE
    )
    raiz = tmp_path / "catalogo"
    args = argumentos_importar(raiz, rfb, arquivo)[1:]
    assert comandos.executar(args) == 0
    saida, erros = capsys.readouterr()
    for valor in (EMAIL, TELEFONE, "caminho-sintetico", "example.org", "rotulo"):
        assert valor not in saida + erros
    relatorio = json.loads(saida)["relatorio_osm"]
    assert relatorio["pontos_com_site"] == relatorio["sites_descartados"] == 1
    assert (
        relatorio["pontos_sem_municipio"]
        == relatorio["pontos_com_sites_divergentes"]
        == 0
    )
    with abrir(raiz) as versao:
        estabelecimentos = versao.estabelecimentos().itens
        assert [e.cnpj for e in estabelecimentos] == [
            cnpj_sintetico(n) for n in (1, 2, 5, 6, 8)
        ]
        (ponto,) = versao.pontos_osm(municipio_codigo="9001").itens
        assert ponto.dominio == "example.com"


def test_issue_354_carga_osm_separada(tmp_path: Path) -> None:
    recorte = [estabelecimento(2)]
    arquivo = _extrato(tmp_path, {"website": SITE}, CIDADE)
    pontos = osm.ler_pontos(arquivo, estabelecimentos=recorte)
    assert pontos[0]["municipio_codigo"] == "9001"
    publicar(tmp_path, estabelecimentos=recorte, fonte_estabelecimentos=FONTE_RFB)
    osm.importar_pontos_osm(
        tmp_path, arquivo, versao_fonte="v1", estabelecimentos=recorte
    )
    with abrir(tmp_path) as versao:
        (ponto,) = versao.pontos_osm().itens
        assert (ponto.municipio_codigo, ponto.dominio) == ("9001", "example.com")


def test_issue_354_divisa_nao_escolhe_lado(tmp_path: Path) -> None:
    nos, vias, uf = _fronteira()
    nos.append((1, -43.8, -22.5, {"shop": "books"}))
    relacoes = [uf]
    for i, (x1, x2) in enumerate([(-43.9, -43.8), (-43.8, -43.6)]):
        vertices, via = _anel(100 + i * 50, (x1, -22.8, x2, -22.2))
        nos.extend(vertices)
        vias.append(via)
        relacoes.append(
            (
                via[0] + 1,
                [("way", via[0], "outer")],
                {
                    "type": "boundary",
                    "boundary": "administrative",
                    "admin_level": "8",
                    "name": MUNICIPIOS[i][1],
                },
            )
        )
    arquivo = tmp_path / "divisa.osm"
    arquivo.write_text(extrato_xml(nos, vias, relacoes), encoding="utf-8")
    leitura = osm.ler_extrato(
        arquivo, estabelecimentos=[estabelecimento(1), estabelecimento(2)]
    )
    assert leitura.pontos[0]["municipio_codigo"] is None
    assert leitura.relatorio.pontos_sem_municipio == 1


@pytest.mark.parametrize("ordem", [(0, 1), (1, 0)])
@pytest.mark.parametrize(
    ("sul", "norte"),
    [(-22.7415, -22.7400), (-22.7407001, -22.7406999)],
    ids=["controles-internos", "uma-unidade-da-fonte"],
)
def test_issue_354_divisa_inclinada(
    tmp_path: Path, ordem: tuple[int, int], sul: float, norte: float
) -> None:
    nos, vias, uf = _fronteira()
    # A diagonal 100–101 tem ponto médio (-43.8107, -22.7407).
    nos.extend(
        [
            (100, -43.8804, -22.7434, {}),
            (101, -43.7410, -22.7380, {}),
            (102, -43.7410, -22.7434, {}),
            (103, -43.8804, -22.7380, {}),
        ]
    )
    for indice, y in enumerate((-22.7407, sul, norte), 1):
        nos.append((indice, -43.8107, y, {"shop": "books"}))
    triangulos = ([100, 102, 101, 100], [100, 101, 103, 100])
    relacoes = [uf]
    for codigo, lado in enumerate(ordem, 140):
        vias.append((codigo, triangulos[lado], {}))
        tags = {
            "type": "boundary",
            "boundary": "administrative",
            "admin_level": "8",
            "name": MUNICIPIOS[lado][1],
        }
        relacoes.append((codigo, [("way", codigo, "outer")], tags))
    arquivo = tmp_path / "inclinada.osm"
    arquivo.write_text(extrato_xml(nos, vias, relacoes), encoding="utf-8")
    leitura = osm.ler_extrato(
        arquivo, estabelecimentos=[estabelecimento(2), estabelecimento(3)]
    )
    assert {
        p["osm_id"]: (p["municipio_codigo"], p["municipio_nome"])
        for p in leitura.pontos
    } == {1: (None, None), 2: MUNICIPIOS[0], 3: MUNICIPIOS[1]}
    assert leitura.relatorio.pontos_sem_municipio == 1
