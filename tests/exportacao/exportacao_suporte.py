"""Banco SQLite sintético para os testes da entrega de uma lista (#331). Nenhum dado real."""

import shutil
from datetime import UTC, datetime, timedelta
from itertools import count
from pathlib import Path

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.evidencias import Dimensao, Natureza, ServicoEvidencias
from raio_x.execucao.analise import fonte_restrita_por_politica
from raio_x.exportar import (
    Exportacoes,
    Finalidade,
    Unidade,
    colocacoes_do_ranking,
)
from raio_x.frescor import PoliticaFrescor
from raio_x.listas.servico import ListasGravadas
from raio_x.observacoes import ServicoObservacoes
from raio_x.oportunidades import (
    EntradaDaAnalise,
    FitDaOferta,
    OfertaAnalisada,
    Proposicao,
    RegistroDaProposicao,
    RegistroDoFit,
    ResultadoDoCriterio,
    ServicoOportunidades,
)
from raio_x.qualificacao import (
    CriterioAvaliado,
    Dado,
    DadoDeFit,
    DadoDeIcp,
    EntradaDaQualificacao,
    HistoricoDeQualificacoes,
    Icp,
    QualificationPolicy,
    Referencia,
    TipoDeReferencia,
)
from raio_x.ranking import HistoricoDeRankings

WS_A, WS_B = "ws-a", "ws-b"
# Com fração, como o relógio de produção grava.
INICIO = datetime(2026, 1, 15, 12, 0, 0, 123456, tzinfo=UTC)
PRAZO = timedelta(days=10)
VALIDADE = timedelta(days=60)
OFERTA = "oferta-1"
SITE = "Sites das empresas (HTTPX + lxml, Extruct)"
VEDADA = "Google Maps"
TELEFONE, EMAIL = "(11) 5555-0101", "contato@example.com"
VALORES = {
    "cadastro": "cadastro ativo",
    "telefone": TELEFONE,
    "email": EMAIL,
    "cnae_principal": "4721-1/02",
    "canal_de_atendimento": "atende somente no balcão",
}
PAGINA = "".join(f"<p>{v}</p>" for v in VALORES.values())


def sha(texto: str) -> str:
    import hashlib

    return hashlib.sha256(texto.encode()).hexdigest()


class Banco:
    """Um banco com os serviços de verdade e um relógio que só anda quando mandado."""

    def __init__(self, pasta: Path, prefixo: str = "x") -> None:
        self.pasta = pasta
        self.arm = ArmazenamentoSqlite.abrir(pasta)
        self.agora = INICIO
        ids = count(1)

        def novo_id() -> str:
            return f"{prefixo}-{next(ids)}"

        def relogio() -> datetime:
            return self.agora

        self.evidencias = ServicoEvidencias(
            self.arm.evidencias,
            self.arm.observacoes,
            fonte_restrita=fonte_restrita_por_politica,
            agora=relogio,
        )
        self.qualificacoes = HistoricoDeQualificacoes(
            self.arm.qualificacoes, self.atuais, agora=relogio, novo_id=novo_id
        )
        self.oportunidades = ServicoOportunidades(
            self.arm.oportunidades, self.evidencias, agora=relogio, novo_id=novo_id
        )
        self.listas = ListasGravadas(
            self.arm.listas,
            vigente=self.qualificacoes.vigente,
            contatos=lambda ws, alvo: None,
            agora=relogio,
            novo_id=novo_id,
        )
        self.rankings = HistoricoDeRankings(
            self.arm.rankings, agora=relogio, novo_id=novo_id
        )
        self.exportacoes = Exportacoes(
            self.arm.exportacoes,
            empresas=self.arm.empresas,
            evidencias=self.evidencias,
            frescor=PoliticaFrescor.ler(),
            fonte_restrita=fonte_restrita_por_politica,
            vigente=self.qualificacoes.vigente,
            analise=self.oportunidades.vigente,
            bloqueios=self.bloqueios,
            colocacoes=colocacoes_do_ranking(self.rankings),
            agora=relogio,
            novo_id=novo_id,
        )

    def bloqueios(self, ws: str):
        return [g.bloqueio for g in self.listas.historico_de_bloqueios(ws)]

    def alvo(self, ws: str = WS_A, nome: str = "empresa") -> Alvo:
        return Alvo("company", f"{nome}-{ws}")

    def unidade(self, ws: str = WS_A, nome: str = "empresa") -> Unidade:
        return Unidade(self.alvo(ws, nome), OFERTA)

    def atuais(self, ws, citadas):
        for ref in citadas:
            if ref.tipo is TipoDeReferencia.EVIDENCE:
                lida = self.evidencias.obter_evidencia(ws, ref.id)
                yield Referencia(ref.tipo, ref.id, sha(lida.trecho))
            else:
                valor = self.evidencias.valor_vigente(ws, ref.id)
                yield Referencia(ref.tipo, ref.id, sha(valor))

    # ------------------------------------------------------------------ semeadura
    def semear(self, ws: str = WS_A, nome: str = "empresa", **trocas) -> Alvo:
        """Uma Company acionável, com contatos de site e uma análise. Com `unidade=True`, o alvo de
        tudo é uma unidade dela.

        `trocas`: `dominio` do site, `valores` (campo -> valor), `politicas` (campo -> política de fonte) e
        `razao` (nome da empresa), `cnpj_raiz`, `proposicao` (hipótese e pergunta), `criterios` (resultado por
        critério na análise, com nota 7), `citar_tudo` (a análise cita todo Claim do alvo) e `ultimo` (campo com
        o trecho coletado por último).
        """
        alvo = self.alvo(ws, nome)
        valores = VALORES | trocas.get("valores", {})
        politicas = trocas.get("politicas", {})
        dominio = trocas.get("dominio", "example.com")
        empresas = ServicoEmpresas(self.arm.empresas, novo_id=lambda: "sem-uso")
        observacoes = ServicoObservacoes(self.arm.observacoes)
        empresas.registrar_company(
            ws,
            trocas.get("razao", "Padaria Sintética"),
            cnpj_raiz=trocas.get("cnpj_raiz"),
            company_id=alvo.id,
        )
        if trocas.get("unidade"):
            unidade = f"loja-{alvo.id}"
            self.arm.empresas.inserir_estabelecimento(
                ws, unidade, alvo.id, None, None, self.agora.isoformat()
            )
            alvo = Alvo("establishment", unidade)
        recurso = empresas.registrar_recurso(ws, "dominio", dominio).entidade
        pagina = "".join(f"<p>{v}</p>" for v in valores.values()).encode()
        snapshots, ocorrencias = {}, {}
        for politica in {SITE, *politicas.values()}:
            ocorrencia = observacoes.registrar_ocorrencia(
                ws,
                recurso,
                fonte="site",
                referencia_de_origem=f"https://{dominio}/",
                execucao=f"exec-{nome}-{politica[:6]}",
                politica_fonte=politica,
            ).entidade
            snapshot = observacoes.registrar_snapshot(
                ws, ocorrencia, pagina, capturado_em=self.agora
            ).entidade
            snapshots[politica], ocorrencias[politica] = snapshot, ocorrencia
            observacoes.registrar_observacao(
                ws,
                snapshot=snapshot,
                ocorrencia=ocorrencia,
                recurso=recurso,
                campo="cadastro",
                valor=valores["cadastro"],
                versao_extracao="v1",
                lido_em=self.agora,
                alvo=alvo,
            )
        ordem = sorted(valores, key=lambda c: c == trocas.get("ultimo"))
        for campo in ordem:
            valor = valores[campo]
            if campo == trocas.get("ultimo"):
                self.agora += timedelta(seconds=1)
                snapshots = {
                    p: observacoes.registrar_snapshot(
                        ws,
                        ocorrencias[p],
                        pagina,
                        capturado_em=self.agora,
                    ).entidade
                    for p in snapshots
                }
            claim_id = f"{alvo.id}-{campo}"
            self.evidencias.registrar_claim(
                ws,
                alvo=alvo,
                campo=campo,
                valor=valor,
                dimensao=Dimensao.COMERCIAL,
                natureza=Natureza.FATO,
                claim_id=claim_id,
            )
            self.evidencias.registrar_evidencia(
                ws,
                snapshot_id=snapshots[politicas.get(campo, SITE)].snapshot_id,
                trecho=valor,
                url_origem=f"https://{dominio}/",
                tipo="observado",
                evidence_id=f"ev-{claim_id}",
            )
            self.evidencias.vincular(ws, claim_id, f"ev-{claim_id}")
        self.ativar(ws)
        self.analisar(
            ws,
            alvo,
            trocas.get("proposicao"),
            citar=tuple(valores)
            if trocas.get("citar_tudo")
            else ("canal_de_atendimento",),
            criterios=trocas.get("criterios", ()),
        )
        self.qualificar(ws, alvo)
        return alvo

    def ativar(self, ws: str) -> None:
        if self.qualificacoes.icp_ativo(ws) is not None:
            return
        self.arm.execucao.inserir_execucao(
            ws, "avulsa", "avulsa", None, INICIO.isoformat()
        )
        self.qualificacoes.gravar_icp(Icp(ws, "icp-1", 1, ("tem-telefone",), (), ()))
        self.qualificacoes.ativar_icp(ws, "icp-1", 1, autor="Pessoa")
        self.qualificacoes.gravar_politica(QualificationPolicy(ws, "pol-1", 1, 7))
        self.qualificacoes.ativar_politica(ws, "pol-1", 1, autor="Pessoa")

    def analisar(
        self,
        ws: str,
        alvo: Alvo,
        proposicao: Proposicao | None = None,
        *,
        citar: tuple[str, ...] = ("canal_de_atendimento",),
        criterios: tuple[ResultadoDoCriterio, ...] = (),
    ):
        claim_id = f"{alvo.id}-canal_de_atendimento"
        citados = tuple(f"{alvo.id}-{campo}" for campo in citar)
        texto = proposicao or Proposicao(
            hipotese="Atendimento manual.", pergunta="Como atendem hoje?"
        )
        oferta = OfertaAnalisada(
            ws, OFERTA, "Oferta Sintética", "", "Inventada.", ("Três.", "Sete."), "v1"
        )
        entrada = EntradaDaAnalise(
            ws,
            alvo,
            oferta,
            FitDaOferta(ws, alvo, OFERTA, "pontuado", 7, criterios),
            tuple(self.evidencias.situacao(ws, i, prazo=VALIDADE) for i in citados),
        )
        return self.oportunidades.registrar_analise(
            entrada,
            fit=RegistroDoFit("c" * 64, "calculado", (f"ev-{claim_id}",)),
            proposicao=RegistroDaProposicao("proposta", texto, citados),
            chave_da_ia="a" * 64,
            prazo=VALIDADE,
        )

    def qualificar(
        self,
        ws: str = WS_A,
        alvo: Alvo | None = None,
        *,
        valida_ate: datetime | None = None,
        **trocas,
    ):
        """Qualifica com os oito gates passando, salvo o que for trocado."""
        alvo = alvo or self.alvo(ws)

        def claim(campo: str) -> Referencia:
            claim_id = f"{alvo.id}-{campo}"
            marca = sha(self.evidencias.valor_vigente(ws, claim_id))
            return Referencia(TipoDeReferencia.CLAIM, claim_id, marca)

        def dado(*campos: str) -> Dado:
            return Dado(OFERTA, True, tuple(claim(c) for c in campos))

        trecho = self.evidencias.obter_evidencia(
            ws, f"ev-{alvo.id}-canal_de_atendimento"
        )
        dados = {
            "identidade": dado("cadastro"),
            "cadastro_ativo": dado("cadastro"),
            "icp": DadoDeIcp(
                OFERTA, (CriterioAvaliado("tem-telefone", True, (claim("telefone"),)),)
            ),
            "fit": DadoDeFit(
                OFERTA,
                7,
                (
                    Referencia(
                        TipoDeReferencia.EVIDENCE,
                        trecho.evidence_id,
                        sha(trecho.trecho),
                    ),
                ),
            ),
            "oportunidade": dado("canal_de_atendimento"),
            "contato": dado("telefone", "email"),
            "abordagem": dado("canal_de_atendimento"),
            "bloqueios": Dado(OFERTA, True),
        }
        entrada = EntradaDaQualificacao(
            workspace_id=ws, alvo=alvo, oferta_id=OFERTA, **(dados | trocas)
        )
        return self.qualificacoes.qualificar(
            entrada,
            self.qualificacoes.icp_ativo(ws),
            self.qualificacoes.politica_ativa(ws),
            valida_ate=valida_ate or self.agora + VALIDADE,
            investigation_run_id="avulsa",
        )

    # ------------------------------------------------------------------ usos
    def gerar(self, *unidades: Unidade, ws: str = WS_A):
        return self.exportacoes.gerar(
            ws,
            unidades or (self.unidade(ws),),
            finalidade=Finalidade.PROSPECCAO_COMERCIAL,
            autor="Pessoa",
        )

    def contar(self, tabela: str) -> int:
        return int(
            self.arm.tx.execute(f"SELECT count(*) FROM {tabela}").fetchone()[0]  # noqa: S608 — nome fixo do teste.
        )


def copiar(origem: Path, destino: Path) -> Banco:
    shutil.copytree(origem, destino)
    return Banco(destino)
