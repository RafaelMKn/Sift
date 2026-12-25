"""O candidato aprovado vira uma unidade ou uma empresa sem raiz, uma vez só (#355)."""

import hashlib
import json
import logging
from typing import Any

import pytest
from alvo_sintetico import (
    CODIGO,
    CPF_SINTETICO,
    MUNICIPIO,
    OUTRO_CODIGO,
    OUTRO_MUNICIPIO,
    WS_A,
    WS_B,
    Contagem,
    candidato_osm,
    candidato_rfb,
    cnpj_de,
    contar,
    leitura,
    linha,
    resolver_em,
)

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.discovery import (
    Candidato,
    FonteNaoAutorizada,
    Origem,
    ResolvedorDeEmpresas,
)
from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.erros import ConflitoDeIdentidade, ExecucaoInvalida, ReferenciaInexistente
from raio_x.execucao.alvo import (
    IdentidadeDoAlvo,
    MotivoDaIdentidade,
    OrigemDaIdentidade,
    SituacaoDoAlvo,
)
from raio_x.execucao.cadastro import CadastroIndisponivel
from raio_x.mascara_cpf import CPF_MASCARA
from raio_x.site.extracao import extrair

NADA = Contagem(0, 0, 0)


def _id(*partes: str) -> str:
    return "emp-" + hashlib.sha256(json.dumps(list(partes)).encode()).hexdigest()


def _nomes(arm: ArmazenamentoSqlite, alvo: Alvo | None) -> list[str]:
    assert alvo is not None
    return [a.nome for a in ServicoEmpresas(arm.empresas).aliases_do_alvo(WS_A, alvo)]


def _company(arm: ArmazenamentoSqlite, company_id: str | None) -> Any:
    assert company_id is not None
    return ServicoEmpresas(arm.empresas).obter_company(WS_A, company_id)


# ------------------------------------------------------------------ com CNPJ
def test_com_cnpj_o_alvo_e_a_unidade_e_a_empresa_tem_id_derivado(arm) -> None:
    achado = resolver_em(arm, candidato_rfb(1))

    assert achado.situacao is SituacaoDoAlvo.RESOLVIDO
    assert achado.identidade is IdentidadeDoAlvo.CONHECIDA
    assert achado.motivo is None
    assert achado.origem is OrigemDaIdentidade.CANDIDATO
    assert achado.cnpj == cnpj_de(1)
    assert achado.company_id == _id(WS_A, cnpj_de(1)[:8])
    assert achado.alvo is not None and achado.alvo.tipo == "establishment"
    unidade = ServicoEmpresas(arm.empresas).obter_estabelecimento(WS_A, achado.alvo.id)
    assert unidade is not None
    assert (unidade.company_id, unidade.cnpj_completo) == (
        achado.company_id,
        cnpj_de(1),
    )
    assert _company(arm, achado.company_id).cnpj_raiz == cnpj_de(1)[:8]
    assert _nomes(arm, achado.alvo) == ["Loja Sintética 0001-1"]


def test_mesmo_cnpj_duas_vezes_da_uma_empresa_e_uma_unidade(arm) -> None:
    primeiro = resolver_em(arm, candidato_rfb(1))
    assert resolver_em(arm, candidato_rfb(1)) == primeiro
    assert contar(arm) == Contagem(1, 1, 1)


def test_duas_filiais_de_nomes_diferentes_dao_uma_empresa_e_duas_unidades(arm) -> None:
    matriz = resolver_em(arm, candidato_rfb(1, 1))
    filial = resolver_em(arm, candidato_rfb(1, 2))

    assert matriz.company_id == filial.company_id
    assert matriz.alvo != filial.alvo
    assert contar(arm) == Contagem(1, 2, 2)
    # A empresa fica com o nome da primeira; o da outra é apelido da própria unidade.
    assert _company(arm, matriz.company_id).nome == "Loja Sintética 0001-1"
    assert _nomes(arm, filial.alvo) == ["Loja Sintética 0001-2"]


def test_empresa_que_ja_existe_na_raiz_e_usada_sem_mudar_o_nome(arm) -> None:
    servico = ServicoEmpresas(arm.empresas)
    servico.registrar_company(
        WS_A, "Nome Antigo", cnpj_raiz=cnpj_de(1)[:8], company_id="manual"
    )
    achado = resolver_em(arm, candidato_rfb(1, 2))
    assert achado.company_id == "manual"
    assert _company(arm, "manual").nome == "Nome Antigo"
    assert contar(arm) == Contagem(1, 1, 1)


def _duas_empresas_na_raiz(arm: ArmazenamentoSqlite) -> ServicoEmpresas:
    servico = ServicoEmpresas(arm.empresas)
    for cid in ("empresa-1", "empresa-2"):
        servico.registrar_company(WS_A, cid, cnpj_raiz=cnpj_de(1)[:8], company_id=cid)
    return servico


def test_duas_empresas_possiveis_e_ambiguo_e_nada_e_gravado(arm) -> None:
    _duas_empresas_na_raiz(arm)
    antes = contar(arm)
    achado = resolver_em(arm, candidato_rfb(1))

    assert achado.situacao is SituacaoDoAlvo.AMBIGUO
    assert (achado.alvo, achado.company_id) == (None, None)
    assert achado.identidade is IdentidadeDoAlvo.DESCONHECIDA
    assert achado.motivo is MotivoDaIdentidade.VARIAS_EMPRESAS
    assert achado.origem is None
    assert contar(arm) == antes == Contagem(2, 0, 0)


def test_unidade_ja_registrada_decide_entre_duas_empresas_da_mesma_raiz(arm) -> None:
    unidade = _duas_empresas_na_raiz(arm).registrar_estabelecimento(
        WS_A, "empresa-2", cnpj_completo=cnpj_de(1)
    )
    achado = resolver_em(arm, candidato_rfb(1))
    assert achado.company_id == "empresa-2"
    assert achado.alvo == Alvo("establishment", unidade.entidade.establishment_id)
    assert contar(arm) == Contagem(2, 1, 1)


def test_candidato_com_cnpj_ignora_o_que_o_site_mostra(arm) -> None:
    achado = resolver_em(arm, candidato_rfb(1), cnpjs_do_site=[cnpj_de(2)])
    assert achado.cnpj == cnpj_de(1)


# ------------------------------------------------------------------ sem CNPJ
@pytest.mark.parametrize("primeiro", ["rfb", "osm"])
def test_a_mesma_empresa_vinda_de_duas_fontes_e_um_alvo_so(arm, primeiro) -> None:
    def do_osm() -> Any:
        return resolver_em(
            arm,
            candidato_osm(1),
            cnpjs_do_site=[cnpj_de(1)],
            ler_cadastro=leitura(linha(1)),
        )

    def da_rfb() -> Any:
        return resolver_em(arm, candidato_rfb(1))

    ordem = (da_rfb, do_osm) if primeiro == "rfb" else (do_osm, da_rfb)
    um, outro = (f() for f in ordem)

    assert (um.alvo, um.company_id) == (outro.alvo, outro.company_id)
    assert um.identidade is outro.identidade is IdentidadeDoAlvo.CONHECIDA
    # O alvo é o mesmo, mas cada resultado diz de onde veio a identidade.
    assert {um.origem, outro.origem} == set(OrigemDaIdentidade)
    assert contar(arm) == Contagem(1, 1, 2)
    assert sorted(_nomes(arm, um.alvo)) == [
        "Loja Sintética 0001-1",
        "Ponto Sintético 0001",
    ]


@pytest.mark.parametrize(
    ("local", "confere"),
    [
        ({}, True),
        ({"municipio_nome": MUNICIPIO.upper().replace("Í", "I")}, True),
        ({"municipio_codigo": CODIGO}, True),
        ({"municipio_codigo": CODIGO, "municipio_nome": None, "uf": None}, True),
        ({"municipio_nome": OUTRO_MUNICIPIO}, False),
        ({"municipio_codigo": OUTRO_CODIGO}, False),
        ({"uf": "SP"}, False),
        ({"uf": "SP", "municipio_codigo": CODIGO}, False),
    ],
    ids=[
        "nome_igual",
        "sem_acento_e_caixa",
        "codigo_e_nome",
        "so_codigo",
        "outro_nome",
        "outro_codigo_com_o_mesmo_nome",
        "mesmo_nome_em_outra_uf",
        "mesmo_codigo_em_outra_uf",
    ],
)
def test_so_o_mesmo_municipio_confirma_o_cnpj_do_site(arm, local, confere) -> None:
    achado = resolver_em(
        arm,
        candidato_osm(1, **local),
        cnpjs_do_site=[cnpj_de(1)],
        ler_cadastro=leitura(linha(1)),
    )
    assert achado.situacao is SituacaoDoAlvo.RESOLVIDO
    assert achado.alvo is not None
    if confere:
        assert achado.identidade is IdentidadeDoAlvo.CONHECIDA
        assert achado.alvo.tipo == "establishment"
        return
    assert achado.identidade is IdentidadeDoAlvo.DESCONHECIDA
    assert achado.motivo is MotivoDaIdentidade.MUNICIPIO_DIFERENTE
    assert achado.alvo == Alvo("company", str(achado.company_id))
    assert achado.cnpj is None
    assert contar(arm) == Contagem(1, 0, 1)


@pytest.mark.parametrize(
    "local",
    [{"municipio_nome": None}, {"uf": None}],
    ids=["sem_municipio", "nome_sem_uf"],
)
def test_sem_municipio_para_comparar_a_identidade_fica_desconhecida(arm, local) -> None:
    achado = resolver_em(
        arm,
        candidato_osm(1, **local),
        cnpjs_do_site=[cnpj_de(1)],
        ler_cadastro=leitura(linha(1)),
    )
    assert achado.identidade is IdentidadeDoAlvo.DESCONHECIDA
    assert achado.motivo is MotivoDaIdentidade.MUNICIPIO_AUSENTE


CNPJ_COM_DV_ERRADO = cnpj_de(1)[:-1] + str((int(cnpj_de(1)[-1]) + 1) % 10)


@pytest.mark.parametrize(
    ("cnpjs", "motivo"),
    [
        ([], MotivoDaIdentidade.SEM_CNPJ_NO_SITE),
        ([CNPJ_COM_DV_ERRADO, "", "texto"], MotivoDaIdentidade.SEM_CNPJ_NO_SITE),
        ([cnpj_de(1), cnpj_de(2)], MotivoDaIdentidade.VARIOS_CNPJS_NO_SITE),
        ([cnpj_de(1, 1), cnpj_de(1, 2)], MotivoDaIdentidade.VARIOS_CNPJS_NO_SITE),
        ([cnpj_de(3)], MotivoDaIdentidade.FORA_DO_CADASTRO),
    ],
    ids=["nenhum", "so_invalidos", "dois", "duas_filiais", "fora_do_cadastro"],
)
def test_sem_um_cnpj_confirmado_o_alvo_e_uma_empresa_sem_raiz(
    arm, cnpjs, motivo
) -> None:
    ler = leitura(linha(1), linha(1, 2), linha(2))
    achado = resolver_em(arm, candidato_osm(1), cnpjs_do_site=cnpjs, ler_cadastro=ler)
    assert achado.situacao is SituacaoDoAlvo.RESOLVIDO
    assert achado.identidade is IdentidadeDoAlvo.DESCONHECIDA
    assert (achado.motivo, achado.origem) == (motivo, None)
    assert achado.company_id == _id(WS_A, "osm", "node:5001")
    assert achado.alvo == Alvo("company", str(achado.company_id))
    assert _company(arm, achado.company_id).cnpj_raiz is None
    assert contar(arm) == Contagem(1, 0, 1)


@pytest.mark.parametrize("mesma_cidade", [True, False], ids=["mesma", "outra"])
def test_site_com_erro_de_html_e_um_cnpj_valido_resolve_pelo_municipio(
    arm, mesma_cidade
) -> None:
    c = cnpj_de(1)
    pontuado = f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}"
    html = f"<html><body><p><b>Loja<i></b></i> CNPJ {pontuado}</div></body></html>"
    dados = extrair("https://example.com/", html)
    # O erro de HTML apaga esta marca; por isso ela não é exigida.
    assert dados.identidade_completa is False
    achado = resolver_em(
        arm,
        candidato_osm(1, municipio_nome=MUNICIPIO if mesma_cidade else OUTRO_MUNICIPIO),
        cnpjs_do_site=[campo.valor for campo in dados.cnpjs],
        ler_cadastro=leitura(linha(1)),
    )
    if mesma_cidade:
        assert achado.identidade is IdentidadeDoAlvo.CONHECIDA
        assert achado.origem is OrigemDaIdentidade.SITE
        assert achado.origem == "site"
        assert achado.cnpj == c
    else:
        assert achado.identidade is IdentidadeDoAlvo.DESCONHECIDA
        assert achado.motivo is MotivoDaIdentidade.MUNICIPIO_DIFERENTE
        assert achado.origem is None


def test_o_mesmo_cnpj_repetido_ou_ao_lado_de_um_invalido_e_um_so(arm) -> None:
    c = cnpj_de(1)
    pontuado = f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}"
    achado = resolver_em(
        arm,
        candidato_osm(1),
        cnpjs_do_site=[c, pontuado, CNPJ_COM_DV_ERRADO],
        ler_cadastro=leitura(linha(1)),
    )
    assert achado.cnpj == c


def test_empresa_sem_raiz_repetida_e_a_mesma_ainda_que_o_nome_mude(arm) -> None:
    primeiro = resolver_em(arm, candidato_osm(1))
    segundo = resolver_em(arm, candidato_osm(1, nome="Outro Nome"))
    outra = resolver_em(arm, candidato_osm(2))
    assert primeiro == segundo
    assert outra.company_id != primeiro.company_id
    assert _company(arm, primeiro.company_id).nome == "Ponto Sintético 0001"
    assert _nomes(arm, primeiro.alvo) == ["Ponto Sintético 0001", "Outro Nome"]


def test_cnpj_do_site_confirmado_mas_com_duas_empresas_e_ambiguo(arm) -> None:
    _duas_empresas_na_raiz(arm)
    achado = resolver_em(
        arm,
        candidato_osm(1),
        cnpjs_do_site=[cnpj_de(1)],
        ler_cadastro=leitura(linha(1)),
    )
    assert achado.situacao is SituacaoDoAlvo.AMBIGUO
    assert contar(arm) == Contagem(2, 0, 0)


# ------------------------------------------------------------------ nome
@pytest.mark.parametrize("sem_cnpj", [False, True], ids=["unidade", "sem_raiz"])
def test_cpf_no_nome_e_mascarado_na_empresa_e_no_apelido(arm, sem_cnpj) -> None:
    criar = candidato_osm if sem_cnpj else candidato_rfb
    achado = resolver_em(arm, criar(1, nome=f"Pessoa Sintética {CPF_SINTETICO}"))
    esperado = f"Pessoa Sintética {CPF_MASCARA}"
    assert _company(arm, achado.company_id).nome == esperado
    assert _nomes(arm, achado.alvo) == [esperado]


@pytest.mark.parametrize(
    ("sobre", "esperado"),
    [
        ({"dominio": "example.com"}, "example.com"),
        ({}, "osm:node:5001"),
        # Acento solto: nada sobra depois de normalizar, então não serve de nome.
        ({"nome": "\u0301"}, "osm:node:5001"),
    ],
    ids=["dominio", "chave", "acento_solto"],
)
def test_sem_nome_a_empresa_usa_o_dominio_ou_a_chave_e_nao_ganha_apelido(
    arm, sobre, esperado
) -> None:
    achado = resolver_em(arm, candidato_osm(1, **{"nome": None, **sobre}))
    assert _company(arm, achado.company_id).nome == esperado
    assert contar(arm) == Contagem(1, 0, 0)


def test_sem_nome_e_com_cnpj_confirmado_usa_a_razao_social_mascarada(arm) -> None:
    do_titular = linha(1, nome_empresarial=f"Titular Sintético {CPF_SINTETICO}")
    achado = resolver_em(
        arm,
        candidato_osm(1, nome=None),
        cnpjs_do_site=[cnpj_de(1)],
        ler_cadastro=leitura(do_titular),
    )
    nome = _company(arm, achado.company_id).nome
    assert nome == f"Titular Sintético {CPF_MASCARA}"


# ------------------------------------------------------------------ limites
def test_dois_workspaces_nao_dividem_empresa_nem_unidade(arm) -> None:
    em_a = resolver_em(arm, candidato_rfb(1))
    em_b = resolver_em(arm, candidato_rfb(1), ws=WS_B)
    assert em_a.company_id != em_b.company_id
    assert contar(arm, WS_A) == contar(arm, WS_B) == Contagem(1, 1, 1)


@pytest.mark.parametrize("estado_em_a", ["vazio", "com_empresa"])
def test_resolvedor_de_outro_workspace_e_recusado_sem_gravar(arm, estado_em_a) -> None:
    servico = ServicoEmpresas(arm.empresas)
    resolvedor = ResolvedorDeEmpresas(arm.empresas, WS_B)
    if estado_em_a == "vazio":
        # O outro Workspace conhece a empresa; este, não.
        servico.registrar_company(WS_B, "Outra", cnpj_raiz=cnpj_de(1)[:8])
    else:
        # Este conhece a empresa, e o resolvedor trocado diz que ela é nova.
        servico.registrar_company(WS_A, "Desta", cnpj_raiz=cnpj_de(1)[:8])
    antes = contar(arm)
    with pytest.raises(ExecucaoInvalida, match="Workspace"):
        resolver_em(arm, candidato_rfb(1), resolvedor=resolvedor)
    assert contar(arm) == antes


def test_issue_355_ids_locais_iguais_preservam_a_ambiguidade(arm) -> None:
    servico = _duas_empresas_na_raiz(arm)
    servico.registrar_company(
        WS_B, "Outra", cnpj_raiz=cnpj_de(1)[:8], company_id="empresa-1"
    )
    candidato = candidato_rfb(1)
    assert resolver_em(arm, candidato).situacao is SituacaoDoAlvo.AMBIGUO
    outro = ResolvedorDeEmpresas(arm.empresas, WS_B)
    with pytest.raises(ExecucaoInvalida, match="Workspace"):
        resolver_em(arm, candidato, resolvedor=outro)
    assert contar(arm, WS_A) == Contagem(2, 0, 0)
    assert contar(arm, WS_B) == Contagem(1, 0, 0)


def test_raiz_ja_cadastrada_recusa_decisao_de_empresa_nova(arm, tmp_path) -> None:
    ServicoEmpresas(arm.empresas).registrar_company(
        WS_A, "Desta", cnpj_raiz=cnpj_de(1)[:8], company_id="manual"
    )
    desatualizado = ArmazenamentoSqlite.abrir(tmp_path / "anterior")
    try:
        resolvedor = ResolvedorDeEmpresas(desatualizado.empresas, WS_A)
        with pytest.raises(ConflitoDeIdentidade, match="raiz"):
            resolver_em(arm, candidato_rfb(1), resolvedor=resolvedor)
    finally:
        desatualizado.fechar()
    assert contar(arm) == Contagem(1, 0, 0)


@pytest.mark.parametrize("onde", ["fonte", "origens"])
def test_candidato_da_brasilapi_e_recusado_antes_de_gravar(arm, onde) -> None:
    candidato = (
        candidato_rfb(1, fonte="brasilapi_cnpj")
        if onde == "fonte"
        else candidato_rfb(
            1, origens=(Origem("brasilapi_cnpj", "1"), Origem("rfb", "1"))
        )
    )
    with pytest.raises(FonteNaoAutorizada):
        resolver_em(arm, candidato)
    assert contar(arm) == NADA


def test_falha_no_meio_desfaz_a_empresa_e_a_unidade(arm) -> None:
    class SemApelido(ServicoEmpresas):
        def registrar_alias(self, *args: Any, **kwargs: Any) -> Any:
            raise ReferenciaInexistente("falha sintética")

    with pytest.raises(ReferenciaInexistente):
        resolver_em(arm, candidato_rfb(1), empresas=SemApelido(arm.empresas))
    assert contar(arm) == NADA


def test_a_leitura_do_cadastro_acontece_fora_da_transacao(arm) -> None:
    abertas: list[bool] = []
    ler = leitura(linha(1))

    def espia(cnpj: str) -> Any:
        abertas.append(arm.tx.in_transaction)
        return ler(cnpj)

    resolver_em(arm, candidato_osm(1), cnpjs_do_site=[cnpj_de(1)], ler_cadastro=espia)
    assert abertas == [False]


@pytest.mark.parametrize(
    "valor", [cnpj_de(1), None, 7], ids=["texto", "nada", "numero"]
)
def test_cnpjs_do_site_que_nao_sao_uma_lista_sao_recusados(arm, valor) -> None:
    with pytest.raises(ExecucaoInvalida) as erro:
        resolver_em(arm, candidato_osm(1), cnpjs_do_site=valor)
    assert cnpj_de(1) not in str(erro.value)
    assert contar(arm) == NADA


def test_entrada_que_nao_e_candidato_e_recusada_sem_ser_repetida(arm) -> None:
    with pytest.raises(ExecucaoInvalida) as erro:
        resolver_em(arm, {"cnpj": cnpj_de(1)})  # type: ignore[arg-type]
    assert cnpj_de(1) not in str(erro.value)


# ------------------------------------------------------------------ privacidade
def _candidatos() -> list[Candidato]:
    return [candidato_rfb(1), candidato_osm(2)]


def test_nenhum_repr_ou_log_tem_cnpj_ou_nome(arm, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    textos = [
        repr(resolver_em(arm, c)) + str(resolver_em(arm, c)) for c in _candidatos()
    ]
    saida = " ".join([*textos, caplog.text])
    for proibido in (cnpj_de(1), cnpj_de(1)[:8], "Sintétic", "node:5002"):
        assert proibido not in saida


def test_falha_da_leitura_do_cadastro_sai_sem_o_texto_original(arm, caplog) -> None:
    def quebra(cnpj: str) -> Any:
        raise OSError(f"não li {cnpj}")

    caplog.set_level(logging.DEBUG)
    with pytest.raises(CadastroIndisponivel) as erro:
        resolver_em(
            arm, candidato_osm(1), cnpjs_do_site=[cnpj_de(1)], ler_cadastro=quebra
        )
    assert cnpj_de(1) not in str(erro.value)
    assert erro.value.__cause__ is None and erro.value.__context__ is None
    assert cnpj_de(1) not in caplog.text
    assert [getattr(r, "tipo_erro", None) for r in caplog.records] == ["OSError"]
    assert contar(arm) == NADA


def test_leitura_que_devolve_outro_cnpj_e_recusada(arm) -> None:
    trocada = leitura(linha(1))
    with pytest.raises(ExecucaoInvalida) as erro:
        resolver_em(
            arm,
            candidato_osm(1),
            cnpjs_do_site=[cnpj_de(2)],
            ler_cadastro=lambda _cnpj: trocada(cnpj_de(1)),
        )
    assert cnpj_de(1) not in str(erro.value) and cnpj_de(2) not in str(erro.value)
    assert contar(arm) == NADA
