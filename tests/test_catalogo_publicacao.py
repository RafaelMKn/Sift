"""Publicação atômica, rollback e retenção do catálogo em Parquet (#112)."""

import errno
import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Any

import duckdb
import pytest

from catalogo_sintetico import (
    FONTE_OSM,
    FONTE_RFB,
    arvore,
    estabelecimento,
    lote_estabelecimentos,
    lote_pontos,
    manifesto_de,
    todas_as_paginas,
)
from raio_x.catalogo import (
    CatalogoIndisponivel,
    LoteRecusado,
    ParametroInvalido,
    PublicacaoFalhou,
    ReversaoImpossivel,
    SemVersaoAtual,
    VersaoIncompleta,
    abrir,
    listar_versoes,
    podar,
    publicar,
    reverter,
    versao_atual,
)
from raio_x.catalogo import armazenamento, publicacao


def _publicar(raiz: Path, n: int = 4, **extra: Any) -> Any:
    args: dict[str, Any] = {
        "estabelecimentos": lote_estabelecimentos(n),
        "fonte_estabelecimentos": FONTE_RFB,
        "pontos_osm": lote_pontos(n),
        "fonte_pontos_osm": FONTE_OSM,
    }
    args.update(extra)
    return publicar(raiz, **args)


def _cnpjs(raiz: Path) -> list[str]:
    with abrir(raiz) as catalogo:
        return [e.cnpj for e in todas_as_paginas(catalogo.estabelecimentos)]


# -------------------------------------------------------------- primeira versão


def test_primeira_publicacao_grava_versao_manifesto_e_ponteiro(tmp_path: Path) -> None:
    raiz = tmp_path / "catalogo"
    resultado = _publicar(raiz)
    assert resultado.gravou and resultado.versao_anterior is None
    assert resultado.versao.startswith("000001-")
    assert (raiz / "ATUAL").read_text(encoding="utf-8") == resultado.versao + "\n"
    assert listar_versoes(raiz) == [resultado.versao]
    assert versao_atual(raiz) == resultado.versao

    manifesto = manifesto_de(raiz, resultado.versao)
    assert manifesto["versao_esquema"] == 1
    assert manifesto["sequencia"] == 1
    assert manifesto["entrada_sha256"] == resultado.entrada_sha256
    assert manifesto["tabelas"]["estabelecimento"]["linhas"] == 4
    assert manifesto["tabelas"]["ponto_osm"]["linhas"] == 4
    pasta = raiz / "versoes" / resultado.versao
    for relativo, sha in manifesto["arquivos"].items():
        assert hashlib.sha256((pasta / relativo).read_bytes()).hexdigest() == sha
    assert "MANIFESTO.json" not in manifesto["arquivos"]
    assert armazenamento.ARQUIVO_LICENCAS in manifesto["arquivos"]
    assert not list((raiz / "staging").iterdir())


def test_manifesto_traz_fonte_versao_licenca_e_atribuicao_por_tabela(
    tmp_path: Path,
) -> None:
    raiz = tmp_path / "c"
    versao = _publicar(raiz).versao
    tabelas = manifesto_de(raiz, versao)["tabelas"]
    rfb, osm = tabelas["estabelecimento"], tabelas["ponto_osm"]
    assert rfb["fonte"] == "Receita Federal do Brasil, dados abertos do CNPJ"
    assert rfb["versao_fonte"] == "2026-11"
    assert (
        rfb["atribuicao"] == "Fonte: Receita Federal do Brasil, dados abertos do CNPJ"
    )
    assert "Creative Commons Attribution" in rfb["licenca"]
    assert osm["fonte"] == "OpenStreetMap"
    assert osm["versao_fonte"] == "2026-12-01"
    assert "ODbL" in osm["licenca"] and "OpenStreetMap" in osm["atribuicao"]
    licencas = (raiz / "versoes" / versao / armazenamento.ARQUIVO_LICENCAS).read_text(
        encoding="utf-8"
    )
    for tabela in (rfb, osm):
        assert tabela["atribuicao"] in licencas and tabela["licenca"] in licencas


def test_tabelas_ficam_em_arquivos_separados_por_origem(tmp_path: Path) -> None:
    raiz = tmp_path / "c"
    versao = _publicar(raiz).versao
    tabelas = manifesto_de(raiz, versao)["tabelas"]
    arquivos_rfb = set(tabelas["estabelecimento"]["arquivos"])
    arquivos_osm = set(tabelas["ponto_osm"]["arquivos"])
    assert arquivos_rfb and arquivos_osm and not arquivos_rfb & arquivos_osm
    assert all(a.startswith("estabelecimento/") for a in arquivos_rfb)
    assert all(a.startswith("ponto_osm/") for a in arquivos_osm)


# ---------------------------------------------------- AC1: lote inválido recusado


def _lote_ruim(caso: str) -> list[dict[str, Any]]:
    lote = lote_estabelecimentos(3, inicio=50)
    if caso == "cnpj repetido":
        lote.append(dict(lote[0]))
    elif caso == "campo obrigatorio ausente":
        del lote[1]["nome_empresarial"]
    elif caso == "uf fora do recorte":
        lote[2]["uf"] = "SP"
    else:
        lote[0]["cnae_principal"] = "4711301"
    return lote


CASOS_RECUSA = [
    ("cnpj repetido", "cnpj_repetido"),
    ("campo obrigatorio ausente", "campo_obrigatorio_ausente"),
    ("uf fora do recorte", "uf_fora_do_recorte"),
    ("cnae fora do mapa", "cnae_fora_do_mapa"),
]


@pytest.mark.parametrize(("caso", "codigo"), CASOS_RECUSA)
def test_lote_invalido_e_recusado_e_o_atual_nao_muda(
    tmp_path: Path, caso: str, codigo: str
) -> None:
    raiz = tmp_path / "c"
    anterior = _publicar(raiz)
    antes = arvore(raiz)
    with pytest.raises(LoteRecusado) as erro:
        publicar(
            raiz,
            estabelecimentos=_lote_ruim(caso),
            fonte_estabelecimentos=FONTE_RFB,
        )
    assert codigo in {p.codigo for p in erro.value.problemas}
    assert versao_atual(raiz) == anterior.versao
    assert arvore(raiz) == antes
    assert listar_versoes(raiz) == [anterior.versao]


@pytest.mark.parametrize(("caso", "codigo"), CASOS_RECUSA)
def test_lote_invalido_sem_catalogo_previo_nao_cria_nada(
    tmp_path: Path, caso: str, codigo: str
) -> None:
    raiz = tmp_path / "ainda-nao-existe"
    with pytest.raises(LoteRecusado):
        publicar(
            raiz,
            estabelecimentos=_lote_ruim(caso),
            fonte_estabelecimentos=FONTE_RFB,
        )
    assert not raiz.exists()


def test_ponto_osm_invalido_tambem_recusa_o_lote_inteiro(tmp_path: Path) -> None:
    raiz = tmp_path / "c"
    anterior = _publicar(raiz)
    antes = arvore(raiz)
    pontos = lote_pontos(3, inicio=70)
    pontos.append(dict(pontos[0]))
    with pytest.raises(LoteRecusado):
        _publicar(raiz, pontos_osm=pontos)
    assert versao_atual(raiz) == anterior.versao and arvore(raiz) == antes


@pytest.mark.parametrize(
    "argumentos",
    [
        {},
        {"estabelecimentos": []},
        {"pontos_osm": []},
    ],
)
def test_publicacao_sem_dados_e_recusada(
    tmp_path: Path, argumentos: dict[str, Any]
) -> None:
    raiz = tmp_path / "c"
    with pytest.raises(LoteRecusado) as erro:
        publicar(raiz, **argumentos)
    assert "lote_vazio" in {p.codigo for p in erro.value.problemas}
    assert not raiz.exists()


@pytest.mark.parametrize("campo", ["fonte", "versao_fonte", "licenca", "atribuicao"])
def test_fonte_incompleta_ou_ausente_recusa_o_lote(tmp_path: Path, campo: str) -> None:
    raiz = tmp_path / "c"
    incompleta = FONTE_RFB.__class__(**{**FONTE_RFB.__dict__, campo: " "})
    with pytest.raises(LoteRecusado) as erro:
        _publicar(raiz, fonte_estabelecimentos=incompleta)
    assert ("fonte_incompleta", campo) in {
        (p.codigo, p.campo) for p in erro.value.problemas
    }
    with pytest.raises(LoteRecusado) as sem_fonte:
        _publicar(raiz, fonte_pontos_osm=None)
    assert "fonte_incompleta" in {p.codigo for p in sem_fonte.value.problemas}
    assert not raiz.exists()


# ------------------------------------- AC2: falha em cada etapa preserva o anterior

ETAPAS = ["staging", "gravacao", "manifesto", "promocao", "ponteiro"]


def _falhar(monkeypatch: pytest.MonkeyPatch, etapa: str) -> None:
    def explode(*_args: Any, **_kw: Any) -> None:
        raise OSError(errno.ENOSPC, "disco cheio simulado")

    monkeypatch.setattr(publicacao, f"_etapa_{etapa}", explode)


@pytest.mark.parametrize("etapa", ETAPAS)
def test_falha_em_cada_etapa_preserva_o_catalogo_anterior(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, etapa: str
) -> None:
    raiz = tmp_path / "c"
    anterior = _publicar(raiz)
    cnpjs_antes = _cnpjs(raiz)
    antes = arvore(raiz)
    _falhar(monkeypatch, etapa)
    with pytest.raises(PublicacaoFalhou) as erro:
        _publicar(raiz, 7)
    assert erro.value.etapa == etapa
    assert etapa in str(erro.value) and "disco cheio simulado" in str(erro.value)
    assert not erro.value.restos
    assert versao_atual(raiz) == anterior.versao
    assert arvore(raiz) == antes
    assert listar_versoes(raiz) == [anterior.versao]
    assert not list((raiz / "staging").iterdir())
    assert _cnpjs(raiz) == cnpjs_antes
    monkeypatch.undo()
    seguinte = _publicar(raiz, 7)
    assert (
        seguinte.versao.startswith("000002-")
        and seguinte.versao_anterior == anterior.versao
    )


def test_falha_na_primeira_publicacao_deixa_o_catalogo_sem_atual(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raiz = tmp_path / "c"
    _falhar(monkeypatch, "ponteiro")
    with pytest.raises(PublicacaoFalhou):
        _publicar(raiz)
    assert versao_atual(raiz) is None
    assert listar_versoes(raiz) == []
    with pytest.raises(SemVersaoAtual):
        abrir(raiz)


def test_falha_real_ao_trocar_o_ponteiro_remove_o_temporario(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raiz = tmp_path / "c"
    anterior = _publicar(raiz)
    original = os.replace

    def replace_que_falha(origem: Any, destino: Any) -> None:
        if Path(destino).name == "ATUAL":
            raise OSError(errno.EIO, "falha de E/S simulada")
        original(origem, destino)

    monkeypatch.setattr(os, "replace", replace_que_falha)
    with pytest.raises(PublicacaoFalhou) as erro:
        _publicar(raiz, 6)
    assert erro.value.etapa == "ponteiro"
    monkeypatch.undo()
    assert versao_atual(raiz) == anterior.versao
    assert not [p for p in raiz.iterdir() if p.name.startswith("ATUAL.")]
    assert not list((raiz / "staging").iterdir())
    assert listar_versoes(raiz) == [anterior.versao]


def _interromper_depois_da_troca(monkeypatch: pytest.MonkeyPatch, como: str) -> None:
    """Interrompe (KeyboardInterrupt) logo depois do `os.replace` real do ATUAL."""
    if como == "sincronizacao":

        def interrompe(_pasta: Any) -> None:
            raise KeyboardInterrupt

        monkeypatch.setattr(armazenamento, "_sincronizar_pasta", interrompe)
        return
    original = os.replace

    def replace_e_interrompe(origem: Any, destino: Any) -> None:
        original(origem, destino)
        if Path(destino).name == "ATUAL":
            raise KeyboardInterrupt

    monkeypatch.setattr(os, "replace", replace_e_interrompe)


@pytest.mark.parametrize("como", ["sincronizacao", "retorno_do_replace"])
def test_interrupcao_depois_da_troca_real_do_atual_preserva_a_versao_promovida(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, como: str
) -> None:
    raiz = tmp_path / "c"
    anterior = _publicar(raiz, 3)
    _interromper_depois_da_troca(monkeypatch, como)
    with pytest.raises(KeyboardInterrupt):
        _publicar(raiz, 6)
    monkeypatch.undo()
    nova = versao_atual(raiz)
    assert nova is not None and nova != anterior.versao
    assert (raiz / "versoes" / nova).is_dir()
    with abrir(raiz) as catalogo:
        assert catalogo.versao == nova
        assert len(list(todas_as_paginas(catalogo.estabelecimentos))) == 6
    assert listar_versoes(raiz) == [anterior.versao, nova]
    assert not list((raiz / "staging").iterdir())
    assert reverter(raiz) == anterior.versao


def test_interrupcao_antes_da_troca_continua_apagando_a_versao_nao_efetivada(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raiz = tmp_path / "c"
    anterior = _publicar(raiz, 3)
    antes = arvore(raiz)

    def interrompe(*_a: Any, **_k: Any) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(publicacao, "_etapa_ponteiro", interrompe)
    with pytest.raises(KeyboardInterrupt):
        _publicar(raiz, 6)
    assert versao_atual(raiz) == anterior.versao and arvore(raiz) == antes
    assert listar_versoes(raiz) == [anterior.versao]
    assert not list((raiz / "staging").iterdir())


def test_ponteiro_ilegivel_na_limpeza_conta_como_efetivado_e_preserva_a_versao(
    tmp_path: Path,
) -> None:
    raiz = tmp_path / "c"
    raiz.mkdir()
    (raiz / "ATUAL").write_text("lixo\n", encoding="utf-8")
    assert publicacao._efetivada(publicacao._Contexto(raiz, "000001-" + "a" * 16))


def test_erro_do_duckdb_na_gravacao_vira_falha_da_etapa(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(*_a: Any, **_k: Any) -> None:
        raise duckdb.IOException("parquet simulado")

    monkeypatch.setattr(publicacao, "_etapa_gravacao", explode)
    with pytest.raises(PublicacaoFalhou) as erro:
        _publicar(tmp_path / "c")
    assert erro.value.etapa == "gravacao"


def test_limpeza_que_falha_informa_o_que_ficou(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raiz = tmp_path / "c"
    _publicar(raiz)
    _falhar(monkeypatch, "ponteiro")

    def rmtree_que_falha(caminho: Any, *_a: Any, **_k: Any) -> None:
        raise OSError(errno.EBUSY, "ocupado")

    monkeypatch.setattr(shutil, "rmtree", rmtree_que_falha)
    with pytest.raises(PublicacaoFalhou) as erro:
        _publicar(raiz, 6)
    assert erro.value.restos
    assert all(str(r) in str(erro.value) for r in erro.value.restos)
    assert "Não foi removido" in str(erro.value)
    monkeypatch.undo()
    # A sequência não é reaproveitada enquanto o resto existir, e o ATUAL segue o mesmo.
    assert versao_atual(raiz) == listar_versoes(raiz)[0]
    seguinte = _publicar(raiz, 6)
    assert seguinte.versao.startswith("000003-")


@pytest.mark.parametrize("etapa", ["manifesto", "promocao", "ponteiro"])
def test_leitor_durante_a_publicacao_so_ve_a_versao_completa_anterior(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, etapa: str
) -> None:
    raiz = tmp_path / "c"
    anterior = _publicar(raiz, 3)
    original = getattr(publicacao, f"_etapa_{etapa}")
    vistas: list[tuple[str, int]] = []

    def espiar(*args: Any, **kw: Any) -> Any:
        with abrir(raiz) as catalogo:
            vistas.append(
                (
                    catalogo.versao,
                    len(list(todas_as_paginas(catalogo.estabelecimentos))),
                )
            )
        return original(*args, **kw)

    monkeypatch.setattr(publicacao, f"_etapa_{etapa}", espiar)
    nova = _publicar(raiz, 5)
    assert vistas == [(anterior.versao, 3)]
    assert _cnpjs(raiz) and versao_atual(raiz) == nova.versao


def test_versao_sem_manifesto_no_disco_nunca_e_lida(tmp_path: Path) -> None:
    raiz = tmp_path / "c"
    anterior = _publicar(raiz)
    meio_gravada = raiz / "versoes" / "000002-0123456789abcdef"
    (meio_gravada / "estabelecimento").mkdir(parents=True)
    (meio_gravada / "estabelecimento" / "parte.parquet").write_bytes(b"PAR1 truncado")
    with abrir(raiz) as catalogo:
        assert catalogo.versao == anterior.versao


# ------------------------------------- AC4: mesma entrada, mesmo hash e respostas


def test_publicar_a_mesma_entrada_duas_vezes_nao_gera_versao_nova(
    tmp_path: Path,
) -> None:
    raiz = tmp_path / "c"
    primeira = _publicar(raiz)
    antes = arvore(raiz)
    segunda = _publicar(raiz)
    assert not segunda.gravou
    assert (
        segunda.versao == primeira.versao
        and segunda.entrada_sha256 == primeira.entrada_sha256
    )
    assert arvore(raiz) == antes and len(listar_versoes(raiz)) == 1


def test_mesma_entrada_em_dois_catalogos_tem_o_mesmo_hash_e_as_mesmas_respostas(
    tmp_path: Path,
) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    va = _publicar(a, 9)
    # Mesma entrada em outra ordem de linhas e de chaves.
    estabelecimentos = list(reversed(lote_estabelecimentos(9)))
    pontos = list(reversed(lote_pontos(9)))
    vb = _publicar(b, estabelecimentos=estabelecimentos, pontos_osm=pontos)
    assert va.entrada_sha256 == vb.entrada_sha256 and va.versao == vb.versao
    ma, mb = manifesto_de(a, va.versao), manifesto_de(b, vb.versao)
    assert ma == mb
    with abrir(a) as ca, abrir(b) as cb:
        respostas_a = (
            list(todas_as_paginas(ca.estabelecimentos)),
            list(todas_as_paginas(ca.estabelecimentos, cnae="4751201")),
            list(todas_as_paginas(ca.pontos_osm)),
        )
        respostas_b = (
            list(todas_as_paginas(cb.estabelecimentos)),
            list(todas_as_paginas(cb.estabelecimentos, cnae="4751201")),
            list(todas_as_paginas(cb.pontos_osm)),
        )
    assert respostas_a == respostas_b and respostas_a[0]


def test_entrada_diferente_ou_fonte_diferente_muda_o_hash(tmp_path: Path) -> None:
    base = _publicar(tmp_path / "a", 3)
    outra = _publicar(tmp_path / "b", 4)
    outra_fonte = _publicar(
        tmp_path / "c",
        3,
        fonte_pontos_osm=FONTE_OSM.__class__(
            **{**FONTE_OSM.__dict__, "versao_fonte": "2027-01"}
        ),
    )
    assert (
        len({base.entrada_sha256, outra.entrada_sha256, outra_fonte.entrada_sha256})
        == 3
    )


# ------------------------------------------------- tabela omitida herda a atual


def test_tabela_omitida_herda_os_arquivos_da_versao_atual(tmp_path: Path) -> None:
    raiz = tmp_path / "c"
    primeira = _publicar(raiz, 4)
    segunda = publicar(raiz, pontos_osm=lote_pontos(6), fonte_pontos_osm=FONTE_OSM)
    assert segunda.gravou and segunda.versao_anterior == primeira.versao
    m1, m2 = manifesto_de(raiz, primeira.versao), manifesto_de(raiz, segunda.versao)
    rfb1, rfb2 = m1["tabelas"]["estabelecimento"], m2["tabelas"]["estabelecimento"]
    assert rfb2["herdada_de"] == primeira.versao and rfb1["herdada_de"] is None
    assert rfb2["sha256_conteudo"] == rfb1["sha256_conteudo"]
    assert m2["tabelas"]["ponto_osm"]["linhas"] == 6
    assert m2["tabelas"]["ponto_osm"]["herdada_de"] is None
    assert {
        k: v for k, v in m2["arquivos"].items() if k.startswith("estabelecimento/")
    } == {k: v for k, v in m1["arquivos"].items() if k.startswith("estabelecimento/")}
    assert len(_cnpjs(raiz)) == 4


def test_primeira_publicacao_de_uma_tabela_deixa_a_outra_vazia(tmp_path: Path) -> None:
    raiz = tmp_path / "c"
    publicar(
        raiz,
        estabelecimentos=lote_estabelecimentos(2),
        fonte_estabelecimentos=FONTE_RFB,
    )
    tabelas = manifesto_de(raiz, versao_atual(raiz) or "")["tabelas"]
    assert tabelas["ponto_osm"]["linhas"] == 0
    vazia = tabelas["ponto_osm"]
    assert [vazia[k] for k in ("fonte", "versao_fonte", "licenca", "atribuicao")] == [
        None
    ] * 4
    with abrir(raiz) as catalogo:
        assert catalogo.pontos_osm().itens == ()
        assert len(catalogo.estabelecimentos().itens) == 2


def test_herdar_de_atual_corrompida_recusa_e_preserva_o_estado(tmp_path: Path) -> None:
    raiz = tmp_path / "c"
    primeira = _publicar(raiz)
    (raiz / "versoes" / primeira.versao / "MANIFESTO.json").unlink()
    antes = arvore(raiz)
    with pytest.raises(VersaoIncompleta):
        publicar(raiz, pontos_osm=lote_pontos(2), fonte_pontos_osm=FONTE_OSM)
    assert arvore(raiz) == antes and listar_versoes(raiz) == [primeira.versao]


def test_publicacao_completa_substitui_atual_corrompida_sem_apagar_nada(
    tmp_path: Path,
) -> None:
    raiz = tmp_path / "c"
    primeira = _publicar(raiz)
    (raiz / "versoes" / primeira.versao / "MANIFESTO.json").unlink()
    segunda = _publicar(raiz, 5)
    assert segunda.gravou and segunda.versao_anterior == primeira.versao
    assert (raiz / "versoes" / primeira.versao).is_dir()
    assert len(_cnpjs(raiz)) == 5
    with pytest.raises(ReversaoImpossivel):
        reverter(raiz)
    assert versao_atual(raiz) == segunda.versao


# ------------------------------------------- reconferência sob a trava (L-041)


def _competidor_antes_da_trava(
    monkeypatch: pytest.MonkeyPatch, raiz: Path, **competidor: Any
) -> list[Any]:
    """Faz outra publicação terminar depois da validação e antes da trava."""
    resultados: list[Any] = []
    original = publicacao.trava_publicacao
    pendente = [True]

    def trava(raiz_: Path) -> Any:
        if pendente[0]:
            pendente[0] = False
            resultados.append(publicar(raiz_, **competidor))
        return original(raiz_)

    monkeypatch.setattr(publicacao, "trava_publicacao", trava)
    return resultados


def test_mesma_entrada_publicada_por_outro_antes_da_trava_vira_noop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raiz = tmp_path / "c"
    _publicar(raiz, 3)
    novo = {
        "estabelecimentos": lote_estabelecimentos(5),
        "fonte_estabelecimentos": FONTE_RFB,
    }
    outro = _competidor_antes_da_trava(monkeypatch, raiz, **novo)
    nosso = publicar(raiz, **novo)
    assert outro[0].gravou and not nosso.gravou
    assert nosso.versao == outro[0].versao
    assert len(listar_versoes(raiz)) == 2


def test_entrada_diferente_publicada_por_outro_antes_da_trava_encadeia_a_sequencia(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raiz = tmp_path / "c"
    _publicar(raiz, 3)
    outro = _competidor_antes_da_trava(
        monkeypatch,
        raiz,
        estabelecimentos=lote_estabelecimentos(6),
        fonte_estabelecimentos=FONTE_RFB,
    )
    nosso = publicar(
        raiz,
        estabelecimentos=lote_estabelecimentos(7),
        fonte_estabelecimentos=FONTE_RFB,
    )
    assert nosso.gravou and nosso.versao.startswith("000003-")
    assert nosso.versao_anterior == outro[0].versao
    assert versao_atual(raiz) == nosso.versao


# ----------------------------------------------------------------- reverter


def test_reverter_volta_a_versao_anterior_e_a_consulta_devolve_o_resultado_dela(
    tmp_path: Path,
) -> None:
    raiz = tmp_path / "c"
    v1 = _publicar(raiz, 3)
    cnpjs_v1 = _cnpjs(raiz)
    v2 = _publicar(raiz, 6)
    assert len(_cnpjs(raiz)) == 6
    assert reverter(raiz) == v1.versao
    assert versao_atual(raiz) == v1.versao and _cnpjs(raiz) == cnpjs_v1
    with abrir(raiz) as catalogo:
        assert catalogo.versao == v1.versao
    assert (raiz / "versoes" / v2.versao).is_dir()
    with pytest.raises(ReversaoImpossivel) as erro:
        reverter(raiz)
    assert "anterior" in str(erro.value)
    v3 = _publicar(raiz, 8)
    assert v3.versao.startswith("000003-") and v3.versao_anterior == v1.versao
    assert reverter(raiz) == v1.versao


def test_reverter_pula_versao_anterior_corrompida(tmp_path: Path) -> None:
    raiz = tmp_path / "c"
    v1 = _publicar(raiz, 3)
    v2 = _publicar(raiz, 4)
    v3 = _publicar(raiz, 5)
    arquivo = next(
        (raiz / "versoes" / v2.versao / "estabelecimento").rglob("*.parquet")
    )
    arquivo.write_bytes(arquivo.read_bytes() + b"x")
    assert reverter(raiz) == v1.versao
    assert versao_atual(raiz) == v1.versao and v3.versao != v1.versao


def _adulterar_contagem(raiz: Path, versao: str) -> None:
    """Muda só a contagem declarada no manifesto: os SHA-256 dos arquivos continuam certos."""
    caminho = raiz / "versoes" / versao / "MANIFESTO.json"
    manifesto = json.loads(caminho.read_text(encoding="utf-8"))
    for tabela in manifesto["tabelas"].values():
        tabela["linhas"] += 1
    caminho.write_text(json.dumps(manifesto), encoding="utf-8")


def test_reverter_pula_versao_que_o_leitor_recusa_por_contagem_divergente(
    tmp_path: Path,
) -> None:
    raiz = tmp_path / "c"
    v1 = _publicar(raiz, 3)
    v2 = _publicar(raiz, 4)
    v3 = _publicar(raiz, 5)
    _adulterar_contagem(raiz, v2.versao)
    with pytest.raises(VersaoIncompleta):
        abrir(raiz, v2.versao)
    assert reverter(raiz) == v1.versao
    assert versao_atual(raiz) == v1.versao and v3.versao != v1.versao
    with abrir(raiz) as catalogo:
        assert catalogo.versao == v1.versao
    assert len(_cnpjs(raiz)) == 3


def test_reverter_sem_destino_que_o_leitor_aceite_recusa_e_mantem_a_vigente(
    tmp_path: Path,
) -> None:
    raiz = tmp_path / "c"
    v1 = _publicar(raiz, 3)
    v2 = _publicar(raiz, 4)
    _adulterar_contagem(raiz, v1.versao)
    antes = arvore(raiz)
    with pytest.raises(ReversaoImpossivel):
        reverter(raiz)
    assert versao_atual(raiz) == v2.versao and arvore(raiz) == antes
    assert len(_cnpjs(raiz)) == 4


def test_reverter_sem_catalogo_nao_cria_nada(tmp_path: Path) -> None:
    raiz = tmp_path / "ausente"
    with pytest.raises(SemVersaoAtual):
        reverter(raiz)
    assert not raiz.exists()


def test_reverter_confere_de_novo_sob_a_trava(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raiz = tmp_path / "c"
    _publicar(raiz, 3)
    _publicar(raiz, 4)
    original = publicacao.trava_publicacao

    def trava(raiz_: Path) -> Any:
        (raiz_ / "ATUAL").unlink()
        return original(raiz_)

    monkeypatch.setattr(publicacao, "trava_publicacao", trava)
    with pytest.raises(SemVersaoAtual):
        reverter(raiz)


def test_reverter_com_falha_no_ponteiro_preserva_o_atual(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raiz = tmp_path / "c"
    _publicar(raiz, 3)
    v2 = _publicar(raiz, 4)
    antes = arvore(raiz)
    _falhar(monkeypatch, "ponteiro")
    with pytest.raises(PublicacaoFalhou):
        reverter(raiz)
    assert versao_atual(raiz) == v2.versao and arvore(raiz) == antes


# -------------------------------------------------------------------- podar


def _cinco_versoes(raiz: Path) -> list[str]:
    return [_publicar(raiz, n).versao for n in range(2, 7)]


def test_podar_mantem_as_n_mais_recentes_a_atual_e_a_de_rollback(
    tmp_path: Path,
) -> None:
    raiz = tmp_path / "c"
    v1, v2, v3, v4, v5 = _cinco_versoes(raiz)
    resultado = podar(raiz, manter=2)
    assert resultado.removidas == (v1, v2, v3)
    assert listar_versoes(raiz) == [v4, v5]
    assert versao_atual(raiz) == v5
    assert reverter(raiz) == v4


def test_podar_nao_remove_atual_nem_anterior_mesmo_fora_das_n_recentes(
    tmp_path: Path,
) -> None:
    raiz = tmp_path / "c"
    v1, v2, v3, v4, _v5 = _cinco_versoes(raiz)
    publicacao_atual = reverter(raiz)  # ATUAL = v4
    assert publicacao_atual == v4
    reverter(raiz)  # v3
    resultado = podar(raiz, manter=1)
    assert versao_atual(raiz) == v3
    assert v3 in listar_versoes(raiz) and v2 in listar_versoes(raiz)
    assert v1 in resultado.removidas and v4 in resultado.removidas
    assert v1 not in listar_versoes(raiz)


def test_podar_ignora_o_que_nao_e_versao_e_remove_orfa_sem_manifesto(
    tmp_path: Path,
) -> None:
    raiz = tmp_path / "c"
    v1, _v2, v3 = (_publicar(raiz, n).versao for n in (2, 3, 4))
    (raiz / "alheio.txt").write_text("de terceiros", encoding="utf-8")
    (raiz / "versoes" / "rascunho").mkdir()
    (raiz / "versoes" / "leia-me.txt").write_text("de terceiros", encoding="utf-8")
    orfa = raiz / "versoes" / "000009-0123456789abcdef"
    orfa.mkdir()
    (orfa / "parte.parquet").write_bytes(b"incompleta")
    resultado = podar(raiz, manter=1)
    assert orfa.name in resultado.removidas and not orfa.exists()
    assert v1 in resultado.removidas
    assert (raiz / "alheio.txt").read_text(encoding="utf-8") == "de terceiros"
    assert (raiz / "versoes" / "rascunho").is_dir()
    assert (raiz / "versoes" / "leia-me.txt").is_file()
    assert listar_versoes(raiz)[-1] == v3


def test_podar_preserva_versao_em_uso_por_leitor_aberto(tmp_path: Path) -> None:
    raiz = tmp_path / "c"
    v1, *_resto = _cinco_versoes(raiz)
    with abrir(raiz, versao=v1) as leitor:
        resultado = podar(raiz, manter=1)
        assert v1 in resultado.em_uso and v1 not in resultado.removidas
        assert (raiz / "versoes" / v1).is_dir()
        assert leitor.estabelecimentos().itens
    final = podar(raiz, manter=1)
    assert v1 in final.removidas and not (raiz / "versoes" / v1).exists()
    assert not (raiz / "uso" / f"{v1}.lock").exists()


def test_podar_informa_a_remocao_que_falhou(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raiz = tmp_path / "c"
    v1, *_ = _cinco_versoes(raiz)

    def rmtree_que_falha(caminho: Any, *_a: Any, **_k: Any) -> None:
        raise OSError(errno.EBUSY, "ocupado")

    monkeypatch.setattr(shutil, "rmtree", rmtree_que_falha)
    resultado = podar(raiz, manter=1)
    assert v1 in resultado.falhas and v1 not in resultado.removidas
    assert (raiz / "versoes" / v1).is_dir()


@pytest.mark.parametrize("manter", [0, -1, "2", True, 1.5])
def test_podar_recusa_quantidade_invalida_sem_apagar(
    tmp_path: Path, manter: Any
) -> None:
    raiz = tmp_path / "c"
    _cinco_versoes(raiz)
    antes = arvore(raiz)
    with pytest.raises(ParametroInvalido):
        podar(raiz, manter=manter)
    assert arvore(raiz) == antes


def test_podar_sem_atual_recusa_e_nao_cria_nada(tmp_path: Path) -> None:
    raiz = tmp_path / "ausente"
    with pytest.raises(SemVersaoAtual):
        podar(raiz, manter=2)
    assert not raiz.exists()


def test_podar_confere_de_novo_sob_a_trava(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raiz = tmp_path / "c"
    _cinco_versoes(raiz)
    original = publicacao.trava_publicacao

    def trava(raiz_: Path) -> Any:
        (raiz_ / "ATUAL").unlink()
        return original(raiz_)

    monkeypatch.setattr(publicacao, "trava_publicacao", trava)
    with pytest.raises(SemVersaoAtual):
        podar(raiz, manter=1)
    assert len(listar_versoes(raiz)) == 5


def test_podar_nunca_roda_sozinha(tmp_path: Path) -> None:
    raiz = tmp_path / "c"
    _cinco_versoes(raiz)
    assert len(listar_versoes(raiz)) == 5


# ------------------------------------------------------- pastas de terceiros


def test_publicar_e_reverter_preservam_arquivos_de_terceiros_na_raiz(
    tmp_path: Path,
) -> None:
    raiz = tmp_path / "c"
    raiz.mkdir()
    (raiz / "alheio.txt").write_text("de terceiros", encoding="utf-8")
    (raiz / "versoes").mkdir()
    (raiz / "versoes" / "rascunho").mkdir()
    (raiz / "staging").mkdir()
    (raiz / "staging" / "de-outro-processo").mkdir()
    _publicar(raiz, 3)
    _publicar(raiz, 4)
    reverter(raiz)
    assert (raiz / "alheio.txt").read_text(encoding="utf-8") == "de terceiros"
    assert (raiz / "versoes" / "rascunho").is_dir()
    assert (raiz / "staging" / "de-outro-processo").is_dir()


def test_ponteiro_com_nome_invalido_e_recusado(tmp_path: Path) -> None:
    raiz = tmp_path / "c"
    _publicar(raiz)
    (raiz / "ATUAL").write_text("../fora\n", encoding="utf-8")
    with pytest.raises(VersaoIncompleta):
        versao_atual(raiz)
    with pytest.raises(VersaoIncompleta):
        publicar(raiz, pontos_osm=lote_pontos(2), fonte_pontos_osm=FONTE_OSM)


def test_listar_versoes_de_pasta_inexistente_e_vazio(tmp_path: Path) -> None:
    assert listar_versoes(tmp_path / "nada") == []
    assert versao_atual(tmp_path / "nada") is None


# ------------------------------------------------------------ plataforma


def test_sem_fcntl_a_publicacao_recusa_antes_de_gravar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(armazenamento, "fcntl", None)
    raiz = tmp_path / "c"
    with pytest.raises(CatalogoIndisponivel):
        _publicar(raiz)
    assert not raiz.exists()


def test_estabelecimento_helper_gera_cnpj_unico() -> None:
    assert len({estabelecimento(n)["cnpj"] for n in range(200)}) == 200


def test_manifesto_e_json_canonico(tmp_path: Path) -> None:
    raiz = tmp_path / "c"
    versao = _publicar(raiz).versao
    texto = (raiz / "versoes" / versao / "MANIFESTO.json").read_text(encoding="utf-8")
    assert (
        texto
        == json.dumps(json.loads(texto), indent=2, sort_keys=True, ensure_ascii=False)
        + "\n"
    )


# ------------------------------------------------- ramos de erro da publicação


def test_erro_inesperado_numa_etapa_limpa_o_que_foi_criado_e_propaga(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raiz = tmp_path / "c"
    anterior = _publicar(raiz)
    antes = arvore(raiz)

    def defeito(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("defeito simulado")

    monkeypatch.setattr(publicacao, "_etapa_promocao", defeito)
    with pytest.raises(RuntimeError, match="defeito simulado"):
        _publicar(raiz, 6)
    assert arvore(raiz) == antes and versao_atual(raiz) == anterior.versao
    assert not list((raiz / "staging").iterdir())


def test_contagem_gravada_diferente_da_entrada_falha_na_etapa_do_manifesto(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raiz = tmp_path / "c"
    anterior = _publicar(raiz)
    monkeypatch.setattr(publicacao, "_contar", lambda *_a: -1)
    with pytest.raises(PublicacaoFalhou) as erro:
        _publicar(raiz, 6)
    assert erro.value.etapa == "manifesto" and "contagem" in str(erro.value)
    assert versao_atual(raiz) == anterior.versao


def test_destino_ja_existente_falha_na_promocao_e_nao_apaga_o_alheio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raiz = tmp_path / "c"
    anterior = _publicar(raiz)
    original = publicacao._etapa_promocao
    alheio: list[Path] = []

    def com_destino_ocupado(ctx: Any) -> None:
        pasta = raiz / "versoes" / ctx.versao
        pasta.mkdir()
        (pasta / "de-outro.txt").write_text("de terceiros", encoding="utf-8")
        alheio.append(pasta)
        original(ctx)

    monkeypatch.setattr(publicacao, "_etapa_promocao", com_destino_ocupado)
    with pytest.raises(PublicacaoFalhou) as erro:
        _publicar(raiz, 6)
    assert erro.value.etapa == "promocao" and "já existe" in str(erro.value)
    assert (alheio[0] / "de-outro.txt").read_text(encoding="utf-8") == "de terceiros"
    assert versao_atual(raiz) == anterior.versao
    assert not list((raiz / "staging").iterdir())


def test_raiz_que_e_um_arquivo_falha_na_etapa_staging_sem_mexer_nele(
    tmp_path: Path,
) -> None:
    raiz = tmp_path / "arquivo"
    raiz.write_text("conteúdo de terceiros", encoding="utf-8")
    with pytest.raises(PublicacaoFalhou) as erro:
        _publicar(raiz)
    assert erro.value.etapa == "staging"
    assert raiz.read_text(encoding="utf-8") == "conteúdo de terceiros"


def test_cnaes_secundarios_ausentes_viram_lista_vazia(tmp_path: Path) -> None:
    raiz = tmp_path / "c"
    registro = estabelecimento(1)
    del registro["cnaes_secundarios"]
    publicar(raiz, estabelecimentos=[registro], fonte_estabelecimentos=FONTE_RFB)
    with abrir(raiz) as catalogo:
        assert catalogo.estabelecimentos().itens[0].cnaes_secundarios == ()


def test_importacao_do_fcntl_ausente_devolve_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import builtins

    original = builtins.__import__

    def sem_fcntl(nome: str, *args: Any, **kw: Any) -> Any:
        if nome == "fcntl":
            raise ImportError("sem fcntl")
        return original(nome, *args, **kw)

    monkeypatch.setattr(builtins, "__import__", sem_fcntl)
    assert armazenamento.importar_fcntl() is None
    monkeypatch.undo()
    assert armazenamento.importar_fcntl() is not None


def test_poda_sem_como_saber_se_ha_leitor_nao_apaga(tmp_path: Path) -> None:
    raiz = tmp_path / "c"
    v1, *_ = _cinco_versoes(raiz)
    (raiz / "uso").write_text("arquivo no lugar da pasta", encoding="utf-8")
    resultado = podar(raiz, manter=1)
    assert v1 in resultado.em_uso and not resultado.removidas
    assert (raiz / "versoes" / v1).is_dir()


def test_sem_fcntl_reverter_e_podar_recusam_sem_alterar_nada(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raiz = tmp_path / "c"
    _cinco_versoes(raiz)
    antes = arvore(raiz)
    monkeypatch.setattr(armazenamento, "fcntl", None)
    with pytest.raises(CatalogoIndisponivel):
        reverter(raiz)
    with pytest.raises(CatalogoIndisponivel):
        podar(raiz, manter=1)
    monkeypatch.undo()
    assert arvore(raiz) == antes
