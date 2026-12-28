"""Tipos, erros e porta da investigação (#350): validação, formato do monitor e fronteiras."""

import ast
import inspect
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from site_conector import CNPJ

from raio_x.erros import ErroSift
from raio_x.execucao import investigacao_modelo as modelo
from raio_x.execucao.investigacao_modelo import (
    MAIOR_LIMITE,
    NATUREZA_POR_CODIGO,
    Aguardando,
    CandidatoDaInvestigacao,
    ErroInvestigacao,
    InicioDaInvestigacao,
    Investigacao,
    MetaDaInvestigacao,
    NaturezaDaParada,
    OrcamentoDaInvestigacao,
    OrcamentoInvalido,
    PaginaDeInvestigacoes,
    ParadaDaInvestigacao,
    PortaInvestigacao,
    SiteInformado,
    SiteInvalido,
    UsoDaDimensao,
    UsoDoOrcamento,
)
from raio_x.orquestracao import CodigoDeParada

CODIGOS = {
    "investigacao_inexistente",
    "conflito_atualizacao",
    "prospeccao_nao_selecionada",
    "orcamento_ja_confirmado",
    "orcamento_invalido",
    "site_invalido",
    "candidato_nao_selecionado",
    "investigacao_ja_iniciada",
    "investigacao_indisponivel",
    "contato_apagado",
}


# --------------------------------------------------------------------------- orçamento
@pytest.mark.parametrize(
    "limites",
    [(1, 1, 0), (24, 31457280, 0), (MAIOR_LIMITE, MAIOR_LIMITE, MAIOR_LIMITE)],
)
def test_orcamento_valido(limites: tuple[int, int, int]) -> None:
    acoes, bytes_, tokens = limites
    assert OrcamentoDaInvestigacao(*limites).como_dict() == {
        "acoes": acoes,
        "bytes": bytes_,
        "tokens": tokens,
    }


@pytest.mark.parametrize(
    "limites",
    [
        (0, 1, 0),
        (1, 0, 0),
        (1, 1, -1),
        (True, 1, 0),
        (1, 1.0, 0),
        (1, 1, None),
        ("8", 1, 0),
        (MAIOR_LIMITE + 1, 1, 0),
        (1, 1, MAIOR_LIMITE + 1),
    ],
)
def test_orcamento_invalido_e_recusado(limites: tuple[Any, Any, Any]) -> None:
    with pytest.raises(OrcamentoInvalido):
        OrcamentoDaInvestigacao(*limites)


# -------------------------------------------------------------------------------- site
def test_site_informado_guarda_o_dominio_registravel_sem_repetir() -> None:
    site = SiteInformado("cat-1", ("www.Example.com", "example.org", "example.com"))
    assert site.dominios == ("example.com", "example.org")


@pytest.mark.parametrize(
    ("identidade", "dominios"),
    [
        ("", ("example.com",)),
        ("  ", ("example.com",)),
        (None, ("example.com",)),
        ("cat-1", ()),
        ("cat-1", ("a.example.com", "example.org", "example.net", "example.com.br")),
        ("cat-1", "example.com"),
        ("cat-1", None),
        ("cat-1", {"example.com"}),
        ("cat-1", ("localhost",)),
        ("cat-1", ("",)),
        ("cat-1", (None,)),
        ("cat-1", ("https://usuario:senha@example.com",)),
        ("cat-1", ("example.com/contato",)),
    ],
)
def test_site_invalido_e_recusado_sem_repetir_o_valor(
    identidade: Any, dominios: Any
) -> None:
    with pytest.raises(SiteInvalido) as erro:
        SiteInformado(identidade, dominios)
    assert str(erro.value) == SiteInvalido.mensagem
    assert erro.value.__cause__ is None


# ------------------------------------------------------------------------------- erros
def _erros() -> list[type[ErroInvestigacao]]:
    return [
        c
        for _, c in inspect.getmembers(modelo, inspect.isclass)
        if issubclass(c, ErroInvestigacao) and c is not ErroInvestigacao
    ]


def test_cada_erro_tem_codigo_proprio_e_mensagem_fixa() -> None:
    assert {c.codigo for c in _erros()} == CODIGOS
    assert len(_erros()) == len(CODIGOS)
    assert len({c.mensagem for c in _erros()}) == len(CODIGOS)
    for classe in _erros():
        assert issubclass(classe, ErroSift)
        assert str(classe()) == classe.mensagem
        # Par oposto: não há como pôr um valor na mensagem.
        with pytest.raises(TypeError):
            classe("example.com")  # type: ignore[call-arg]


# ------------------------------------------------------------------------------ parada
def test_todo_codigo_do_orquestrador_tem_natureza() -> None:
    codigos = {c.value for c in CodigoDeParada}
    # `gate_impeditivo` não ocorre: o objetivo da investigação não tem gates.
    assert codigos - set(NATUREZA_POR_CODIGO) == {"gate_impeditivo"}
    assert set(NATUREZA_POR_CODIGO) - codigos == {"site_nao_respondeu"}
    assert NaturezaDaParada.DESCONHECIDA not in NATUREZA_POR_CODIGO.values()


@pytest.mark.parametrize("codigo", ["codigo_novo", "gate_impeditivo", ""])
def test_codigo_fora_da_tabela_e_desconhecido_e_nao_quebra(codigo: str) -> None:
    parada = ParadaDaInvestigacao(codigo)
    assert parada.como_dict() == {"codigo": codigo, "natureza": "desconhecida"}


# ----------------------------------------------------------------------------- monitor
def _investigacao(**trocas: Any) -> Investigacao:
    campos: dict[str, Any] = {
        "investigation_run_id": "run-1",
        "prospecting_run_id": "pro-1",
        "estado": "concluida",
        "candidato": CandidatoDaInvestigacao("Clínica Teste", "RJ", "Niterói"),
        "aguardando": None,
        "meta": MetaDaInvestigacao(("cnpj",), True),
        "orcamento": UsoDoOrcamento(
            acoes=UsoDaDimensao(24, 9, 3, 1),
            bytes=UsoDaDimensao(100, 120, 60, 0),
            tokens=UsoDaDimensao(0, 0, 0, 0),
            fechado=False,
        ),
        "parada": ParadaDaInvestigacao("meta_atingida"),
    }
    return Investigacao(**{**campos, **trocas})


def test_o_bloco_do_monitor_segue_o_contrato() -> None:
    assert _investigacao().como_dict() == {
        "candidato": {"nome": "Clínica Teste", "uf": "RJ", "municipio": "Niterói"},
        "aguardando": None,
        "meta": {"campos": ["cnpj"], "atingida": True},
        "orcamento": {
            "acoes": {
                "limite": 24,
                "gasto": 9,
                "gasto_desta": 3,
                "reservado": 1,
                "restante": 14,
            },
            # Gasto acima do limite mostra zero, nunca um restante negativo.
            "bytes": {
                "limite": 100,
                "gasto": 120,
                "gasto_desta": 60,
                "reservado": 0,
                "restante": 0,
            },
            "tokens": {
                "limite": 0,
                "gasto": 0,
                "gasto_desta": 0,
                "reservado": 0,
                "restante": 0,
            },
            "ms": None,
            "fechado": False,
        },
        "parada": {"codigo": "meta_atingida", "natureza": "fim_normal"},
        "analise": None,
        "qualificacao": None,
        "meta_atingida": False,
    }


def test_antes_de_comecar_meta_orcamento_e_parada_sao_nulos() -> None:
    bloco = _investigacao(
        estado="na_fila",
        aguardando=Aguardando.CONFIRMACAO,
        meta=MetaDaInvestigacao(("cnpj",), None),
        orcamento=None,
        parada=None,
    ).como_dict()
    assert bloco["aguardando"] == "confirmacao"
    assert bloco["meta"]["atingida"] is None
    assert (bloco["orcamento"], bloco["parada"]) == (None, None)


def test_o_repr_nao_traz_dominio_identidade_nem_nome() -> None:
    texto = repr(
        (
            SiteInformado(CNPJ, ("example.com",)),
            PaginaDeInvestigacoes((_investigacao(),), None, 1),
            InicioDaInvestigacao("pro-1", OrcamentoDaInvestigacao(1, 1, 0), True),
        )
    )
    for marca in ("example.com", CNPJ, "Clínica", "Niterói"):
        assert marca not in texto
    assert "pro-1" in texto  # par oposto: o id interno continua visível


# ------------------------------------------------------------------- porta e fronteiras
def test_a_porta_tem_as_operacoes_do_contrato() -> None:
    operacoes = {n for n in vars(PortaInvestigacao) if not n.startswith("_")}
    assert operacoes == {
        "atualizar",
        "consultar",
        "iniciar",
        "informar_sites",
        "listar",
        "ler",
        "pausar",
        "cancelar",
        "retomar",
        "proxima",
        "executar",
        "reanalisar",
        "a_ler",
    }


def test_o_modelo_so_importa_o_nucleo() -> None:
    arvore = ast.parse(Path(modelo.__file__).read_text(encoding="utf-8"))
    importados = {
        no.module
        for no in ast.walk(arvore)
        if isinstance(no, ast.ImportFrom) and no.module
    }
    assert {m for m in importados if m.startswith("raio_x")} == {
        "raio_x.empresas",
        "raio_x.erros",
    }


def test_importar_o_modelo_nao_carrega_site_db_discovery_nem_catalogo() -> None:
    codigo = (
        "import sys; import {modulo}; "
        "print([m for m in sys.modules if m.split('.')[:2] in "
        "[['raio_x', p] for p in ('discovery', 'site', 'db', 'catalogo')]])"
    )

    def carregados(modulo: str) -> str:
        return subprocess.run(  # noqa: S603 — comando fixo do teste.
            [sys.executable, "-c", codigo.format(modulo=modulo)],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    assert carregados("raio_x.execucao.investigacao_modelo") == "[]"
    # Par oposto: a mesma conferência acusa quem importa o site.
    assert "raio_x.site" in carregados("raio_x.execucao.captura")


@pytest.mark.parametrize(
    ("natureza", "codigos"),
    [
        ("fim_normal", "meta_atingida sem_pistas"),
        ("limite", "orcamento limite_de_passos"),
        (
            "precisa_de_acao",
            "site_nao_respondeu fonte_indisponivel nome_nao_resolvido reserva_expirada lease_expirado",
        ),
        ("pedido", "pausada cancelada"),
        ("erro", "erro"),
        ("desconhecida", "novo"),
    ],
)
def test_natureza_de_cada_parada(natureza, codigos):
    for codigo in codigos.split():
        assert ParadaDaInvestigacao(codigo).natureza.value == natureza


@pytest.mark.parametrize(
    "montar",
    [
        lambda: UsoDaDimensao(True, 0, 0, 0),
        lambda: UsoDaDimensao(1, -1, 0, 0),
        lambda: UsoDoOrcamento(1, 2, 3, True),
        lambda: CandidatoDaInvestigacao([], None, None),
        lambda: MetaDaInvestigacao(("cnpj",), 1),
        lambda: MetaDaInvestigacao("cnpj", False),
        lambda: ParadaDaInvestigacao(None),
        lambda: _investigacao(aguardando="site"),
        lambda: _investigacao(meta_atingida=1),
        lambda: _investigacao(meta={}),
        lambda: _investigacao(estado=1),
        lambda: PaginaDeInvestigacoes(("item",), None, 1),
    ],
)
def test_monitor_recusa_tipo_invalido_na_construcao(montar):
    with pytest.raises(ValueError):
        montar()
