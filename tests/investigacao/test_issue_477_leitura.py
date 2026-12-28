"""#477, regras 7 e 8: com a exclusão em vigor, nenhuma página lida para o alvo fica guardada.

Só dados sintéticos, sem rede.
"""

from contextlib import nullcontext
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx
import pytest
from catalogo_sintetico import _digito, estabelecimento
from duravel_sintetico import WS
from prospeccao_sintetica import dados_do_candidato, gravar_prospeccao
from publicsuffixlist import PublicSuffixList
from test_analise_duravel import OFERTAS, Queda, correr, relogio
from test_investigacao_servico import A, B, C, P, Servidor, servico, site
from test_issue_477_pagina_apagada import apagadas, guardadas
from test_issue_477_porta import (
    P2,
    TETO,
    abrir,
    alvos_com_claim,
    apagar,
    iniciar,
    nova_prospeccao,
    recusa,
)
from test_qualificacao_servico import CNPJ, OUTRO_CNPJ, TELEFONE, Cenario, pagina

from raio_x import cli, empresas
from raio_x.catalogo import Estabelecimento, fonte_rfb
from raio_x.db.sqlite_base import escrita
from raio_x.empresas import Alvo
from raio_x.execucao.analise import ServicoAnalise
from raio_x.execucao.analise_passos import Passos
from raio_x.execucao.cadastro import LinhaDoCadastro
from raio_x.execucao.exclusao_contato import apagar_contato, desfazer_exclusao
from raio_x.listas import MotivoDoBloqueio, TipoDeBloqueio
from raio_x.listas.servico import ListasGravadas

pytestmark = pytest.mark.integracao

SEM_CONTATO = "<p>Sem contato aqui</p>"
EMAIL = "contato@example.com"
_CORPO = "900003740002"  # a segunda unidade da mesma raiz do CNPJ do cenário
FILIAL = _CORPO + _digito(_CORPO) + _digito(_CORPO + _digito(_CORPO))
CRIADO_EM = datetime(2026, 12, 1, tzinfo=UTC).isoformat()
# Três candidatos dão orçamento para ler dois sites do primeiro.
TRES = (7, 5, 6)


def linha_do_cadastro(cnpj):
    registro = estabelecimento(
        374,
        cnpj=cnpj,
        nome_empresarial="Oficina Modelo",
        situacao_cadastral="ativa",
    )
    return LinhaDoCadastro(
        Estabelecimento(**registro),
        fonte=fonte_rfb("").fonte,
        versao_fonte="2026-11",
    )


def analisar_tudo(arm, agora, cnpj=None):
    linhas = {cnpj: linha_do_cadastro(cnpj)} if cnpj else {}
    correr(
        ServicoAnalise(
            arm,
            WS,
            ofertas=lambda: OFERTAS,
            fonte_restrita=lambda _: False,
            ia=lambda: None,
            agora=agora,
            ler_cadastro=lambda: nullcontext(linhas.get),
        )
    )


def do_run(arm, run):
    consulta = (
        "SELECT s.sha256 FROM snapshot s JOIN source_occurrence o"
        " ON o.workspace_id=s.workspace_id AND o.occurrence_id=s.occurrence_id"
        " WHERE o.workspace_id=? AND o.execucao=?"
    )
    return {sha for (sha,) in arm.tx.execute(consulta, (WS, run))}


def hosts(rede):
    return {urlsplit(u).hostname for u in rede.pedidos}


def recusada(s, run):
    lida = s.ler(run)
    assert (lida.estado, lida.parada.codigo) == ("cancelada", "contato_apagado")


class Redireciona(Servidor):
    def __init__(self, de, para, **paginas):
        super().__init__(**paginas)
        self.de, self.para = de, para

    def __call__(self, req):
        if req.url.host != self.de or req.url.path == "/robots.txt":
            return super().__call__(req)
        self.pedidos.append(str(req.url))
        return httpx.Response(301, headers={"location": f"https://{self.para}/"})


class Cai(Servidor):
    def __init__(self, host, **paginas):
        super().__init__(**paginas)
        self.host = host

    def __call__(self, req):
        if req.url.host == self.host and req.url.path != "/robots.txt":
            raise Queda
        return super().__call__(req)


class ApontaParaOAlvoECai(Servidor):
    """A página "sobre" redireciona para o site do alvo; a "contato" derruba a leitura."""

    def __call__(self, req):
        if req.url.path not in ("/sobre", "/contato"):
            return super().__call__(req)
        self.pedidos.append(str(req.url))
        if req.url.path == "/contato":
            raise RuntimeError("falha simulada")
        return httpx.Response(301, headers={"location": f"https://{A}/"})


def preparar(saida):
    """O alvo lido e apagado, e um candidato sem CNPJ que a porta não liga a ele."""
    with abrir(saida) as arm:
        c = Cenario(arm, com_ia=False)
        run, *_ = nova_prospeccao(arm, P2, TRES)
    apagar(saida, c.alvo)
    return c, run


def ler_dois_sites(arm, c, run, rede):
    s = servico(arm, rede, agora=c.agora)
    iniciar(s, P2, site(7, C, B))
    s.executar(run)
    return s


def dois_sites():
    return Servidor(**{C: SEM_CONTATO, B: pagina(telephone="(11) 5555-0142")})


def test_issue_477_leitura_ligada_no_segundo_site_descarta_a_investigacao_inteira(
    tmp_path,
):
    c, run = preparar(tmp_path)
    with abrir(tmp_path) as arm:
        antes, fora = guardadas(arm), apagadas(arm)
        rede = dois_sites()
        s = ler_dois_sites(arm, c, run, rede)
        recusada(s, run)
        assert hosts(rede) == {C, B}
        # A página do primeiro site chegou a ser guardada e saiu; a do segundo nem entrou.
        assert guardadas(arm) == antes
        [nova] = apagadas(arm) - fora
        assert nova in do_run(arm, run)
    assert apagar(tmp_path, c.alvo).ja_excluido
    with abrir(tmp_path) as arm:
        assert guardadas(arm) == antes


def test_issue_477_leitura_unidades_no_mesmo_site_liberar_uma_libera_so_ela(tmp_path):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        c.agora.avancar(days=400)  # a página do primeiro já não serve de reúso
        [filial] = nova_prospeccao(arm, "p-x2", (9,), cnpj=FILIAL)
        s = servico(
            arm,
            Servidor(**{A: pagina(taxID=FILIAL)}),
            agora=c.agora,
            ia_com_limite=True,
        )
        iniciar(s, "p-x2", site(9, A))
        s.executar(filial)
        analisar_tudo(arm, c.agora, FILIAL)
        [segunda] = [a for a in alvos_com_claim(arm) if a != c.alvo]
    apagar(tmp_path, c.alvo)  # o telefone é o mesmo: as duas saem juntas
    desfazer_exclusao(tmp_path, WS, segunda, autor="Pessoa")
    with abrir(tmp_path) as arm:
        rede = Servidor(**{A: pagina(taxID=FILIAL, telephone="(11) 5555-0133")})
        s = servico(arm, rede, agora=c.agora)
        nova_prospeccao(arm, P2, (7,))
        iniciar(s, P2)
        recusa(arm, lambda: s.atualizar(P, c.run, orcamento=TETO))
        recusa(arm, lambda: s.informar_sites(P2, [site(7, A)]))
        atualizada = s.atualizar("p-x2", filial, orcamento=TETO).investigation_run_id
        s.executar(atualizada)
        assert s.ler(atualizada).estado == "concluida"
        assert do_run(arm, atualizada) and do_run(arm, atualizada) <= guardadas(arm)


def test_issue_477_leitura_outro_cnpj_no_mesmo_site_e_aceita(tmp_path):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        nova_prospeccao(arm, P2, (7,))
        [outro] = nova_prospeccao(arm, "p-3", (8,), cnpj=OUTRO_CNPJ)
    apagar(tmp_path, c.alvo)
    with abrir(tmp_path) as arm:
        rede = Servidor(**{A: pagina(taxID=OUTRO_CNPJ, telephone="(11) 5555-0133")})
        s = servico(arm, rede, agora=c.agora)
        iniciar(s, P2)
        recusa(arm, lambda: s.informar_sites(P2, [site(7, A)]))
        iniciar(s, "p-3", site(8, A))
        s.executar(outro)
        assert s.ler(outro).estado == "concluida"
        assert do_run(arm, outro) and do_run(arm, outro) <= guardadas(arm)


def test_issue_477_leitura_redirecionamento_para_o_site_do_alvo_e_recusado(tmp_path):
    c, run = preparar(tmp_path)
    with abrir(tmp_path) as arm:
        antes = guardadas(arm)
        rede = Redireciona(B, A, **{C: SEM_CONTATO})
        s = ler_dois_sites(arm, c, run, rede)
        recusada(s, run)
        assert hosts(rede) == {C, B}  # o destino não foi pedido
        assert do_run(arm, run) and guardadas(arm) == antes


def empresa_do_beta_antigo(arm, dominio):
    """Uma empresa sem raiz de CNPJ, que o Beta antigo trouxe só com o domínio."""
    arm.empresas.inserir_company(WS, "emp-beta", "Loja Antiga", None, CRIADO_EM)
    with escrita(arm.tx):
        arm.tx.execute(
            "INSERT INTO migracao_lead (workspace_id, origem, id_legado, tipo_origem,"
            " company_id, dominio_legado, migrado_em)"
            " VALUES (?, 'beta', '1', 'consulta', 'emp-beta', ?, ?)",
            (WS, dominio, CRIADO_EM),
        )
    return Alvo("company", "emp-beta")


def test_issue_477_leitura_loja_do_beta_antigo_sem_raiz_recusa_o_site(tmp_path):
    with abrir(tmp_path) as arm:
        alvo = empresa_do_beta_antigo(arm, B)
        nova_prospeccao(arm, P2, (7,))
    simulada = apagar_contato(tmp_path, WS, alvo, autor="Pessoa", confirmar=False)
    assert not simulada.sem_bloqueio  # não há contato para bloquear
    apagar(tmp_path, alvo)
    with abrir(tmp_path) as arm:
        s = servico(arm, Servidor())
        iniciar(s, P2)
        recusa(arm, lambda: s.informar_sites(P2, [site(7, B)]))
        assert s.informar_sites(P2, [site(7, C)]) == 1


def test_issue_477_leitura_empresa_liberada_no_site_de_alvo_sem_raiz_e_aceita(
    tmp_path,
):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        alvo = empresa_do_beta_antigo(arm, B)
        nova_prospeccao(arm, P2, (7,), com_cnpj=(7,))
        nova_prospeccao(arm, "p-3", (8,), cnpj=OUTRO_CNPJ)
    apagar(tmp_path, c.alvo)
    desfazer_exclusao(tmp_path, WS, c.alvo, autor="Pessoa")
    apagar(tmp_path, alvo)
    with abrir(tmp_path) as arm:
        s = servico(arm, Servidor())
        iniciar(s, P2)
        iniciar(s, "p-3")
        recusa(arm, lambda: s.informar_sites("p-3", [site(8, B)]))
        assert s.informar_sites(P2, [site(7, B)]) == 1


def test_issue_477_leitura_cada_cliente_da_hospedagem_tem_o_proprio_site(
    tmp_path, monkeypatch
):
    sufixos = PublicSuffixList(
        source=["com", "org", "net", "sites.example.com"], accept_unknown=False
    )
    monkeypatch.setattr(empresas, "_sufixos_publicos", lambda: sufixos)
    with abrir(tmp_path) as arm:
        alvo = empresa_do_beta_antigo(arm, "x.sites.example.com")
        nova_prospeccao(arm, P2, (7,))
    apagar(tmp_path, alvo)
    with abrir(tmp_path) as arm:
        s = servico(arm, Servidor())
        iniciar(s, P2)
        recusa(arm, lambda: s.informar_sites(P2, [site(7, "www.x.sites.example.com")]))
        assert s.informar_sites(P2, [site(7, "y.sites.example.com")]) == 1


def test_issue_477_leitura_queda_antes_de_descartar_a_repeticao_alcanca(
    tmp_path, monkeypatch
):
    c, run = preparar(tmp_path)

    def cai(*_, **__):
        raise Queda

    with abrir(tmp_path) as arm:
        antes = guardadas(arm)
        with monkeypatch.context() as remendo:
            remendo.setattr(type(arm.observacoes), "descartar_por_exclusao", cai)
            with pytest.raises(Queda):
                ler_dois_sites(arm, c, run, dois_sites())
        [sobra] = guardadas(arm) - antes
        assert sobra in apagadas(arm)
    simulada = apagar_contato(tmp_path, WS, c.alvo, autor="Pessoa", confirmar=False)
    assert simulada.paginas and not simulada.ja_excluido
    assert not apagar(tmp_path, c.alvo).ja_excluido
    with abrir(tmp_path) as arm:
        assert guardadas(arm) == antes
    assert apagar(tmp_path, c.alvo).ja_excluido


def test_issue_477_leitura_pagina_que_sustenta_outro_alvo_fica_igual(tmp_path):
    de_outro = pagina(
        taxID=None, legalName="Padaria Exemplo", telephone="(11) 5555-0122"
    )
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        [y] = nova_prospeccao(arm, "p-y", (8,))
        s = servico(arm, Servidor(**{C: de_outro}), agora=c.agora, ia_com_limite=True)
        iniciar(s, "p-y", site(8, C))
        s.executar(y)
        analisar_tudo(arm, c.agora)
        assert len(alvos_com_claim(arm)) == 2
        [do_outro] = do_run(arm, y)
        run, *_ = nova_prospeccao(arm, P2, TRES)
    apagar(tmp_path, c.alvo)
    with abrir(tmp_path) as arm:
        antes = guardadas(arm)
        rede = Servidor(**{B: pagina(telephone="(11) 5555-0142")})
        s = ler_dois_sites(arm, c, run, rede)
        recusada(s, run)
        assert hosts(rede) == {B}  # a página do outro veio do reúso
        assert do_outro in antes and guardadas(arm) == antes
        assert do_outro not in apagadas(arm)


def test_issue_477_leitura_analise_descarta_o_que_a_investigacao_leu(tmp_path):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        [run] = nova_prospeccao(arm, P2, (7,), com_cnpj=(7,))
        rede = Servidor(**{B: pagina(telephone=None)})
        s = servico(arm, rede, agora=c.agora, ia_com_limite=True)
        iniciar(s, P2, site(7, B))
        s.executar(run)
        [lida] = do_run(arm, run)
    apagar(tmp_path, c.alvo)
    with abrir(tmp_path) as arm:
        assert lida in guardadas(arm)  # sem contato, a exclusão não a alcançou
        analisar_tudo(arm, c.agora, CNPJ)
        assert lida not in guardadas(arm) and lida in apagadas(arm)


def test_issue_477_leitura_cancelada_na_fila_descarta_o_que_ja_tinha_lido(tmp_path):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        run, *_ = nova_prospeccao(arm, P2, TRES, com_cnpj=(7,))
        s = servico(arm, Cai(B, **{C: SEM_CONTATO}), agora=c.agora)
        iniciar(s, P2, site(7, C, B))
        with pytest.raises(Queda):
            s.executar(run)
        [lida] = do_run(arm, run)
    apagar(tmp_path, c.alvo)
    c.agora.avancar(seconds=421)  # o lease da leitura interrompida venceu
    with abrir(tmp_path) as arm:
        assert lida in guardadas(arm)
        rede = Servidor()
        s = servico(arm, rede, agora=c.agora)
        s.executar(run)
        recusada(s, run)
        assert not rede.pedidos
        assert lida not in guardadas(arm) and lida in apagadas(arm)


def bloquear(saida, tipo, valor):
    with abrir(saida) as arm:
        listas = ListasGravadas(
            arm.listas,
            vigente=lambda *_: None,
            contatos=lambda *_: None,
            agora=relogio(),
        )
        listas.bloquear(
            WS, tipo, valor, MotivoDoBloqueio.PEDIDO_DO_CONTATO, autor="pessoa"
        )


@pytest.mark.parametrize(
    ("tipo", "valor"),
    [(TipoDeBloqueio.EMAIL, EMAIL), (TipoDeBloqueio.DOMINIO, "example.com")],
)
def test_issue_477_leitura_simulacao_lembra_de_bloquear_antes(
    tmp_path, capsys, tipo, valor
):
    with abrir(tmp_path) as arm:
        alvo = Cenario(arm, com_ia=False, pag=pagina(email=EMAIL)).alvo
    argumentos = [
        "apagar-contato",
        *("--saida", str(tmp_path), "--workspace", WS),
        *("--alvo-tipo", alvo.tipo, "--alvo-id", alvo.id, "--autor", "Pessoa"),
    ]

    def simular():
        assert cli.main(argumentos) == 0
        saida = capsys.readouterr().out
        assert EMAIL not in saida and "5555" not in saida
        return "bloqueie antes de confirmar" in saida

    assert simular()
    bloquear(tmp_path, TipoDeBloqueio.TELEFONE, TELEFONE)
    assert simular()  # o e-mail ainda não tem bloqueio
    bloquear(tmp_path, tipo, valor)
    assert not simular()


def ler_antes(arm, c, n, dominio, rede):
    """Outra investigação, sem exclusão em vigor, deixa guardada a leitura de um site."""
    [run] = nova_prospeccao(arm, f"p-{n}", (n,))
    s = servico(arm, rede, agora=c.agora, ia_com_limite=True)
    iniciar(s, f"p-{n}", site(n, dominio))
    s.executar(run)
    [lida] = do_run(arm, run)
    return lida


def test_issue_477_leitura_reaproveitada_ligada_ao_alvo_descarta_o_que_reaproveitou(
    tmp_path,
):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        rede = Servidor(**{C: SEM_CONTATO, B: pagina(telephone=None)})
        lidas = {ler_antes(arm, c, 8, C, rede), ler_antes(arm, c, 9, B, rede)}
        run, *_ = nova_prospeccao(arm, P2, TRES)
    apagar(tmp_path, c.alvo)
    with abrir(tmp_path) as arm:
        assert len(lidas) == 2 and lidas <= guardadas(arm)  # sem contato, ficaram
        rede = Servidor()
        s = ler_dois_sites(arm, c, run, rede)
        recusada(s, run)
        assert not rede.pedidos  # as duas vieram do reúso
        assert not lidas & guardadas(arm) and lidas <= apagadas(arm)


def test_issue_477_leitura_que_cai_depois_de_apontar_para_o_alvo_e_recusada(tmp_path):
    c, run = preparar(tmp_path)
    inicial = (
        '<a href="/sobre">Sobre</a> <a href="/contato">Contato</a>'
        "<p>Atendimento simulado de segunda a sexta, com hora marcada.</p>"
    )
    with abrir(tmp_path) as arm:
        antes, fora = guardadas(arm), apagadas(arm)
        rede = ApontaParaOAlvoECai(**{C: SEM_CONTATO, B: inicial})
        s = ler_dois_sites(arm, c, run, rede)
        recusada(s, run)
        assert f"https://{B}/contato" in rede.pedidos and A not in hosts(rede)
        # O primeiro site chegou a ser guardado e saiu com a recusa.
        assert guardadas(arm) == antes and apagadas(arm) - fora


def empresa_de(arm, unidade):
    linha = arm.empresas.obter_estabelecimento(WS, unidade.id)
    return Alvo("company", linha["company_id"])


def claims(arm):
    return arm.tx.execute("SELECT claim_id FROM claim ORDER BY 1").fetchall()


@pytest.mark.parametrize("ja_com_cadastro", [False, True])
def test_issue_477_leitura_analise_recusa_unidade_nova_de_empresa_excluida(
    tmp_path, monkeypatch, ja_com_cadastro
):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        empresa = empresa_de(arm, c.alvo)
        [run] = nova_prospeccao(arm, P2, (9,), cnpj=FILIAL)
        rede = Servidor(**{B: pagina(taxID=FILIAL, telephone=None)})
        s = servico(arm, rede, agora=c.agora, ia_com_limite=True)
        iniciar(s, P2, site(9, B))
        s.executar(run)
        [lida] = do_run(arm, run)
        if ja_com_cadastro:  # a exclusão chega entre o passo do cadastro e o dos claims

            def cai(*_):
                raise Queda

            with monkeypatch.context() as remendo:
                remendo.setattr(Passos, "registrar_claims", cai)
                with pytest.raises(Queda):
                    analisar_tudo(arm, c.agora, FILIAL)
        antes = claims(arm)
    apagar(tmp_path, empresa)
    c.agora.avancar(seconds=421)  # o lease do passo interrompido venceu
    with abrir(tmp_path) as arm:
        assert lida in guardadas(arm)  # sem contato, a exclusão não a alcançou
        analisar_tudo(arm, c.agora, FILIAL)
        assert lida not in guardadas(arm) and lida in apagadas(arm)
        assert claims(arm) == antes


def test_issue_477_leitura_cnpj_de_outra_unidade_na_pagina_liga_a_empresa(tmp_path):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        empresa = empresa_de(arm, c.alvo)
        run, *_ = nova_prospeccao(arm, P2, TRES)
    apagar(tmp_path, empresa)
    with abrir(tmp_path) as arm:
        antes = guardadas(arm)
        rede = Servidor(**{B: pagina(taxID=FILIAL, telephone=None)})
        s = servico(arm, rede, agora=c.agora)
        iniciar(s, P2, site(7, B))
        s.executar(run)
        recusada(s, run)
        assert rede.pedidos and guardadas(arm) == antes


def test_issue_477_leitura_endereco_de_plataforma_nao_e_o_site_do_alvo(tmp_path):
    with abrir(tmp_path) as arm:
        alvo = empresa_do_beta_antigo(arm, "instagram.com")
        nova_prospeccao(arm, P2, (7,))
    apagar(tmp_path, alvo)
    with abrir(tmp_path) as arm:
        s = servico(arm, Servidor())
        iniciar(s, P2)
        assert s.informar_sites(P2, [site(7, "instagram.com")]) == 1


def test_issue_477_leitura_mesmo_ponto_sem_cnpj_em_outro_site_e_recusado(tmp_path):
    do_ponto = pagina(
        taxID=None, legalName="Padaria Exemplo", telephone="(11) 5555-0122"
    )
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        [y] = nova_prospeccao(arm, "p-y", (8,))
        s = servico(arm, Servidor(**{C: do_ponto}), agora=c.agora, ia_com_limite=True)
        iniciar(s, "p-y", site(8, C))
        s.executar(y)
        analisar_tudo(arm, c.agora)
        [alvo] = [a for a in alvos_com_claim(arm) if a != c.alvo]
        nova_prospeccao(arm, "p-z", (8,))  # o mesmo ponto, visto de novo
        nova_prospeccao(arm, P2, (7,))
    apagar(tmp_path, alvo)
    with abrir(tmp_path) as arm:
        s = servico(arm, Servidor())
        iniciar(s, "p-z")
        iniciar(s, P2)
        recusa(arm, lambda: s.informar_sites("p-z", [site(8, B)]))
        # Par oposto: outro ponto pode ter o mesmo site informado.
        assert s.informar_sites(P2, [site(7, B)]) == 1


@pytest.mark.parametrize("onde", ["candidato_nao_escolhido", "pedido_sem_leitura"])
def test_issue_477_leitura_site_do_alvo_nunca_lido_tambem_e_dele(tmp_path, onde):
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        if onde == "candidato_nao_escolhido":
            dados = dados_do_candidato(9)
            dados["candidato"].update(cnpj=CNPJ, dominio=C)
            candidatos = [("osm:node:9", dados)]
            gravar_prospeccao(arm, WS, run_id="p-x", candidatos=candidatos, ambiguos=[])
        else:
            nova_prospeccao(arm, "p-x", (9,), com_cnpj=(9,))
            iniciar(servico(arm, Servidor(), agora=c.agora), "p-x", site(9, C))
        nova_prospeccao(arm, P2, (7,))
    apagar(tmp_path, c.alvo)
    with abrir(tmp_path) as arm:
        s = servico(arm, Servidor())
        iniciar(s, P2)
        recusa(arm, lambda: s.informar_sites(P2, [site(7, C)]))
        # Par oposto: um site que nada liga ao alvo é aceito.
        assert s.informar_sites(P2, [site(7, B)]) == 1
