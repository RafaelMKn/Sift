"""#543, critério 12: 2.000 linhas, metade na base e metade só no catálogo. Só sintéticos."""

import time
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from catalogo_sintetico import cnpj_sintetico, estabelecimento
from icp_historico_suporte import Cenario, csv

from raio_x.catalogo import VersaoCatalogo
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.icp_historico import validar_versao

pytestmark = pytest.mark.integracao

LINHAS, METADE = 2000, 1000
PARAMETROS = SimpleNamespace(
    versao="h1",
    hipotese=True,
    parametros=SimpleNamespace(
        minimo_amostra=10, topo=20, maximo_de_linhas=LINHAS, limite_de_tokens=500
    ),
)


def dominio(n: int) -> str:
    return f"sintetico-{n}.com.br"


def linha(n: int) -> str:
    """Na metade da base, uma em cada dez vem pelo domínio da empresa."""
    referencia = (
        f",{dominio(n)}" if n <= METADE and n % 10 == 0 else f"{cnpj_sintetico(n)},"
    )
    return f"{referencia},{'ganho' if n % 3 == 0 else 'perdido'},,"


def situacao(n: int) -> str:
    """O que o ICP do cenário responde: CNAE `6…`, Alfa, telefone no site e SaaS."""
    if n % 5 not in (1, 3) or n % 2 == 1:
        return "barrados"
    return "passam" if n <= METADE and n % 4 == 0 else "sem_dado"


def esperado(resultado: int) -> tuple[int, ...]:
    do_grupo = [
        situacao(n) for n in range(1, LINHAS + 1) if (n % 3 == 0) is (resultado == 0)
    ]
    return (
        len(do_grupo),
        *(do_grupo.count(s) for s in ("passam", "barrados", "sem_dado")),
    )


@pytest.fixture(scope="module")
def cenario(tmp_path_factory):
    """A base é montada uma vez: cadastro em todas, telefone e domínio em parte delas."""
    c = Cenario(tmp_path_factory.mktemp("escala"))
    c.publicar(*[estabelecimento(n) for n in range(1, LINHAS + 1)])
    c.icp(
        "uf:um_de:RJ",
        "cnae_principal:comeca_com:6",
        "telefone:presente",
        "tipo_negocio:um_de:saas",
        impeditivos=("municipio_codigo:um_de:9002",),
    )
    with c.arm, c.arm.execucao.transacao():
        for n in range(1, METADE + 1):
            empresa = c.empresa(f"e{n}")
            unidade = c.unidade(f"u{n}", empresa=empresa.id, cnpj=cnpj_sintetico(n))
            do_cnpj = estabelecimento(n)
            c.cadastro(
                unidade,
                cnpj_sintetico(n),
                cnae_principal=do_cnpj["cnae_principal"],
                municipio_codigo=do_cnpj["municipio_codigo"],
                municipio_nome=do_cnpj["municipio_nome"],
            )
            c.preparacao(unidade, "saas")
            if n % 4 == 0:
                c.claim_do_site(unidade, "telefone", "(11) 5555-0101")
            if n % 10 == 0:
                c.dominio_da(empresa, dominio(n))
    return c


def contar_consultas(arm, operacao) -> int:
    """Consultas ao banco e ao catálogo público feitas pela operação."""
    lidas: list[str] = []
    executar = VersaoCatalogo._executar

    def no_catalogo(versao, sql, tabela, parametros):
        lidas.append(sql)
        return executar(versao, sql, tabela, parametros)

    for conexao in (arm.tx, arm.snap):
        conexao.set_trace_callback(lidas.append)
    try:
        with pytest.MonkeyPatch.context() as troca:
            troca.setattr(VersaoCatalogo, "_executar", no_catalogo)
            operacao()
    finally:
        for conexao in (arm.tx, arm.snap):
            conexao.set_trace_callback(None)
    assert any("read_parquet" in sql for sql in lidas)  # o catálogo entrou na conta
    return len(lidas)


def cpu(operacao):
    inicio = time.process_time()
    resultado = operacao()
    return resultado, time.process_time() - inicio


def test_issue_543_2000_linhas_sem_consultas_por_linha_e_dentro_do_tempo(cenario):
    with ArmazenamentoSqlite.abrir(cenario.pasta) as arm:
        servico = cenario.servico(
            parametros=PARAMETROS,
            validar=validar_versao,
            abrir=lambda: nullcontext(arm),
        )
        consultas = {}
        atual = None
        for quantas in (200, LINHAS):
            conteudo = csv(*[linha(n) for n in range(1, quantas + 1)])
            atual = servico.enviar(conteudo, atual).historico.id
            consultas[quantas] = (
                contar_consultas(arm, servico.ler),
                contar_consultas(arm, lambda: servico.testar(1, None)),
            )
        lido, da_leitura = cpu(servico.ler)
        testado, do_teste = cpu(lambda: servico.testar(1, None))

    print(f"CPU com 2.000 linhas: leitura {da_leitura:.2f}s, teste {do_teste:.2f}s")
    assert consultas[200] == consultas[LINHAS]
    assert (lido.historico.total, lido.historico.aceitos) == (LINHAS, LINHAS)
    for grupo, resultado in ((testado.ganhos, 0), (testado.perdidos, 1)):
        assert (
            grupo.total,
            grupo.passam,
            grupo.barrados,
            grupo.sem_dado,
        ) == esperado(resultado)
    assert testado.ganhos.passam > 0 and testado.perdidos.sem_dado > 0
    assert da_leitura < 5 and do_teste < 5
