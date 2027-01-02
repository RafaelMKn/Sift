"""Cenário sintético com o contato em cada lugar que o banco guarda (#477). Nenhum dado real.

A varredura e o reconhecedor daqui são do teste, escritos sem olhar o do produto: listam as tabelas
pelo próprio banco, abrem as páginas comprimidas e procuram o número e o e-mail nas grafias usadas.
"""

import hashlib
import json
import re
import sqlite3
import sys
import unicodedata
import zlib
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "exportacao"))

from exportacao_suporte import OFERTA, SITE, WS_A, Banco  # pelo caminho posto acima
from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.evidencias import EstadoClaim
from raio_x.exportar import Finalidade, Unidade
from raio_x.listas.lista import Chave, MotivoDoHistorico
from raio_x.observacoes import ServicoObservacoes
from raio_x.oportunidades import Contraindicacao, Proposicao, ResultadoDoCriterio
from raio_x.qualificacao import Referencia, TipoDeReferencia
from raio_x.ranking import (
    Candidato,
    EstadoDaQualificacao,
    ValorDoComponente,
    VersaoDaQualificacao,
    VersaoDoIcp,
)
from raio_x.ranking import Unidade as UnidadeDoRanking

TEL, TEL_NOVO = "(11) 5555-0199", "(11) 5555-0177"
EMAIL = "atendimento@loja.example.net"
OUTRO = {"telefone": "(21) 5555-0142", "email": "vendas@outra.example.net"}
URL_COM_TELEFONE = "https://example.com/contato?fone=1155550199"
UNIDADE = "un-contato"  # unidade da empresa-alvo, com o telefone no endereço
PAGINA_SOLTA = f"<p>Página sem referência: {TEL} {EMAIL}</p>".encode()

_NUMEROS = ("55550199", "55550177")
_EMAILS = (EMAIL, "atendimento arroba loja ponto example ponto net")

# Onde o contato está antes da exclusão: (banco, tabela, coluna).
ESPERADO = {
    ("snapshots", "conteudo", "dados"),
    *(
        ("sift", tabela, coluna)
        for tabela, colunas in {
            "alias": "nome nome_normalizado",
            "briefing_versao": "texto_da_pessoa",
            "claim": "valor",
            "claim_evidence": "trecho",
            "claim_evidence_ref": "valor_evidenciado",
            "claim_revision": "motivo valor_corrigido",
            "company": "nome",
            "confirmacao_de_site": "motivo",
            "confirmacao_de_site_desfeita": "motivo",
            "delivery_history": "escopo",
            "establishment": "endereco",
            "evidence": "trecho",
            "export_run": "criado_por",
            "field_observation": "valor",
            "grafo_acao": "recurso_valor",
            "grafo_aresta": "evidence_id identidades origem_recurso_valor para_valor",
            "grafo_no": "valor",
            "investigation_run": "motivo",
            "lead_list": "nome",
            "list_membership": "escopo",
            "lote": "arquivo_original",
            "lote_legado": "registro",
            "oferta": "registro",
            "oportunidade_contraindicacao": "descricao",
            "oportunidade_fit_criterio": "criterio",
            "oportunidade_proposicao": "hipotese pergunta",
            "prospecting_candidate": "dados identidade",
            "prospecting_run": "avisos",
            "resource_identity": "valor_canonico",
            "run_event": "carga",
            "source_occurrence": "recurso_valor referencia_de_origem",
            "work_item": "recurso checkpoint resultado_parcial",
        }.items()
        for coluna in colunas.split()
    ),
}

# As demais tabelas, que o cenário não enche com o contato. Tabela nova não está em nenhuma das
# duas listas: o teste cai até alguém decidir se ela pode guardar contato.
_COM_TESTE_PROPRIO = """
    contact_block icp icp_historico icp_historico_linha icp_historico_proposta migracao_lead
    registro_legado
"""
_SEM_TEXTO_DE_FORA = """
    chave_de_marca disjuntor_fonte exclusao_de_contato exclusao_de_contato_pagina export_member
    export_member_campo gate_result gate_result_claim gate_result_evidencia grafo_descarte
    icp_ativacao list_membership_evento lote_ativo oportunidade oportunidade_claim
    oportunidade_claim_evidencia oportunidade_contraindicacao_claim oportunidade_fit
    oportunidade_fit_evidencia oportunidade_vigencia orcamento orcamento_gasto orcamento_reserva
    orcamento_vez orcamento_violacao posse_orquestrador qualification qualification_execucao
    qualification_policy qualification_policy_ativacao qualification_vigencia ranking_item
    ranking_policy ranking_policy_ativacao ranking_result ranking_vigencia schema_migracao snapshot
"""
FORA_DO_CENARIO = {
    *(("sift", t) for t in (_COM_TESTE_PROPRIO + _SEM_TEXTO_DE_FORA).split()),
    ("snapshots", "descarte_pagina"),
    ("snapshots", "schema_migracao"),
}

# O que o banco nunca deixa a exclusão trocar, e o que cada uma guarda. Só `icp` e o histórico de
# vendas guardam texto de fora, e com o contato num deles o comando recusa. Tabela nova sem troca
# prevista derruba o teste até alguém dizer aqui o que ela guarda.
SEM_TROCA = {
    ("sift", "chave_de_marca"): "chave sorteada do alvo, que o comando apaga inteira",
    ("sift", "contact_block"): "o valor bloqueado, que continua valendo (item 8)",
    ("sift", "disjuntor_fonte"): "nome da fonte e contadores",
    (
        "sift",
        "exclusao_de_contato",
    ): "alvo, datas e autor, conferido para não ter contato",
    ("sift", "exclusao_de_contato_pagina"): "resumo de página a apagar",
    ("sift", "export_member"): "alvo, identificadores e motivo em código",
    ("sift", "export_member_campo"): "nome do campo e identificadores, sem o valor",
    ("sift", "gate_result"): "nome do gate, resultado e código",
    ("sift", "icp"): "critérios digitados; com o contato num deles, o comando recusa",
    ("sift", "icp_historico"): "identificador e data",
    ("sift", "icp_historico_linha"): "linha da planilha de vendas; o comando recusa",
    ("sift", "icp_historico_proposta"): "proposta feita do histórico; o comando recusa",
    ("sift", "list_membership_evento"): "presença na lista e motivo em código",
    ("sift", "oportunidade_claim_evidencia"): "identificadores",
    ("sift", "oportunidade_contraindicacao_claim"): "identificadores",
    ("sift", "oportunidade_fit_evidencia"): "identificadores",
    ("sift", "oportunidade_vigencia"): "identificador e data",
    ("sift", "orcamento"): "limites e contadores",
    ("sift", "orcamento_gasto"): "identificadores e contadores",
    ("sift", "orcamento_reserva"): "identificadores e contadores",
    ("sift", "orcamento_violacao"): "dimensão e contadores",
    ("sift", "posse_orquestrador"): "quem está executando",
    ("sift", "qualification_execucao"): "identificadores e data",
    ("sift", "qualification_policy"): "limiar numérico",
    ("sift", "qualification_vigencia"): "identificador e data",
    ("sift", "ranking_item"): "alvo, posição, pontos e contribuições",
    ("sift", "ranking_policy"): "pesos numéricos",
    ("sift", "ranking_result"): "identificadores, versões e resumo do conteúdo",
    ("sift", "ranking_vigencia"): "identificador e data",
    ("sift", "snapshot"): "resumo e tamanho da página",
    ("snapshots", "conteudo"): "a página, que o comando apaga inteira",
}


def sha(texto: str) -> str:
    return hashlib.sha256(texto.encode()).hexdigest()


def tem_contato(texto: str) -> bool:
    lido = unquote(unicodedata.normalize("NFKC", texto)).casefold()
    if any(email in lido for email in _EMAILS):
        return True
    digitos = re.sub(r"[ .()+\-/_*·•]", "", lido)
    return any(numero in digitos for numero in _NUMEROS)


def linhas(pasta: Path):
    """(banco, tabela, linha) de todas as tabelas que o próprio banco lista, páginas abertas."""
    for banco in ("sift", "snapshots"):
        with closing(sqlite3.connect(pasta / f"{banco}.sqlite3")) as con:
            con.row_factory = sqlite3.Row
            tabelas = con.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            ).fetchall()
            for (tabela,) in tabelas:
                for linha in con.execute(f'SELECT * FROM "{tabela}"').fetchall():  # noqa: S608
                    registro = dict(linha)
                    if banco == "snapshots" and tabela == "conteudo":
                        registro["dados"] = zlib.decompress(registro["dados"]).decode()
                    yield banco, tabela, registro


def onde_esta(pasta: Path, ws: str = WS_A) -> set[tuple[str, str, str]]:
    return {
        (banco, tabela, coluna)
        for banco, tabela, registro in linhas(pasta)
        if registro.get("workspace_id", ws) == ws
        for coluna, valor in registro.items()
        if isinstance(valor, str) and tem_contato(valor)
    }


def retrato(pasta: Path) -> dict[str, bytes]:
    """Os bytes dos arquivos do banco; o `-shm` é índice em memória e o `-wal` vazio não conta."""
    return {
        caminho.name: caminho.read_bytes()
        for caminho in sorted(pasta.iterdir())
        if not caminho.name.endswith("-shm") and caminho.stat().st_size
    }


_HEX = re.compile(r"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])")
# Resumos da página inteira, não do valor nem do trecho: ficam (documentado no runbook).
_DA_PAGINA = {
    ("snapshot", "sha256"),
    ("conteudo", "sha256"),
    ("descarte_pagina", "sha256"),
    ("descarte_pagina", "comprovante"),
    ("exclusao_de_contato_pagina", "sha256"),
}

# Resumos que juntam o valor a outras coisas; não saem por palpite, mas trocam com ele.
# As marcas são dos adaptadores; as impressões de análise, do comando.
MARCAS = (
    "SELECT 'marca_claim', m.marca FROM gate_result_claim m JOIN gate_result g"
    " USING (workspace_id, gate_result_id) JOIN qualification q"
    " USING (workspace_id, qualification_id) WHERE q.alvo_id = ?",
    "SELECT 'marca_evidencia', m.marca FROM gate_result_evidencia m JOIN gate_result g"
    " USING (workspace_id, gate_result_id) JOIN qualification q"
    " USING (workspace_id, qualification_id) WHERE q.alvo_id = ?",
    "SELECT 'chave_da_entrada', chave_da_entrada FROM qualification WHERE alvo_id = ?",
    "SELECT 'chave_de_entrada', chave_de_entrada FROM oportunidade WHERE alvo_id = ?",
    "SELECT 'fit', chave_do_fit FROM oportunidade_fit JOIN oportunidade"
    " USING (workspace_id, oportunidade_id) WHERE alvo_id = ?",
)
IMPRESSOES = (
    "SELECT 'qualificacao', conteudo_sha256 FROM qualification WHERE alvo_id = ?",
    "SELECT 'oportunidade', conteudo_sha256 FROM oportunidade WHERE alvo_id = ?",
    "SELECT 'briefing', b.conteudo_sha256 FROM briefing_versao b JOIN oportunidade"
    " USING (workspace_id, oportunidade_id) WHERE alvo_id = ?",
)


def do_alvo(pasta: Path, alvo_id: str, consultas: tuple[str, ...]) -> set[tuple]:
    with closing(sqlite3.connect(pasta / "sift.sqlite3")) as con:
        return {
            linha
            for consulta in consultas
            for linha in con.execute(consulta, (alvo_id,)).fetchall()
        }


def resumos(pasta: Path) -> set[tuple[str, str, str]]:
    """(tabela, coluna, resumo) de todo SHA-256 guardado em texto."""
    return {
        (tabela, coluna, achado)
        for _, tabela, linha in linhas(pasta)
        for coluna, valor in linha.items()
        if isinstance(valor, str) and (tabela, coluna) not in _DA_PAGINA
        for achado in _HEX.findall(valor)
    }


def _canonico(conteudo: object) -> str:
    return sha(
        json.dumps(conteudo, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    )


def palpites(pasta: Path) -> set[str]:
    """Quem tem o contato certo em mãos recalcula as fórmulas do código."""
    textos = {TEL, TEL_NOVO, EMAIL, EMAIL.upper(), "+55 11 5555-0199"}
    textos |= {
        valor
        for _, _, linha in linhas(pasta)
        for valor in linha.values()
        if isinstance(valor, str) and tem_contato(valor)
    }
    textos |= {
        unicodedata.normalize("NFKC", " ".join(t.split())).casefold() for t in textos
    }
    marcas = {_canonico([c, t]) for t in textos for c in ("telefone", "email")}
    return (
        {sha(t) for t in textos}
        | marcas
        | {_canonico([m, estado.value]) for m in marcas for estado in EstadoClaim}
    )


class BancoLido(Banco):
    """Lê como a produção: a evidência restrita é conferida pelo hash guardado, sem o trecho."""

    def atuais(self, ws, citadas):
        for ref in citadas:
            if ref.tipo is TipoDeReferencia.EVIDENCE:
                lida = self.evidencias.obter_evidencia(ws, ref.id)
                yield Referencia(ref.tipo, ref.id, lida.trecho_sha256)
            else:
                yield Referencia(
                    ref.tipo, ref.id, sha(self.evidencias.valor_vigente(ws, ref.id))
                )


def dividir_pagina_sem_alvo(pasta: Path) -> None:
    """Uma página da `outra` que mostra o telefone do alvo sem dizer de quem é (ADR 0010, regra 3)."""
    b = Banco(pasta)
    outra = b.alvo(nome="outra")
    observacoes = ServicoObservacoes(b.arm.observacoes)
    empresas = ServicoEmpresas(b.arm.empresas, novo_id=lambda: "sem-uso")
    recurso = empresas.registrar_recurso(WS_A, "dominio", "example.net").entidade
    ocorrencia = observacoes.registrar_ocorrencia(
        WS_A,
        recurso,
        fonte="site",
        referencia_de_origem="https://example.net/vizinhos",
        execucao="exec-vizinhos",
        politica_fonte=SITE,
    ).entidade
    snapshot = observacoes.registrar_snapshot(
        WS_A,
        ocorrencia,
        b"<p>Outra Loja</p><p>+55 11 5555-0199</p>",
        capturado_em=b.agora,
    ).entidade
    for campo, valor, alvo, observation_id in (
        ("cadastro", "Outra Loja", outra, "obs-da-outra"),
        ("telefone", "+55 11 5555-0199", None, "obs-vizinha"),
    ):
        observacoes.registrar_observacao(
            WS_A,
            snapshot=snapshot,
            ocorrencia=ocorrencia,
            recurso=recurso,
            campo=campo,
            valor=valor,
            versao_extracao="v1/site",
            lido_em=b.agora,
            alvo=alvo,
            observation_id=observation_id,
        )
    b.evidencias.registrar_evidencia(
        WS_A,
        snapshot_id=snapshot.snapshot_id,
        trecho="+55 11 5555-0199",
        url_origem="https://example.net/vizinhos",
        tipo="observado",
        observation_id="obs-vizinha",
        evidence_id="ev-vizinha",
    )
    b.arm.fechar()


def montar(saida: Path) -> Alvo:
    """O banco com o alvo `empresa`, com o contato em cada lugar, e o alvo `outra`, sem ele."""
    b = Banco(saida / "banco")
    alvo = b.alvo()
    evidencia = f"ev-{alvo.id}-canal_de_atendimento"
    b.semear(
        valores={"telefone": TEL, "email": EMAIL},
        # Dois atendem e um sem informação: a nota continua 7.
        criterios=(
            ResultadoDoCriterio(f"Tem o telefone {TEL}.", "atende", evidencia),
            ResultadoDoCriterio("Atende o público.", "atende", evidencia),
            ResultadoDoCriterio(f"Tem o e-mail {EMAIL}.", "sem_informacao"),
        ),
        razao=f"Padaria Sintética, fone {TEL}",
        proposicao=Proposicao(
            hipotese=f"Só atende pelo {TEL}.",
            pergunta=f"Respondem no {EMAIL}?",
            contraindicacoes=(
                Contraindicacao(
                    f"Pedem para não ligar no {TEL}.",
                    (f"{alvo.id}-canal_de_atendimento",),
                ),
            ),
        ),
    )
    b.semear(nome="outra", valores=OUTRO, dominio="example.net")
    _pelos_servicos(b, alvo)
    _direto_no_banco(b, alvo)
    for marcado in (alvo, b.alvo(nome="outra")):
        b.arm.chaves_de_marca.obter_ou_criar(WS_A, marcado.tipo, marcado.id)
    b.arm.fechar()
    return alvo


def _pelos_servicos(b: Banco, alvo: Alvo) -> None:
    observacoes = ServicoObservacoes(b.arm.observacoes)
    empresas = ServicoEmpresas(b.arm.empresas, novo_id=lambda: "sem-uso")
    recurso = empresas.registrar_recurso(WS_A, "dominio", "example.com").entidade
    ocorrencia = observacoes.registrar_ocorrencia(
        WS_A,
        recurso,
        fonte="site",
        referencia_de_origem="https://example.com/?para=atendimento%40loja.example.net",
        execucao="exec-contato",
        politica_fonte=SITE,
    ).entidade
    snapshot = observacoes.registrar_snapshot(
        WS_A, ocorrencia, b"<p>+55 11 5555-0199</p>", capturado_em=b.agora
    ).entidade
    observacoes.registrar_observacao(
        WS_A,
        snapshot=snapshot,
        ocorrencia=ocorrencia,
        recurso=recurso,
        campo="telefone",
        valor="+55 11 5555-0199",
        versao_extracao="v1",
        lido_em=b.agora,
        alvo=alvo,
    )
    # Como a extração de site grava (`claims_site/registro.py`): a observação não tem alvo; quem o tem
    # é o Claim, ligado a ela pela Evidence.
    observacoes.registrar_observacao(
        WS_A,
        snapshot=snapshot,
        ocorrencia=ocorrencia,
        recurso=recurso,
        campo="telefone",
        valor="+55 11 5555-0199",
        versao_extracao="v1/site",
        lido_em=b.agora,
        alvo=None,
        observation_id="obs-sem-alvo",
    )
    b.evidencias.registrar_evidencia(
        WS_A,
        snapshot_id=snapshot.snapshot_id,
        trecho="+55 11 5555-0199",
        url_origem="https://example.com/",
        tipo="observado",
        observation_id="obs-sem-alvo",
        evidence_id="ev-sem-alvo",
    )
    b.evidencias.vincular(WS_A, f"{alvo.id}-telefone", "ev-sem-alvo")
    b.evidencias.registrar_revisao(
        WS_A,
        f"{alvo.id}-telefone",
        revisor="Pessoa",
        motivo="O certo não é 1155550199.",
        valor_corrigido=TEL_NOVO,
    )
    analise = b.oportunidades.vigente(WS_A, alvo, OFERTA)
    b.oportunidades.editar_briefing(
        WS_A,
        analise.oportunidade.oportunidade_id,
        autor="Pessoa",
        motivo="Anotar o contato.",
        texto_da_pessoa="Ligar em （１１）５５５５－０１９９ ou ATENDIMENTO@LOJA.EXAMPLE.NET.",
    )
    b.qualificar(WS_A, alvo)
    _ranquear(b, alvo)
    lista, _ = b.listas.criar_lista(WS_A, None, OFERTA, f"Ligar para {TEL}")
    chave = Chave(alvo, OFERTA, "fone 11 5555-0199")
    b.listas.incluir(
        WS_A, lista.list_id, chave, motivo=MotivoDoHistorico.INCLUSAO_MANUAL
    )
    b.exportacoes.gerar(
        WS_A,
        (Unidade(alvo, OFERTA),),
        finalidade=Finalidade.PROSPECCAO_COMERCIAL,
        autor=EMAIL,
    )
    b.arm.observacoes.gravar_conteudo(
        WS_A,
        hashlib.sha256(PAGINA_SOLTA).hexdigest(),
        PAGINA_SOLTA,
        b.agora.isoformat(),
    )
    empresas.registrar_estabelecimento(
        WS_A,
        alvo.id,
        endereco=f"Rua Sintética, 1, fone {TEL}",
        establishment_id=UNIDADE,
    )
    endereco_web = empresas.registrar_recurso(WS_A, "url_canonica", URL_COM_TELEFONE)
    observacoes.registrar_ocorrencia(
        WS_A,
        endereco_web.entidade,
        fonte="site",
        referencia_de_origem="https://example.com/contato",
        execucao="exec-contato",
        politica_fonte=SITE,
    )


def _ranquear(b: Banco, alvo: Alvo) -> None:
    vigente = b.qualificacoes.vigente(WS_A, alvo, OFERTA)
    nota = ValorDoComponente(Decimal("70"))
    candidato = Candidato(
        unidade=UnidadeDoRanking(WS_A, alvo, OFERTA),
        estado=EstadoDaQualificacao.ACTIONABLE,
        icp=VersaoDoIcp("icp-1", 1, False),
        qualificacao=VersaoDaQualificacao("pol-1", 1),
        fit=nota,
        forca_da_oportunidade=nota,
        cobertura=nota,
    )
    b.rankings.gravar(
        WS_A, OFERTA, [candidato], qualificacoes={alvo: vigente.qualification_id}
    )


def _direto_no_banco(b: Banco, alvo: Alvo) -> None:
    """Tabelas sem um serviço simples para o teste: a linha entra pelo SQL, como as regras exigem."""
    tx = b.arm.tx
    agora = b.agora.isoformat()
    nome = "Atendimento arroba loja ponto example ponto net"
    tx.execute(
        "INSERT INTO alias VALUES (?, 'al-1', 'company', ?, ?, ?, 'site', ?)",
        (WS_A, alvo.id, nome, nome.casefold(), agora),
    )
    # A evidência legada só se liga à empresa pelo Snapshot: o do próprio alvo.
    snapshot = tx.execute(
        "SELECT snapshot_id FROM claim_evidence WHERE workspace_id = ? AND evidence_id = ?",
        (WS_A, f"ev-{alvo.id}-telefone"),
    ).fetchone()[0]
    for ordem, trecho in enumerate((f"Ligue {TEL}", f"Escreva para {EMAIL}")):
        tx.execute(
            "INSERT INTO evidence VALUES (?, ?, ?, ?, 'observado', 'https://example.com/', ?, ?)",
            (WS_A, f"antiga-{ordem}", snapshot, trecho, agora, agora),
        )
    recurso = f"url_canonica:{URL_COM_TELEFONE}"
    for tipo, valor in (
        ("url_canonica", URL_COM_TELEFONE),
        ("dominio", "example.com"),
    ):
        tx.execute(
            "INSERT INTO grafo_no VALUES (?, 'avulsa', ?, ?, ?)",
            (WS_A, tipo, valor, agora),
        )
    tx.execute(
        "INSERT INTO work_item (workspace_id, work_item_id, investigation_run_id, acao, recurso,"
        " escopo, estado, tentativas, limite_tentativas, checkpoint, resultado_parcial,"
        " criado_em, atualizado_em)"
        " VALUES (?, 'wi-1', 'avulsa', 'coletar', ?, 'site', 'concluido', 0, 1, ?, ?, ?, ?)",
        (
            WS_A,
            recurso,
            json.dumps({"url": URL_COM_TELEFONE}),
            json.dumps({"texto": f"Ligar {TEL}"}, ensure_ascii=False),
            agora,
            agora,
        ),
    )
    tx.execute(
        "INSERT INTO grafo_acao VALUES (?, 'avulsa', 'coletar', 'url_canonica', ?, 'site', 'fake',"
        " 'wi-1', ?)",
        (WS_A, URL_COM_TELEFONE, agora),
    )
    tx.execute(
        "INSERT INTO grafo_aresta VALUES (?, 'avulsa', 'declara', 'dominio', 'example.com',"
        " 'url_canonica', ?, 'fake', 'site', 'url_canonica', ?, 'tel-1155550199', 'site', ?, ?)",
        (WS_A, URL_COM_TELEFONE, URL_COM_TELEFONE, json.dumps([EMAIL]), agora),
    )
    tx.execute(
        "INSERT INTO grafo_descarte VALUES (?, 'avulsa', 'descartada', 'fora_do_dominio',"
        " 'url_canonica', ?, ?)",
        (WS_A, sha(recurso), agora),
    )
    tx.execute(
        "INSERT INTO run_event SELECT ?, 'ev-1', 'investigation_run', 'avulsa',"
        " COALESCE(MAX(sequencia), 0) + 1, ?, 'recurso_aceito', ? FROM run_event"
        " WHERE workspace_id = ? AND execucao_id = 'avulsa'",
        (
            WS_A,
            agora,
            json.dumps({"recurso_sha256": sha(recurso), "url": URL_COM_TELEFONE}),
            WS_A,
        ),
    )
    tx.execute(
        "INSERT INTO prospecting_run (workspace_id, prospecting_run_id, estado, plano_sha256, plano,"
        " impressao, versoes, contagens, recusas, avisos, orcamento_esgotado, total_candidatos,"
        " total_ambiguos, criada_em) VALUES (?, 'pr-1', 'previa_pronta', ?, '{}',"
        " 'abcdef0123456789', '[]', '{}', '[]', ?, 0, 1, 0, ?)",
        (WS_A, "0" * 64, json.dumps([f"telefone {TEL} repetido"]), agora),
    )
    tx.execute(
        "INSERT INTO prospecting_candidate (workspace_id, prospecting_run_id, grupo, posicao,"
        " identidade, dados) VALUES (?, 'pr-1', 'candidato', 0, 'tel:+551155550199', ?)",
        (WS_A, json.dumps({"contato": EMAIL})),
    )
    tx.execute(
        "INSERT INTO delivery_history VALUES (?, 'company', ?, ?, 'fone 11 5555-0199', ?)",
        (WS_A, alvo.id, OFERTA, b.agora.isoformat(timespec="microseconds")),
    )
    tx.execute(
        "INSERT INTO lote_legado VALUES (?, 'lote-1', ?, 0, ?)",
        (WS_A, json.dumps({"observacao": f"ligar {TEL}"}, ensure_ascii=False), agora),
    )
    tx.execute(
        "INSERT INTO confirmacao_de_site VALUES (?, ?, 'example.com', 1, 'conf-1', ?, 'Pessoa',"
        " ?, ?, 'leitura-1')",
        (WS_A, UNIDADE, f"ev-{alvo.id}-telefone", f"Atendem no {TEL}.", agora),
    )
    tx.execute(
        "INSERT INTO confirmacao_de_site_desfeita VALUES (?, 'conf-1', 'Pessoa', ?, ?)",
        (WS_A, f"O {EMAIL} é de outra empresa.", agora),
    )
    tx.execute(
        "INSERT INTO investigation_run (workspace_id, investigation_run_id, estado, tipo_origem,"
        " criada_em, terminada_em, motivo) VALUES (?, 'falhou-1', 'falhou', 'avulsa', ?, ?, ?)",
        (WS_A, agora, agora, f"Sem resposta no {TEL}."),
    )
    tx.execute(
        "INSERT INTO lote (workspace_id, lote_id, arquivo_original, criado_em, total_urls,"
        " ignoradas, coluna_url, estado, pasta)"
        " VALUES (?, 'lote-2', ?, ?, 1, 0, 'url', 'concluido', 'lotes/lote-2')",
        (WS_A, f"contatos {TEL}.csv", agora),
    )
    tx.execute(
        "INSERT INTO oferta VALUES (?, 'oferta-antiga', ?, ?)",
        (WS_A, json.dumps({"descricao": f"Ligue {TEL}"}, ensure_ascii=False), agora),
    )
