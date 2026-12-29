"""Exclusão de contato (#477): o que é o contato do alvo e o que só se parece. Só dados sintéticos."""

import html
import json
import sqlite3
import sys
import unicodedata
import zlib
from contextlib import closing

import pytest
from exclusao_suporte import EMAIL, SITE, TEL, WS_A, Banco, linhas, tem_contato

from raio_x.contatos import extrair_contatos
from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.execucao.exclusao_contato import _Contatos, _na_pagina, apagar_contato
from raio_x.exportar.texto import legivel
from raio_x.listas.bloqueio import MotivoDoBloqueio, TipoDeBloqueio
from raio_x.observacoes import ServicoObservacoes
from raio_x.site.extracao import extrair

VIZINHA = Alvo("company", f"vizinha-{WS_A}")
_DA_VIZINHA = {"telefone": "(81) 3000-1000", "email": "vendas@outra.example.net"}


def _montar(saida, telefone: str, vizinha: dict[str, str]) -> Alvo:
    b = Banco(saida / "banco")
    alvo = b.semear(valores={"telefone": telefone, "email": EMAIL})
    b.semear(nome="vizinha", valores=_DA_VIZINHA | vizinha, dominio="example.org")
    b.arm.chaves_de_marca.obter_ou_criar(WS_A, VIZINHA.tipo, VIZINHA.id)
    b.arm.fechar()
    return alvo


def _da_vizinha(saida) -> set[str]:
    """As linhas da vizinha, a chave e as páginas guardadas dela."""
    with closing(sqlite3.connect(saida / "banco" / "sift.sqlite3")) as con:
        paginas = {
            x
            for (x,) in con.execute(
                "SELECT s.sha256 FROM snapshot s JOIN source_occurrence o USING (occurrence_id)"
                " WHERE o.referencia_de_origem = 'https://example.org/'"
            )
        }
    return {
        repr((banco, tabela, sorted(linha.items())))
        for banco, tabela, linha in linhas(saida / "banco")
        if VIZINHA.id in repr(linha) or linha.get("sha256") in paginas
    }


def _valor(saida, claim_id: str) -> str:
    with closing(sqlite3.connect(saida / "banco" / "sift.sqlite3")) as con:
        sql = "SELECT valor FROM claim WHERE claim_id = ?"
        return con.execute(sql, (claim_id,)).fetchone()[0]


@pytest.mark.parametrize(
    "telefone, vizinha",
    [
        pytest.param(TEL, {"endereco": "Rua Sintética, 100, CEP 55550-199"}, id="cep"),
        pytest.param(
            TEL, {"endereco": "Rua Sintética, 100 - 55550-199"}, id="cep-sem-a-palavra"
        ),
        pytest.param(
            TEL, {"endereco": "Rua Sintética, 100, CEP 55550199"}, id="cep-sem-hifen"
        ),
        pytest.param(
            "(11) 2026-0115", {"horario": "Fechado em 2026-01-15"}, id="data-iso"
        ),
        pytest.param(
            "(11) 2801-2026", {"horario": "Fechado em 28/01/2026"}, id="data-br"
        ),
        pytest.param(
            TEL,
            {"descricao": "CNPJ 55.550.199/0001-13 (81) 3000-1000"},
            id="cnpj-e-telefone",
        ),
        pytest.param(
            TEL,
            {"descricao": "CNPJ 55550199000113 (81) 3000-1000"},
            id="cnpj-corrido-e-telefone",
        ),
        pytest.param(
            TEL, {"descricao": "Documento 55 550 199 0001 13"}, id="cnpj-em-grupos"
        ),
        pytest.param(
            TEL,
            {"descricao": "Documento 55550199 0001 13"},
            id="documento-de-outra-empresa-1",
        ),
        pytest.param(
            TEL,
            {"descricao": "Documento 55.550.199 0001-13"},
            id="documento-de-outra-empresa-2",
        ),
        pytest.param(
            TEL,
            {"descricao": "Documento 55 550 199/0001-13"},
            id="documento-de-outra-empresa-3",
        ),
        pytest.param(
            "(11) 95555-0199",
            {
                "telefone": "(11) 95555-0198",
                "endereco": "Rua Sintética, 184 - (11) 95555-0198",
            },
            id="numero-parecido",
        ),
        pytest.param(
            TEL, {"descricao": "Pedido 991155550199"}, id="fim-de-um-numero-maior"
        ),
        pytest.param(
            TEL, {"descricao": "Protocolo 115555019912"}, id="comeco-de-um-numero-maior"
        ),
        pytest.param(
            TEL, {"descricao": "Central 5555-0199 (21)"}, id="outro-ddd-depois"
        ),
        pytest.param(
            "(11) 93555-0199", {"telefone": "(11) 3555-0199"}, id="fixo-nao-e-o-celular"
        ),
        pytest.param(
            TEL, {"telefone": "(11) 9 5555-0199"}, id="celular-com-o-nono-separado"
        ),
        pytest.param(
            TEL,
            {"descricao": "Protocolo 9911555501990000"},
            id="dentro-de-outro-numero",
        ),
        pytest.param(
            TEL, {"descricao": "Capital social 55.550.199,00"}, id="valor-sem-cifrao"
        ),
        pytest.param(TEL, {"telefone": "(11) 5555-0198"}, id="um-digito-diferente"),
        pytest.param(TEL, {"telefone": "(21) 5555-0199"}, id="mesmo-local-outro-ddd"),
        pytest.param(TEL, {"telefone": "(11) 95555-0199"}, id="celular-contem-o-fixo"),
        pytest.param(
            TEL,
            {"descricao": "Documento 55550199-0001-13"},
            id="documento-de-outra-empresa-4",
        ),
        pytest.param(
            TEL,
            {"descricao": "Documento 55-550-199-0001-13"},
            id="documento-de-outra-empresa-5",
        ),
        pytest.param(
            TEL,
            {"descricao": "Documento (55 550 199/0001-13)"},
            id="documento-de-outra-empresa-6",
        ),
        pytest.param(
            TEL,
            {"descricao": "Documento 55550199\u00a00001-13"},
            id="documento-de-outra-empresa-7",
        ),
        pytest.param(
            TEL,
            {"descricao": "Pedido 9911\u200b55550199"},
            id="fim-de-um-numero-maior-2",
        ),
        pytest.param(TEL, {"email": "vendas@loja.example.net"}, id="mesmo-dominio"),
        pytest.param(
            TEL, {"email": "pre.atendimento@loja.example.net"}, id="email-que-contem"
        ),
    ],
)
def test_477_o_que_so_se_parece_com_o_contato_fica_com_a_vizinha(
    tmp_path, telefone, vizinha
):
    alvo = _montar(tmp_path, telefone, vizinha)
    antes = _da_vizinha(tmp_path)
    assert any("'conteudo'" in x for x in antes)

    feito = apagar_contato(tmp_path, WS_A, alvo, autor="Pessoa", confirmar=True)

    assert feito.outros_alvos == ()
    assert antes - _da_vizinha(tmp_path) == set()


def test_477_outra_escrita_do_mesmo_telefone_sai_da_vizinha(tmp_path):
    escritas = (
        "11 5555-0199",
        "+55 (11) 5555-0199",
        "011 5555-0199",
        "015 11 5555-0199",
        "0055 11 5555-0199",
        "(11)5555.0199",
        "1155550199",
        "https://wa.me/551155550199",
        "5555-0199 (11)",
        "Ligue 5555-0199",
        "(11) 55550-199",
        "Aberto em 2026-01-15: 5555-0199",
        "CEP 12345-678, fone 5555-0199",
    )
    alvo = _montar(
        tmp_path, TEL, {f"texto_{n}": escrita for n, escrita in enumerate(escritas)}
    )
    for n in range(len(escritas)):
        assert tem_contato(_valor(tmp_path, f"{VIZINHA.id}-texto_{n}"))

    feito = apagar_contato(tmp_path, WS_A, alvo, autor="Pessoa", confirmar=True)

    assert feito.outros_alvos == (VIZINHA,)
    ficaram = [
        valor
        for n in range(len(escritas))
        if tem_contato(valor := _valor(tmp_path, f"{VIZINHA.id}-texto_{n}"))
        or "[contato apagado]" not in valor
    ]
    assert ficaram == []


def test_477_celular_sem_o_nono_digito_e_o_mesmo_telefone(tmp_path):
    alvo = _montar(tmp_path, "(11) 96555-0199", {"telefone": "(11) 6555-0199"})

    feito = apagar_contato(tmp_path, WS_A, alvo, autor="Pessoa", confirmar=True)

    assert feito.outros_alvos == (VIZINHA,)
    assert _valor(tmp_path, f"{VIZINHA.id}-telefone") == "[contato apagado]"


def _com_pagina(saida, alvo: Alvo, html: str) -> str:
    """Grava `html` como uma leitura do site do alvo e devolve o SHA-256 da página."""
    b = Banco(saida / "banco")
    observacoes = ServicoObservacoes(b.arm.observacoes)
    empresas = ServicoEmpresas(b.arm.empresas, novo_id=lambda: "sem-uso")
    recurso = empresas.registrar_recurso(WS_A, "dominio", "example.com").entidade
    ocorrencia = observacoes.registrar_ocorrencia(
        WS_A,
        recurso,
        fonte="site",
        referencia_de_origem="https://example.com/contato",
        execucao="exec-pagina",
        politica_fonte=SITE,
    ).entidade
    snapshot = observacoes.registrar_snapshot(
        WS_A, ocorrencia, html.encode(), capturado_em=b.agora
    ).entidade
    observacoes.registrar_observacao(
        WS_A,
        snapshot=snapshot,
        ocorrencia=ocorrencia,
        recurso=recurso,
        campo="cadastro",
        valor="Padaria Sintética",
        versao_extracao="v1",
        lido_em=b.agora,
        alvo=alvo,
    )
    b.arm.fechar()
    return snapshot.sha256


def _paginas(saida) -> dict[str, str]:
    with closing(sqlite3.connect(saida / "banco" / "snapshots.sqlite3")) as con:
        guardadas = con.execute("SELECT sha256, dados FROM conteudo").fetchall()
    return {sha256: zlib.decompress(dados).decode() for sha256, dados in guardadas}


def _telefones_que_o_produto_le(html: str) -> set[str]:
    return {c.valor for c in extrair("https://example.com/", html).telefones}


def _so_o_alvo(saida, **valores: str) -> Alvo:
    b = Banco(saida / "banco")
    alvo = b.semear(valores={"telefone": TEL, "email": EMAIL} | valores)
    b.arm.fechar()
    return alvo


def _ld(campo: str) -> str:
    bloco = f'{{"@type": "LocalBusiness", {campo}}}'
    return f'<script type="application/ld+json">{bloco}</script><p>Padaria</p>'


@pytest.mark.parametrize(
    "html, o_extrator_le",
    [
        pytest.param("<p>Ligue (11) 5555<wbr>-0199</p>", True, id="quebra-opcional"),
        pytest.param(
            "<p>Ligue (11) 55<span>55-</span>0199</p>", True, id="em-duas-marcas"
        ),
        pytest.param("<p>Ligue (11) 5555-<!-- a -->0199</p>", True, id="comentario"),
        pytest.param(
            _ld(r'"telephone": "(11) 5555\u002d0199"'), True, id="dado-do-site"
        ),
        pytest.param(
            _ld(r'"email": "atendimento\u0040loja.example.net"'), False, id="email"
        ),
        pytest.param(
            "<p>(11) 5555-<b>0199</b><sup>1</sup></p>", False, id="nota-de-rodape"
        ),
        pytest.param(
            _ld(r'"description": "{\"fone\": \"(11) 5555\\u002d0199\"}"'),
            False,
            id="json-dentro-de-texto",
        ),
        pytest.param(
            "<p>atendimento@loja.example<span>.net</span></p>",
            False,
            id="email-em-duas-marcas",
        ),
    ],
)
def test_477_a_pagina_com_o_contato_em_escrita_que_o_produto_le_sai(
    tmp_path, html, o_extrator_le
):
    alvo = _so_o_alvo(tmp_path)
    pagina = _com_pagina(tmp_path, alvo, html)
    assert not tem_contato(html)
    assert ("551155550199" in _telefones_que_o_produto_le(html)) is o_extrator_le

    apagar_contato(tmp_path, WS_A, alvo, autor="Pessoa", confirmar=True)

    guardadas = _paginas(tmp_path)
    assert pagina not in guardadas
    assert not [
        h
        for h in guardadas.values()
        if "551155550199" in _telefones_que_o_produto_le(h)
    ]


def test_477_todo_telefone_do_alvo_leva_a_pagina_dele(tmp_path):
    fones = [f"(11) 5555-01{n:02d}" for n in range(11)]
    alvo = _so_o_alvo(tmp_path, descricao="Atendemos em " + " ou ".join(fones))
    paginas = [_com_pagina(tmp_path, alvo, f"<p>Ligue {fones[n]}</p>") for n in (5, 10)]

    apagar_contato(tmp_path, WS_A, alvo, autor="Pessoa", confirmar=True)

    assert set(paginas) & set(_paginas(tmp_path)) == set()
    assert "5555-01" not in _valor(tmp_path, f"{alvo.id}-descricao")


def test_477_o_contato_num_json_guardado_dentro_de_um_texto_de_json_sai(tmp_path):
    so_escapado = r'{"fone": "(11) 5555\u002d0199"}'
    alvo = _montar(tmp_path, TEL, {"bruto": json.dumps({"dados": so_escapado})})
    assert not tem_contato(_valor(tmp_path, f"{VIZINHA.id}-bruto"))
    registro = r'{"fone": "(11) 5555\u002d0199", "numero": 1155550199}'
    with closing(sqlite3.connect(tmp_path / "banco" / "sift.sqlite3")) as con, con:
        con.execute(
            "INSERT INTO oferta VALUES (?, 'aninhada', ?, '2026-12-01T00:00:00+00:00')",
            (WS_A, json.dumps({"dados": registro})),
        )

    feito = apagar_contato(tmp_path, WS_A, alvo, autor="Pessoa", confirmar=True)

    assert feito.outros_alvos == (VIZINHA,)
    assert _valor(tmp_path, f"{VIZINHA.id}-bruto") == "[contato apagado]"
    with closing(sqlite3.connect(tmp_path / "banco" / "sift.sqlite3")) as con:
        sql = "SELECT registro FROM oferta WHERE oferta_id = 'aninhada'"
        gravado = json.loads(con.execute(sql).fetchone()[0])["dados"]
    assert json.loads(gravado) == {
        "fone": "[contato apagado]",
        "numero": "[contato apagado]",
    }


def test_477_texto_que_nao_se_le_conta_como_contato_e_vira_o_marcador(tmp_path):
    alvo = _montar(tmp_path, TEL, {})
    # Cada um destes vira 18 caracteres na leitura: grande demais para conferir.
    ilegivel = "\ufdfa" * 20_000
    with closing(sqlite3.connect(tmp_path / "banco" / "sift.sqlite3")) as con, con:
        con.execute(
            "INSERT INTO oferta VALUES (?, 'ilegivel', ?, '2026-12-01T00:00:00+00:00')",
            (WS_A, ilegivel),
        )

    apagar_contato(tmp_path, WS_A, alvo, autor="Pessoa", confirmar=True)

    with closing(sqlite3.connect(tmp_path / "banco" / "sift.sqlite3")) as con:
        sql = "SELECT registro FROM oferta WHERE oferta_id = 'ilegivel'"
        assert con.execute(sql).fetchone()[0] == "[contato apagado]"


def test_477_contato_que_so_a_pagina_que_sai_mostra_entra_no_aviso_de_bloqueio(
    tmp_path,
):
    alvo = _so_o_alvo(tmp_path)
    _com_pagina(tmp_path, alvo, f"<p>{TEL} ou (11) 5555-0177</p>")

    def bloquear(tipo: TipoDeBloqueio, valor: str) -> None:
        b = Banco(tmp_path / "banco", valor)
        b.listas.bloquear(
            WS_A, tipo, valor, MotivoDoBloqueio.PEDIDO_DO_CONTATO, autor="Pessoa"
        )
        b.arm.fechar()

    def falta_bloquear() -> bool:
        return apagar_contato(tmp_path, WS_A, alvo, autor="Pessoa").sem_bloqueio

    bloquear(TipoDeBloqueio.TELEFONE, TEL)
    bloquear(TipoDeBloqueio.EMAIL, EMAIL)
    assert falta_bloquear()

    bloquear(TipoDeBloqueio.TELEFONE, "(11) 5555-0177")
    assert not falta_bloquear()


def test_477_no_texto_livre_o_endereco_por_extenso_vira_o_marcador_e_o_resto_fica(
    tmp_path,
):
    alvo = _so_o_alvo(tmp_path)
    escrito = "Fale em atendimento arroba loja ponto example ponto net hoje"
    with closing(sqlite3.connect(tmp_path / "banco" / "sift.sqlite3")) as con, con:
        con.execute(
            "INSERT INTO oferta VALUES (?, 'extenso', ?, '2026-12-01T00:00:00+00:00')",
            (WS_A, escrito),
        )

    apagar_contato(tmp_path, WS_A, alvo, autor="Pessoa", confirmar=True)

    with closing(sqlite3.connect(tmp_path / "banco" / "sift.sqlite3")) as con:
        sql = "SELECT registro FROM oferta WHERE oferta_id = 'extenso'"
        assert con.execute(sql).fetchone()[0] == "Fale em [contato apagado] hoje"


def test_477_endereco_que_o_alvo_escreveu_por_extenso_tambem_e_contato_dele(tmp_path):
    b = Banco(tmp_path / "banco")
    por_extenso = "Vendas arroba loja ponto example ponto org"
    alvo = b.semear(valores={"telefone": TEL, "email": EMAIL, "descricao": por_extenso})
    do_lado = _DA_VIZINHA | {"email": "vendas@loja.example.org"}
    b.semear(nome="vizinha", valores=do_lado, dominio="example.org")
    b.arm.fechar()

    feito = apagar_contato(tmp_path, WS_A, alvo, autor="Pessoa", confirmar=True)

    assert feito.outros_alvos == (VIZINHA,)
    assert _valor(tmp_path, f"{VIZINHA.id}-email") == "[contato apagado]"


# ---------------------------------------------------------------- texto ao lado (#562)

_CELULAR = "(11) 95555-0199"


@pytest.mark.parametrize(
    "fone, e164",
    [
        ("(11) 5555-0199", "551155550199"),
        ("11 5555-0199", "551155550199"),
        ("(11) 95555-0199", "5511955550199"),
        ("11 9 5555-0199", "5511955550199"),
        ("55115555 0199", "551155550199"),
    ],
)
def test_issue_562_o_telefone_do_alvo_e_reconhecido_seja_qual_for_o_texto_ao_lado(
    fone, e164
):
    contatos = _Contatos()
    contatos.juntar("telefone", fone)
    textos = [
        texto
        for n in range(1, 2000)
        for texto in (
            f"Rua Sintética, {n} {fone}",
            f"Rua Sintética, {n} - {fone}",
            f"{fone} / {n}",
            f"{fone}\n{n}",
        )
    ]

    lidos = [
        t
        for t in textos
        if e164 in {x["e164"] for x in extrair_contatos(t)["telefones"]}
    ]
    assert len(lidos) > 0.9 * len(textos)
    assert [t for t in lidos if not contatos.tem(t)] == []


@pytest.mark.parametrize("fone", ["1155550199", "(11) 55550199"])
def test_issue_562_seja_qual_for_o_texto_ao_lado_o_telefone_do_alvo_conta(fone):
    contatos = _Contatos()
    contatos.juntar("telefone", "(11) 5555-0199")
    textos = [f"{fone}{sinal}{n:04d}" for n in range(200) for sinal in "-./"]

    assert [t for t in textos if not contatos.tem(t)] == []


@pytest.mark.parametrize(
    "html, numeros",
    [
        pytest.param(
            "<p>Rua Sintética, {n} (11) 95555-0199</p>",
            range(180, 190),
            id="texto-antes",
        ),
        pytest.param(
            "<p>Rua Sintética, {n} - 11 95555<b>-0199</b></p>",
            range(180, 190),
            id="texto-antes-com-marcas",
        ),
        pytest.param(
            "<p>(11) 95555-0199 / {n}</p>", range(320, 330), id="texto-depois"
        ),
    ],
)
def test_issue_562_a_pagina_com_o_telefone_do_alvo_sai_seja_qual_for_o_texto_ao_lado(
    tmp_path, html, numeros
):
    alvo = _so_o_alvo(tmp_path, telefone=_CELULAR)
    paginas = {_com_pagina(tmp_path, alvo, html.format(n=n)) for n in numeros}

    apagar_contato(tmp_path, WS_A, alvo, autor="Pessoa", confirmar=True)

    guardadas = _paginas(tmp_path)
    assert paginas & set(guardadas) == set()
    assert not [
        h
        for h in guardadas.values()
        if "5511955550199" in _telefones_que_o_produto_le(h)
    ]


def test_issue_562_no_texto_guardado_o_telefone_sai_seja_qual_for_o_texto_ao_lado(
    tmp_path,
):
    textos = {f"texto_{n}": f"Rua Sintética, {n} {_CELULAR}" for n in range(180, 190)}
    alvo = _montar(tmp_path, _CELULAR, textos)

    feito = apagar_contato(tmp_path, WS_A, alvo, autor="Pessoa", confirmar=True)

    assert feito.outros_alvos == (VIZINHA,)
    ficaram = [c for c in textos if "95555" in _valor(tmp_path, f"{VIZINHA.id}-{c}")]
    assert ficaram == []


_EMAIL_LIDO = "atendimento@padaria-sintetica.test"
_AO_LADO = ("\u200b", "\ufeff", "\u202c", "\u32c0")


def _o_extrator_le(texto: str) -> set[str]:
    achados = extrair_contatos(texto)
    telefones = {t["e164"] for t in achados["telefones"]}
    return telefones | {e["email"] for e in achados["emails"]}


def _lidos_na_pagina(html: str) -> set[str]:
    emails = {c.valor for c in extrair("https://example.com/", html).emails}
    return _telefones_que_o_produto_le(html) | emails


def test_issue_562_todo_contato_do_alvo_que_o_produto_le_conta():
    todos = [chr(i) for i in range(sys.maxunicode + 1) if not 0xD800 <= i <= 0xDFFF]
    # Um por classe: a categoria do caractere e as categorias do que ele vira quando lido.
    classes = {
        (unicodedata.category(c), *map(unicodedata.category, legivel(c))): c
        for c in todos
    }
    vizinhos = set(classes.values()) | set(_AO_LADO)
    contatos = _Contatos()
    contatos.juntar("telefone", _CELULAR)
    contatos.juntar("telefone", "(11) 5555-0199")
    contatos.juntar("telefone", "0800 765 4321")
    contatos.juntar("email", _EMAIL_LIDO)
    moldes = [
        (molde, esperado)
        for fone, esperado in (
            (_CELULAR, "5511955550199"),
            ("1155550199", "551155550199"),
            ("0800 765 4321", "08007654321"),
        )
        for molde in (
            fone + "{c}",
            fone + "{c}0800 123 4567",
            fone + "{c}x",
            fone + "{c}.1",
            "0800 123 4567{c}" + fone,
            "x{c}" + fone,
            "1.{c}" + fone,
        )
    ]
    moldes += [("{c}x " + _EMAIL_LIDO + "{c}x", _EMAIL_LIDO)]

    lidos = [
        texto
        for c in sorted(vizinhos)
        for molde, esperado in moldes
        if esperado in _o_extrator_le(texto := molde.format(c=c))
    ]

    assert len(lidos) > len(vizinhos)
    assert [ascii(t) for t in lidos if not contatos.tem(t)][:20] == []


@pytest.mark.parametrize(
    "html, contato",
    [
        pytest.param(
            "<p>Ligue (11) 95555-0199{c}0800 123 4567</p>",
            "5511955550199",
            id="telefone-1",
        ),
        pytest.param(
            "<p>Ligue (11) 95555-0199{c}24h</p>", "5511955550199", id="telefone-2"
        ),
        pytest.param(f"<p>Escreva: {_EMAIL_LIDO}{{c}}x</p>", _EMAIL_LIDO, id="email"),
    ],
)
def test_issue_562_a_pagina_em_que_o_produto_le_o_contato_do_alvo_sai(
    tmp_path, html, contato
):
    alvo = _so_o_alvo(tmp_path, telefone=_CELULAR, email=_EMAIL_LIDO)
    paginas = set()
    for c in _AO_LADO:
        assert contato in _lidos_na_pagina(html.format(c=c))
        paginas.add(_com_pagina(tmp_path, alvo, html.format(c=c)))

    apagar_contato(tmp_path, WS_A, alvo, autor="Pessoa", confirmar=True)

    guardadas = _paginas(tmp_path)
    assert paginas & set(guardadas) == set()
    assert not [h for h in guardadas.values() if contato in _lidos_na_pagina(h)]


def test_issue_562_no_texto_guardado_sai_o_telefone_que_o_produto_le(tmp_path):
    textos = {
        f"texto_{n}": f"Ligue {_CELULAR}{c}0800 123 4567"
        for n, c in enumerate(_AO_LADO)
    }
    assert all("5511955550199" in _o_extrator_le(t) for t in textos.values())
    alvo = _montar(tmp_path, _CELULAR, textos)

    feito = apagar_contato(tmp_path, WS_A, alvo, autor="Pessoa", confirmar=True)

    assert feito.outros_alvos == (VIZINHA,)
    ficaram = [_valor(tmp_path, f"{VIZINHA.id}-{c}") for c in textos]
    assert ficaram == ["[contato apagado]"] * len(textos)


def test_issue_562_no_texto_livre_sai_so_o_telefone_do_alvo():
    contatos = _Contatos()
    contatos.juntar("telefone", _CELULAR)

    for c in _AO_LADO:
        resto = f"{c}0800 123 4567"
        assert contatos.apagar(f"Ligue {_CELULAR}{resto}") == (
            f"Ligue [contato apagado]{resto}"
        )
    outro = _Contatos()
    outro.juntar("telefone", "(11) 5555-0199")
    texto = "Fone 55115555 0199 47 fim"
    assert "551155550199" in _o_extrator_le(texto)
    assert outro.apagar(texto) == "Fone [contato apagado] 47 fim"


def test_issue_562_o_contato_do_alvo_num_texto_de_um_json_conta():
    contatos = _Contatos()
    contatos.juntar("telefone", _CELULAR)
    texto = "(11)\u00a095555-0199\u200b0800 123 4567"
    assert "5511955550199" in _o_extrator_le(texto)

    assert contatos.tem(json.dumps({"descricao": texto}))


def test_issue_562_o_celular_do_alvo_que_o_produto_le_conta():
    contatos = _Contatos()
    contatos.juntar("telefone", "(11) 98888-0199")
    texto = "https://wa.me/551188880199\u200b0800 123 4567"
    assert "551188880199" in _o_extrator_le(texto)

    assert contatos.tem(texto)


def test_issue_562_o_que_o_produto_le_no_texto_inteiro_conta():
    contatos = _Contatos()
    contatos.juntar("email", _EMAIL_LIDO)
    texto = f"x\u200b{_EMAIL_LIDO}\\\\.br"
    assert _EMAIL_LIDO in _o_extrator_le(texto)

    assert contatos.tem(texto)


_SITE_DA_EMPRESA = "https://empresa.example/"
# Os campos do dado estruturado que o produto lê: o tipo de valor e como o campo o leva.
_CAMPOS_DO_DADO = {
    "telephone": ("fone", lambda v: v),
    "email": ("email", lambda v: v),
    "contactPoint": ("fone", lambda v: {"@type": "ContactPoint", "telephone": v}),
    "sameAs": ("fone", lambda v: [f"https://wa.me/{v}"]),
}
# As outras partes da página que o produto lê.
_NA_PAGINA = {
    "texto": ("fone", "<p>Fone {}</p>"),
    "texto-whatsapp": ("fone", "<p>WhatsApp: {}</p>"),
    "link-tel": ("fone", '<a href="tel:{}">ligue</a>'),
    "link-mailto": ("email", '<a href="mailto:{}">escreva</a>'),
    "link-wa": ("zap", '<a href="https://wa.me/{}">zap</a>'),
    "link-api": ("zap", '<a href="https://api.whatsapp.com/send?phone={}">zap</a>'),
    "link-lista": ("zap", '<a href="https://zap.example.com/send?phone={}">zap</a>'),
}


def _paginas_de_cada_parte(valores):
    """(parte, valor, página) de cada valor em cada parte, o dado nos três tipos de nó."""
    for campo, (tipo, levar) in _CAMPOS_DO_DADO.items():
        for n, site in enumerate((None, _SITE_DA_EMPRESA, "https://outra.example/")):
            for valor in valores[tipo]:
                no = {"@type": "Store", "name": "Loja", campo: levar(valor)}
                no |= {"url": site} if site else {}
                dado = json.dumps(no, ensure_ascii=False)
                bloco = f'<script type="application/ld+json">{dado}</script>'
                yield f"{campo}-{n}", valor, bloco
    for parte, (tipo, molde) in _NA_PAGINA.items():
        for valor in valores[tipo]:
            yield parte, valor, molde.format(html.escape(valor))


def _o_produto_le_o_alvo(pagina: str, contatos: _Contatos) -> bool:
    lido = extrair(_SITE_DA_EMPRESA, pagina)
    numeros = (*lido.telefones, *lido.whatsapps)
    return (
        any(c.valor.lstrip("+") == "5511955550199" for c in numeros)
        or any(c.valor.casefold() == _EMAIL_LIDO for c in lido.emails)
        or any(contatos.tem(c.valor) for c in lido.json_ld)
    )


def test_issue_562_em_cada_parte_da_pagina_o_contato_do_alvo_que_o_produto_le_conta(
    monkeypatch,
):
    # Outro endereço de WhatsApp, em domínio reservado, posto na lista que o produto lê.
    hosts = {"api.whatsapp.com", "zap.example.com"}
    monkeypatch.setattr("raio_x.site.extracao._HOSTS_WHATSAPP", hosts)
    contatos = _Contatos()
    contatos.juntar("telefone", _CELULAR)
    contatos.juntar("email", _EMAIL_LIDO)
    todos = [chr(i) for i in range(sys.maxunicode + 1) if not 0xD800 <= i <= 0xDFFF]
    um_de_cada = {unicodedata.category(c): c for c in todos}.values()
    vizinhos = sorted(set(um_de_cada) | set(_AO_LADO))
    espacos = (("  ", "-"), ("\u00a0 ", "\r\n "))
    zap = "5511955550199"
    valores = {
        "fone": [
            valor
            for a, b in espacos
            for fone in [f"(11){a}95555{b}0199"]
            for c in vizinhos
            for valor in (f"{fone}{c}24h", f"0800 123 4567{c}{fone}")
        ],
        "email": [
            valor
            for a, _ in espacos
            for c in vizinhos
            for valor in (f"{_EMAIL_LIDO}{c}x", f"x{a}{c}{_EMAIL_LIDO}")
        ],
        "zap": [
            f"{mais}{zap}{fim}"
            for mais in ("", "+")
            for fim in ("", "/", "?text=oi", "&text=1")
        ]
        + [
            f"{zap}{meio}{c}24h"
            for meio in ("?text=oi", "&text=1", "#")
            for c in vizinhos
        ],
    }

    lidas, perdidas = set(), []
    for parte, valor, trecho in _paginas_de_cada_parte(valores):
        pagina = f"<html><body>{trecho}</body></html>"
        if _o_produto_le_o_alvo(pagina, contatos):
            lidas.add(parte)
            if not _na_pagina(contatos, pagina):
                perdidas.append((parte, ascii(valor)))

    dos_dados = {f"{campo}-{n}" for campo in _CAMPOS_DO_DADO for n in range(3)}
    assert lidas == dos_dados | set(_NA_PAGINA)
    assert perdidas[:20] == []


@pytest.mark.parametrize(
    "fim, sai",
    [
        pytest.param("0199", True, id="do-alvo"),
        pytest.param("0198", False, id="de-outro"),
    ],
)
def test_issue_562_a_pagina_com_o_telefone_do_alvo_num_dado_do_site_sai(
    tmp_path, fim, sai
):
    alvo = _so_o_alvo(tmp_path, telefone=_CELULAR)
    campo = f'"telephone": "(11)  95555-{fim}\u200b24h"'
    pagina = _com_pagina(tmp_path, alvo, _ld(campo))

    apagar_contato(tmp_path, WS_A, alvo, autor="Pessoa", confirmar=True)

    assert (pagina not in _paginas(tmp_path)) is sai


def test_issue_562_o_telefone_do_alvo_depois_de_muitos_outros_conta():
    contatos = _Contatos()
    contatos.juntar("telefone", _CELULAR)
    outros = " / ".join(f"(11) 9400{n}-000{n}" for n in range(1, 7))

    assert contatos.tem(f"{outros} / {_CELULAR}\u200b0800 123 4567")
