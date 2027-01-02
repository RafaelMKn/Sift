"""Portas da #374. Dados de contador, contatos e textos criados para o teste."""

import hashlib
import json
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime

from catalogo_sintetico import _digito, cnpj_sintetico, estabelecimento

from raio_x.catalogo import Estabelecimento, fonte_rfb
from raio_x.discovery import Candidato, ResolvedorDeEmpresas
from raio_x.empresas import Company, Establishment, ResourceIdentity, ServicoEmpresas
from raio_x.evidencias import ArmazenamentoEmMemoria, ServicoEvidencias
from raio_x.execucao.analise_passos import IA, Origem, Passos
from raio_x.execucao.cadastro import LinhaDoCadastro
from raio_x.frescor import PoliticaFrescor
from raio_x.observacoes import ServicoObservacoes, Snapshot, SourceOccurrence
from raio_x.oportunidades import OfertaAnalisada
from raio_x.rubricas import TipoDeNegocio
from raio_x.site.manifesto import FONTE_SITES

WS = "ws-374"
RUN = "pesquisa-sintetica"
CNPJ = cnpj_sintetico(374)
_BASE = CNPJ[:8] + "0002"
_BASE += _digito(_BASE)
FILIAL = _BASE + _digito(_BASE)
OUTRO = cnpj_sintetico(373)
TEL = "(11) 5555-0101"
EMAIL = "amostra@empresa.example"
PERFIL = "perfilamostra"
CPF = "000.000.000-01"  # dígitos inválidos de propósito
NOME = "Oficina Modelo"
CIDADE = "Cidade Sintética"
TRECHO = "Atendimento dedicado a equipes que controlam pedidos"
MARCA = f"{CNPJ} {NOME} {TEL} {EMAIL} {TRECHO}"
OFERTA = OfertaAnalisada(
    WS, "oferta", "Organização", "", "Ordenar pedidos", ("Equipe", "Pedidos"), "v1"
)
AGORA = datetime(2026, 12, 15, tzinfo=UTC)


def pagina(texto=TRECHO, tipo="Organization", nome=NOME):
    no = json.dumps({"@type": tipo, "legalName": nome})
    return f'<html><head><script type="application/ld+json">{no}</script></head><body><p>{texto}</p></body></html>'


class Memoria:
    """Implementa só as operações dos serviços chamadas pelos passos."""

    def __init__(self):
        self.itens = {}
        self.empresas = {}
        self.unidades = {}
        self.recursos = {}
        self.fontes = {}
        self.snapshots = {}
        self.bytes = {}
        self.observacoes = {}
        self.ev = ArmazenamentoEmMemoria()
        self.falhar = None
        self.cache = {}

    def origem(self, ws, investigacao):
        if (ws, investigacao) != (WS, RUN):
            raise LookupError(MARCA)
        return self.dados

    def obter(self, chave):
        return self.itens.get(chave)

    def concluir(self, chave, item):
        assert chave not in self.itens
        self.itens[chave] = item
        if chave.passo == self.falhar:
            raise RuntimeError(MARCA)

    def resposta(self, entrada, registro_do_fit):
        return None

    def buscar_fit(self, ws, chave):
        return self.cache.get((ws, chave))

    @contextmanager
    def transacao(self):
        tabelas = [
            t
            for obj in (self, self.ev)
            for t in vars(obj).values()
            if isinstance(t, dict)
        ]
        antes = [t.copy() for t in tabelas]
        try:
            yield
        except BaseException:
            for tabela, copia in zip(tabelas, antes, strict=True):
                tabela.clear()
                tabela.update(copia)
            raise

    def inserir_company(self, ws, cid, *args):
        self.empresas[ws, cid] = asdict(Company(ws, cid, *args))
        return True

    def obter_company(self, ws, cid):
        return self.empresas.get((ws, cid))

    def listar_companies_da_raiz(self, ws, raiz):
        return [
            e
            for (w, _), e in self.empresas.items()
            if w == ws and e["cnpj_raiz"] == raiz
        ]

    def inserir_estabelecimento(self, ws, eid, cid, cnpj, *args):
        if self.obter_estabelecimento_por_cnpj(ws, cnpj):
            return False
        self.unidades[ws, eid] = asdict(Establishment(ws, eid, cid, cnpj, *args))
        return True

    def obter_estabelecimento(self, ws, eid):
        return self.unidades.get((ws, eid))

    def obter_estabelecimento_por_cnpj(self, ws, cnpj):
        return next(
            (
                u
                for (w, _), u in self.unidades.items()
                if w == ws and u["cnpj_completo"] == cnpj
            ),
            None,
        )

    def inserir_recurso(self, ws, t, v, data):
        self.recursos[ws, t, v] = asdict(ResourceIdentity(ws, t, v, data))
        return True

    def obter_recurso(self, ws, t, v):
        return self.recursos.get((ws, t, v))

    def inserir_ocorrencia(self, ws, oid, *args):
        self.fontes[ws, oid] = asdict(SourceOccurrence(ws, oid, *args))
        return True

    def obter_ocorrencia(self, ws, oid):
        return self.fontes.get((ws, oid))

    def obter_ocorrencia_por_chave(self, ws, fonte, url, run):
        return next(
            o
            for (w, _), o in self.fontes.items()
            if (w, o["fonte"], o["referencia_de_origem"], o["execucao"])
            == (ws, fonte, url, run)
        )

    def gravar_snapshot(self, ws, sid, oid, sha, conteudo, *datas):
        assert hashlib.sha256(conteudo).hexdigest() == sha
        self.snapshots[ws, sid] = asdict(
            Snapshot(ws, sid, oid, sha, len(conteudo), *datas)
        )
        self.bytes[ws, sha] = conteudo
        return True

    def obter_snapshot(self, ws, sid):
        return self.snapshots.get((ws, sid))

    def obter_snapshot_por_chave(self, ws, oid, sha):
        return next(
            s
            for (w, _), s in self.snapshots.items()
            if (w, s["occurrence_id"], s["sha256"]) == (ws, oid, sha)
        )

    def ler_conteudo(self, ws, sha):
        return self.bytes.get((ws, sha))

    def inserir_observacao(self, ws, oid, dados, data):
        chave = (ws, oid)
        nova = chave not in self.observacoes
        self.observacoes.setdefault(
            chave, dict(dados, workspace_id=ws, observation_id=oid, registrado_em=data)
        )
        return nova

    def obter_observacao(self, ws, oid):
        return self.observacoes.get((ws, oid))


def resposta_da_oferta(produto, nota, trecho=TRECHO):
    """A resposta da IA que leva à nota pedida numa oferta de dois critérios.

    10 atende os dois, 5 atende um, `"nenhum"` não atende nenhum (nota 0), `None` não responde e
    0 é a oferta proibida.
    """
    elegibilidade = "proibido" if nota == 0 else "avaliado"
    atendidos = {10: 2, 5: 1}.get(nota, 0)
    return {
        "produto": produto,
        "elegibilidade": elegibilidade,
        "motivo": "Motivo sintético",
        "evidencias": [{"trecho": trecho}] * 2 if nota == 0 else [],
        "criterios": []
        if nota in (0, None)
        else [
            {
                "numero": n,
                "situacao": "atende" if n <= atendidos else "nao_atende",
                "trecho": trecho,
                "motivo": "Motivo sintético",
            }
            for n in (1, 2)
        ],
    }


class Simulador:
    def __init__(self):
        self.eventos = []
        self.pedidos = []
        self.nota = 10
        self.trecho = TRECHO
        self.frase = "A equipe pode organizar melhor os pedidos"
        self.saldo = 1_000_000
        self.em_voo = 0

    def reservar(self, dono, maximo):
        assert dono.startswith("ana-") and not self.em_voo
        self.eventos.append(("reservar", maximo))
        if self.saldo < maximo:
            return False
        self.em_voo = maximo
        return True

    def confirmar(self, dono, gasto):
        assert 0 < gasto <= self.em_voo
        self.eventos.append(("confirmar", gasto))
        self.saldo -= gasto
        self.em_voo = 0

    def liberar(self, dono):
        assert self.em_voo
        self.eventos.append(("liberar", 0))
        self.em_voo = 0

    def fit(self, sistema, usuario):
        assert self.em_voo
        self.pedidos.append(("fit", usuario))
        return json.dumps(
            {
                "tipo_negocio": "saas",
                "potencial": {"nota": 30, "justificativa": "Equipe sintética"},
                "segmento_porte": {
                    "segmento": "Teste",
                    "porte": "micro",
                    "justificativa": "Exemplo",
                    "trecho": TRECHO,
                },
                "fit": [resposta_da_oferta(OFERTA.nome, self.nota, self.trecho)],
            }
        )

    def propor(self, sistema, usuario, esquema, *args, **kwargs):
        assert self.em_voo
        self.pedidos.append(("proposta", usuario))
        return esquema.model_validate(
            {
                "hipotese": {"texto": self.frase, "claims": ["c1"]},
                "pergunta": {
                    "texto": "Como a equipe organiza os pedidos?",
                    "claims": ["c1"],
                },
                "condicoes": [],
                "contraindicacoes": [],
            }
        )


def criar(*paginas, cnpj=CNPJ, tipo=TipoDeNegocio.SAAS, com_cadastro=False):
    arm = Memoria()
    sim = Simulador()

    def agora():
        return AGORA

    def restrita(politica):
        return politica == "restrita"

    def ler(numero):
        if not com_cadastro or numero != CNPJ:
            return None
        e = Estabelecimento(
            **estabelecimento(
                374,
                nome_empresarial=NOME + " " + CPF,
                municipio_nome=CIDADE,
                cnae_principal="6201501",
            )
        )
        return LinhaDoCadastro(e, fonte_rfb("").fonte, "2026-12")

    obs = ServicoObservacoes(arm, agora=agora)
    empresas = ServicoEmpresas(arm, agora=agora)
    ev = ServicoEvidencias(arm.ev, arm, fonte_restrita=restrita, agora=agora)
    ids = []
    for i, html in enumerate(paginas):
        fonte = obs.registrar_ocorrencia(
            WS,
            ResourceIdentity(WS, "dominio", "empresa.example", AGORA.isoformat()),
            fonte="site",
            referencia_de_origem=f"https://empresa.example/{i}",
            execucao=RUN,
            politica_fonte=FONTE_SITES,
        ).entidade
        ids.append(
            obs.registrar_snapshot(
                WS, fonte, html.encode(), capturado_em=AGORA
            ).entidade.snapshot_id
        )
    arm.dados = Origem(
        Candidato(fonte="rfb", chave="origem", cnpj=cnpj), tuple(ids), (OFERTA,), tipo
    )
    return Passos(
        WS,
        RUN,
        arm,
        empresas,
        obs,
        ev,
        ResolvedorDeEmpresas(arm, WS),
        ler,
        restrita,
        PoliticaFrescor.ler(),
        agora,
        sim,
        IA("anthropic", "simulado", sim.fit, sim.propor),
        5,
    )
