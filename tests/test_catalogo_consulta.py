"""Consultas determinísticas e paginadas; leitura recusa versão incompleta (#112)."""

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from catalogo_sintetico import (
    FONTE_OSM,
    FONTE_RFB,
    estabelecimento,
    lote_estabelecimentos,
    lote_pontos,
    manifesto_de,
    ponto_osm,
    todas_as_paginas,
)
from raio_x.catalogo import (
    Estabelecimento,
    ParametroInvalido,
    PontoOsm,
    SemVersaoAtual,
    VersaoIncompleta,
    abrir,
    publicar,
)
from raio_x.catalogo import armazenamento, consulta


@pytest.fixture
def raiz(tmp_path: Path) -> Path:
    pasta = tmp_path / "catalogo"
    lote = lote_estabelecimentos(20)
    lote.append(  # entra só pelo secundário `ambos` (ramo 2 da A14)
        estabelecimento(
            21,
            cnae_principal="4711301",
            cnaes_secundarios=["6203100", "4751201"],
            tipo_negocio_esperado="saas",
            situacao_decisao_cnae="proposta",
        )
    )
    lote.append(estabelecimento(22, cnaes_secundarios=["6203100"]))
    publicar(
        pasta,
        estabelecimentos=lote,
        fonte_estabelecimentos=FONTE_RFB,
        pontos_osm=lote_pontos(14),
        fonte_pontos_osm=FONTE_OSM,
    )
    return pasta


def _todos(raiz: Path, **filtros: Any) -> list[Estabelecimento]:
    with abrir(raiz) as catalogo:
        return list(todas_as_paginas(catalogo.estabelecimentos, **filtros))


def test_ordem_estavel_por_cnpj_e_paginacao_sem_perda_nem_repeticao(raiz: Path) -> None:
    todos = _todos(raiz)
    assert [e.cnpj for e in todos] == sorted(e.cnpj for e in todos)
    assert len(todos) == 22 and len({e.cnpj for e in todos}) == 22
    with abrir(raiz) as catalogo:
        primeira = catalogo.estabelecimentos(limite=10)
        assert len(primeira.itens) == 10 and primeira.proximo == primeira.itens[-1].cnpj
        segunda = catalogo.estabelecimentos(limite=10, apos=primeira.proximo)
        resto = catalogo.estabelecimentos(limite=10, apos=segunda.proximo)
        assert len(resto.itens) == 2 and resto.proximo is None
        assert [*primeira.itens, *segunda.itens, *resto.itens] == todos
        assert primeira.versao == catalogo.versao
        assert catalogo.estabelecimentos(limite=22).proximo is None


def test_mesma_consulta_devolve_sempre_o_mesmo(raiz: Path) -> None:
    assert _todos(raiz, uf="RJ") == _todos(raiz, uf="RJ")


def test_registro_devolvido_tem_todos_os_campos_do_modelo(raiz: Path) -> None:
    primeiro = _todos(raiz)[0]
    esperado = estabelecimento(1)
    assert isinstance(primeiro, Estabelecimento)
    achado = {e.cnpj: e for e in _todos(raiz)}[esperado["cnpj"]]
    assert achado.nome_empresarial == esperado["nome_empresarial"]
    assert achado.nome_fantasia == esperado["nome_fantasia"]
    assert achado.cnaes_secundarios == tuple(esperado["cnaes_secundarios"])
    assert achado.empresario_individual is esperado["empresario_individual"]
    assert achado.precisao_geo == "municipio"
    assert (achado.latitude, achado.longitude) == (
        esperado["latitude"],
        esperado["longitude"],
    )
    assert achado.tipo_negocio_esperado == esperado["tipo_negocio_esperado"]
    assert achado.situacao_decisao_cnae == esperado["situacao_decisao_cnae"]


def test_filtro_por_uf_e_municipio(raiz: Path) -> None:
    alfa = _todos(raiz, uf="RJ", municipio_codigo="9001")
    assert alfa and {e.municipio_codigo for e in alfa} == {"9001"}
    assert _todos(raiz, municipio_codigo="9002") != alfa
    assert _todos(raiz, uf="SP") == []
    assert len(_todos(raiz, uf="RJ")) == 22


def test_filtro_por_cnae_principal_vale_pelo_principal(raiz: Path) -> None:
    achados = _todos(raiz, cnae="4751201")
    assert achados and all(e.cnae_principal == "4751201" for e in achados)
    # 4751201 aparece como secundário de um registro, mas só vale como principal.
    assert "4711301" not in {e.cnae_principal for e in achados}


def test_filtro_por_cnae_ambos_vale_tambem_pelo_secundario(raiz: Path) -> None:
    achados = _todos(raiz, cnae="6203100")
    principais = {e.cnae_principal for e in achados}
    assert "4711301" in principais  # entrou pelo secundário
    assert all(
        e.cnae_principal == "6203100" or "6203100" in e.cnaes_secundarios
        for e in achados
    )
    assert any("6203100" in e.cnaes_secundarios for e in achados)


def test_filtro_por_tipo_de_negocio_esperado(raiz: Path) -> None:
    saas = _todos(raiz, tipo_negocio="saas")
    assert saas and {e.tipo_negocio_esperado for e in saas} == {"saas"}
    por_tipo = sum(
        len(_todos(raiz, tipo_negocio=t))
        for t in ("ecommerce", "b2b_servicos", "clinica", "saas", "outro")
    )
    assert por_tipo == 22


def test_filtro_por_situacao_cadastral_compara_com_o_texto_gravado(
    tmp_path: Path,
) -> None:
    pasta = tmp_path / "catalogo"
    situacoes = ["ativa", "ativa", "baixada", "suspensa", "02"]
    publicar(
        pasta,
        estabelecimentos=[
            estabelecimento(n, situacao_cadastral=situacao)
            for n, situacao in enumerate(situacoes, start=1)
        ],
        fonte_estabelecimentos=FONTE_RFB,
    )

    assert len(_todos(pasta, situacao_cadastral="ativa")) == 2
    assert len(_todos(pasta, situacao_cadastral="baixada")) == 1
    assert _todos(pasta, situacao_cadastral="inapta") == []
    combinado = _todos(pasta, situacao_cadastral="ativa", uf="RJ")
    assert combinado == _todos(pasta, situacao_cadastral="ativa")
    with abrir(pasta) as catalogo, pytest.raises(ParametroInvalido) as erro:
        catalogo.estabelecimentos(situacao_cadastral=" ")
    assert "situacao_cadastral" in str(erro.value)


def test_filtros_combinados_sao_um_e(raiz: Path) -> None:
    combinado = _todos(raiz, uf="RJ", municipio_codigo="9001", tipo_negocio="clinica")
    assert all(
        e.municipio_codigo == "9001" and e.tipo_negocio_esperado == "clinica"
        for e in combinado
    )
    so_tipo = _todos(raiz, tipo_negocio="clinica")
    assert combinado == [e for e in so_tipo if e.municipio_codigo == "9001"]


def test_pontos_osm_em_ordem_de_tipo_e_id_com_paginacao(raiz: Path) -> None:
    with abrir(raiz) as catalogo:
        todos = list(todas_as_paginas(catalogo.pontos_osm))
        chaves = [(p.tipo_objeto, p.osm_id) for p in todos]
        assert chaves == sorted(chaves) and len(chaves) == 14
        pagina = catalogo.pontos_osm(limite=5)
        assert (
            pagina.proximo
            == f"{pagina.itens[-1].tipo_objeto}:{pagina.itens[-1].osm_id}"
        )
        assert catalogo.pontos_osm(limite=5, apos=pagina.proximo).itens == tuple(
            todos[5:10]
        )
        assert isinstance(todos[0], PontoOsm)
        esperado = ponto_osm(1)
        achado = next(p for p in todos if p.osm_id == esperado["osm_id"])
        assert (
            achado.etiquetas == esperado["etiquetas"]
            and achado.nome == esperado["nome"]
        )
        assert (achado.uf, achado.municipio_codigo) == (
            esperado["uf"],
            esperado["municipio_codigo"],
        )
        so_alfa = list(
            todas_as_paginas(catalogo.pontos_osm, uf="RJ", municipio_codigo="9001")
        )
        assert so_alfa and {p.municipio_codigo for p in so_alfa} == {"9001"}


@pytest.mark.parametrize(
    "argumentos",
    [
        {"limite": 0},
        {"limite": -3},
        {"limite": 10_001},
        {"limite": "10"},
        {"limite": True},
        {"apos": "12345"},
        {"apos": 7},
        {"cnae": "4711301"},
        {"cnae": "8630-5/03"},
        {"tipo_negocio": "varejo"},
        {"uf": ""},
        {"uf": 5},
        {"municipio_codigo": ""},
    ],
)
def test_parametros_invalidos_sao_recusados_com_motivo(
    raiz: Path, argumentos: dict[str, Any]
) -> None:
    with abrir(raiz) as catalogo, pytest.raises(ParametroInvalido) as erro:
        catalogo.estabelecimentos(**argumentos)
    assert str(erro.value)


@pytest.mark.parametrize(
    "argumentos",
    [
        {"apos": "node"},
        {"apos": "area:5"},
        {"apos": "node:x"},
        {"apos": "node:0"},
        {"limite": 0},
    ],
)
def test_cursor_e_limite_de_pontos_invalidos_sao_recusados(
    raiz: Path, argumentos: dict[str, Any]
) -> None:
    with abrir(raiz) as catalogo, pytest.raises(ParametroInvalido):
        catalogo.pontos_osm(**argumentos)


def test_valor_recusado_nao_e_repetido_na_mensagem(raiz: Path) -> None:
    with abrir(raiz) as catalogo, pytest.raises(ParametroInvalido) as erro:
        catalogo.estabelecimentos(tipo_negocio="valor-que-nao-deve-aparecer")
    assert "valor-que-nao-deve-aparecer" not in str(erro.value)


def test_versao_fechada_nao_responde(raiz: Path) -> None:
    catalogo = abrir(raiz)
    catalogo.fechar()
    catalogo.fechar()
    with pytest.raises(ParametroInvalido):
        catalogo.estabelecimentos()


def test_manifesto_exposto_e_copia(raiz: Path) -> None:
    with abrir(raiz) as catalogo:
        catalogo.manifesto["tabelas"].clear()
        assert catalogo.manifesto["tabelas"]


# ------------------------------------- AC3: leitura recusa versão incompleta


def _versao(raiz: Path) -> Path:
    return next((raiz / "versoes").iterdir())


def _parquet(raiz: Path, tabela: str) -> Path:
    return next((_versao(raiz) / tabela).rglob("*.parquet"))


def _alterar_manifesto(raiz: Path, mudar: Any) -> None:
    caminho = _versao(raiz) / "MANIFESTO.json"
    manifesto = json.loads(caminho.read_text(encoding="utf-8"))
    mudar(manifesto)
    caminho.write_text(json.dumps(manifesto), encoding="utf-8")


def _sem_manifesto(raiz: Path) -> None:
    (_versao(raiz) / "MANIFESTO.json").unlink()


def _manifesto_truncado(raiz: Path) -> None:
    (_versao(raiz) / "MANIFESTO.json").write_text('{"versao": ', encoding="utf-8")


def _manifesto_lista(raiz: Path) -> None:
    (_versao(raiz) / "MANIFESTO.json").write_text("[]", encoding="utf-8")


def _arquivo_faltando(raiz: Path) -> None:
    _parquet(raiz, "estabelecimento").unlink()


def _arquivo_alterado(raiz: Path) -> None:
    arquivo = _parquet(raiz, "ponto_osm")
    arquivo.write_bytes(arquivo.read_bytes() + b"\0")


def _arquivo_extra(raiz: Path) -> None:
    (_versao(raiz) / "estabelecimento" / "sobra.parquet").write_bytes(b"x")


def _licencas_removidas(raiz: Path) -> None:
    (_versao(raiz) / "LICENCAS.md").unlink()


def _hash_divergente(raiz: Path) -> None:
    def mudar(m: dict[str, Any]) -> None:
        chave = next(iter(m["arquivos"]))
        m["arquivos"][chave] = "0" * 64

    _alterar_manifesto(raiz, mudar)


def _esquema_futuro(raiz: Path) -> None:
    _alterar_manifesto(raiz, lambda m: m.update(versao_esquema=99))


def _versao_trocada(raiz: Path) -> None:
    _alterar_manifesto(raiz, lambda m: m.update(versao="000007-0123456789abcdef"))


def _contagem_divergente(raiz: Path) -> None:
    _alterar_manifesto(
        raiz, lambda m: m["tabelas"]["estabelecimento"].update(linhas=999)
    )


def _tabela_ausente_no_manifesto(raiz: Path) -> None:
    _alterar_manifesto(raiz, lambda m: m["tabelas"].pop("ponto_osm"))


def _arquivo_fora_da_pasta(raiz: Path) -> None:
    def mudar(m: dict[str, Any]) -> None:
        m["arquivos"]["../fora.parquet"] = "0" * 64
        m["tabelas"]["ponto_osm"]["arquivos"] = ["../fora.parquet"]

    _alterar_manifesto(raiz, mudar)


def _arquivo_nao_regular(raiz: Path) -> None:
    alvo = _parquet(raiz, "ponto_osm")
    original = alvo.with_name("original.bin")
    alvo.rename(original)
    alvo.symlink_to(original)


def _caminho_vazio_no_manifesto(raiz: Path) -> None:
    _alterar_manifesto(raiz, lambda m: m["arquivos"].update({"": "0" * 64}))


def _caminho_absoluto_no_manifesto(raiz: Path) -> None:
    _alterar_manifesto(raiz, lambda m: m["arquivos"].update({"/etc/hosts": "0" * 64}))


def _manifesto_listado_nele_mesmo(raiz: Path) -> None:
    _alterar_manifesto(
        raiz, lambda m: m["arquivos"].update({"MANIFESTO.json": "0" * 64})
    )


def _parquet_ilegivel_com_hash_correto(raiz: Path) -> None:
    arquivo = _parquet(raiz, "estabelecimento")
    arquivo.write_bytes(b"isto nao e parquet")
    relativo = arquivo.relative_to(_versao(raiz)).as_posix()
    sha = hashlib.sha256(b"isto nao e parquet").hexdigest()
    _alterar_manifesto(raiz, lambda m: m["arquivos"].update({relativo: sha}))


ADULTERACOES = [
    (_caminho_vazio_no_manifesto, "manifesto"),
    (_caminho_absoluto_no_manifesto, "manifesto"),
    (_manifesto_listado_nele_mesmo, "manifesto"),
    (_parquet_ilegivel_com_hash_correto, "ilegível"),
    (_sem_manifesto, "manifesto"),
    (_manifesto_truncado, "manifesto"),
    (_manifesto_lista, "manifesto"),
    (_arquivo_faltando, "falta"),
    (_arquivo_alterado, "diverge"),
    (_arquivo_extra, "fora do manifesto"),
    (_licencas_removidas, "falta"),
    (_hash_divergente, "diverge"),
    (_esquema_futuro, "esquema"),
    (_versao_trocada, "manifesto"),
    (_contagem_divergente, "linhas"),
    (_tabela_ausente_no_manifesto, "manifesto"),
    (_arquivo_fora_da_pasta, "manifesto"),
    (_arquivo_nao_regular, "arquivo"),
]


@pytest.mark.parametrize(
    ("adulterar", "motivo"), ADULTERACOES, ids=lambda x: getattr(x, "__name__", x)
)
def test_versao_incompleta_ou_adulterada_e_recusada_com_motivo(
    raiz: Path, adulterar: Any, motivo: str
) -> None:
    adulterar(raiz)
    with pytest.raises(VersaoIncompleta) as erro:
        abrir(raiz)
    assert motivo in str(erro.value)
    assert _versao(raiz).name in str(erro.value)


def test_sem_atual_ou_com_atual_apontando_para_versao_inexistente(raiz: Path) -> None:
    nome = _versao(raiz).name
    (raiz / "ATUAL").write_text("000042-0123456789abcdef\n", encoding="utf-8")
    with pytest.raises(VersaoIncompleta):
        abrir(raiz)
    (raiz / "ATUAL").unlink()
    with pytest.raises(SemVersaoAtual):
        abrir(raiz)
    with abrir(raiz, versao=nome) as catalogo:
        assert catalogo.versao == nome


def test_abrir_versao_com_nome_invalido_e_recusado(raiz: Path) -> None:
    with pytest.raises(ParametroInvalido):
        abrir(raiz, versao="../fora")


def test_arquivo_apagado_depois_de_aberto_nao_devolve_resultado_parcial(
    raiz: Path,
) -> None:
    with abrir(raiz) as catalogo:
        _parquet(raiz, "estabelecimento").unlink()
        with pytest.raises(VersaoIncompleta):
            catalogo.estabelecimentos()


def test_atual_que_mudou_e_foi_podada_e_relida(
    raiz: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    nome = _versao(raiz).name
    lidos = iter(["000001-0123456789abcdef", nome, nome])
    monkeypatch.setattr(consulta.armazenamento, "ler_ponteiro", lambda _r: next(lidos))
    with abrir(raiz) as catalogo:
        assert catalogo.versao == nome


def test_atual_que_nao_mudou_e_invalida_nao_e_relida_em_loop(
    raiz: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chamadas: list[int] = []

    def ler(_r: Path) -> str:
        chamadas.append(1)
        return "000001-0123456789abcdef"

    monkeypatch.setattr(consulta.armazenamento, "ler_ponteiro", ler)
    with pytest.raises(VersaoIncompleta):
        abrir(raiz)
    assert len(chamadas) == 2


def test_leitor_segura_a_trava_de_uso_ate_fechar(raiz: Path) -> None:
    nome = _versao(raiz).name
    trava = raiz / "uso" / f"{nome}.lock"
    with abrir(raiz):
        assert trava.is_file()
        assert not armazenamento.tentar_trava_exclusiva_de_uso(raiz, nome)
    outra = armazenamento.tentar_trava_exclusiva_de_uso(raiz, nome)
    assert outra
    armazenamento.soltar(outra)


def test_leitura_funciona_quando_a_trava_de_uso_nao_pode_ser_criada(raiz: Path) -> None:
    (raiz / "uso").write_text("arquivo no lugar da pasta", encoding="utf-8")
    with abrir(raiz) as catalogo:
        assert catalogo.estabelecimentos().itens
    assert (raiz / "uso").read_text(encoding="utf-8") == "arquivo no lugar da pasta"


def test_catalogo_copiado_sem_a_pasta_de_uso_continua_legivel(
    raiz: Path, tmp_path: Path
) -> None:
    copia = tmp_path / "copia"
    shutil.copytree(
        raiz, copia, ignore=shutil.ignore_patterns("uso", ".publicacao.lock")
    )
    with abrir(copia) as catalogo:
        assert len(list(todas_as_paginas(catalogo.estabelecimentos))) == 22
    assert manifesto_de(copia, _versao(copia).name)["sequencia"] == 1


def test_ponteiro_ilegivel_e_recusado(raiz: Path) -> None:
    (raiz / "ATUAL").unlink()
    (raiz / "ATUAL").mkdir()
    with pytest.raises(VersaoIncompleta, match="ponteiro"):
        abrir(raiz)
    (raiz / "ATUAL").rmdir()
    (raiz / "ATUAL").write_bytes(b"\xff\xfe")
    with pytest.raises(VersaoIncompleta, match="ponteiro"):
        abrir(raiz)


def test_validar_versao_com_nome_invalido(raiz: Path) -> None:
    with pytest.raises(VersaoIncompleta):
        armazenamento.validar_versao(raiz, "nome ruim")


def test_sem_fcntl_a_leitura_funciona_sem_a_trava_de_uso(
    raiz: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(armazenamento, "fcntl", None)
    with abrir(raiz) as catalogo:
        assert catalogo.estabelecimentos().itens
    assert not (raiz / "uso").exists()


def test_atual_que_muda_a_cada_tentativa_esgota_a_abertura(
    raiz: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    nomes = iter(f"{n:06d}-0123456789abcdef" for n in range(100, 200))
    monkeypatch.setattr(consulta.armazenamento, "ler_ponteiro", lambda _r: next(nomes))
    with pytest.raises(VersaoIncompleta, match="mudou"):
        abrir(raiz)
    assert not (raiz / "uso").exists() or not list((raiz / "uso").glob("0001*"))
