"""Dossiê sintético (#328), gravado pelos serviços da `main`. Nenhum dado real; domínios reservados."""

from datetime import timedelta
from itertools import count
from pathlib import Path

from base_sintetica import AGORA, CPF_SINTETICO, POLITICA_RESTRITA, WS

from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.evidencias import Dimensao, Natureza, ServicoEvidencias
from raio_x.execucao.ciclo import Ciclo
from raio_x.nota_do_fit import MAX_CRITERIOS, SituacaoDoCriterio, nota_do_fit
from raio_x.observacoes import ServicoObservacoes
from raio_x.oportunidades import (
    Contraindicacao,
    EntradaDaAnalise,
    FitDaOferta,
    OfertaAnalisada,
    Proposicao,
    RegistroDaProposicao,
    RegistroDoFit,
    ResultadoDoCriterio,
    ServicoOportunidades,
)

# Política que a regra de frescor sabe datar.
POLITICA = "Sites das empresas (HTTPX + lxml, Extruct)"
OFERTA = "automacao-de-processos-n8n"
ENDERECO = "https://example.com/contato"
ENDERECO_LONGO = "https://example.com/" + "caminhomuitocomprido" * 8 + "fim"
HIPOTESE = (
    'Atendimento manual <img src="https://imagem.example/x.png"> '
    "[clique](https://link.example/) https://solto.example/; são R$ 1.200,50 por mês?"
)
PERGUNTA = "<b>Como</b> vocês atendem hoje, à tarde? https://pergunta.example/"
SEGREDO = "(11) 5555-0199"


class Dossie:
    """Grava uma empresa com uma afirmação de cada estado, uma análise e a investigação."""

    def __init__(self, saida: Path, ws: str = WS, prefixo: str = "d") -> None:
        self.ws = ws
        self.arm = ArmazenamentoSqlite.abrir(pasta_do_banco(saida))
        ids = count(1)
        self._id = lambda: f"{prefixo}-{ws}-{next(ids):04d}"
        self.observacoes = ServicoObservacoes(
            self.arm.observacoes, agora=lambda: AGORA, novo_id=self._id
        )
        self.evidencias = ServicoEvidencias(
            self.arm.evidencias,
            self.arm.observacoes,
            fonte_restrita=lambda politica: politica == POLITICA_RESTRITA,
            agora=lambda: AGORA,
            novo_id=self._id,
        )
        self.empresas = ServicoEmpresas(
            self.arm.empresas, agora=lambda: AGORA, novo_id=self._id
        )
        self.ciclo = Ciclo(self.arm.execucao, agora=lambda: AGORA, gerar_id=self._id)

    def fechar(self) -> None:
        self.arm.fechar()

    def investigacao(self) -> str:
        run = self.ciclo.criar_avulsa(self.ws).investigation_run_id
        self.ciclo.iniciar(self.ws, run)
        self.ciclo.concluir(self.ws, run)
        return run

    def empresa(self, nome: str, id_: str | None = None) -> str:
        return self.empresas.registrar_company(
            self.ws, nome, company_id=id_
        ).entidade.company_id

    def ler_nome(self, company_id: str, nome: str, fonte: str) -> None:
        """Uma leitura do próprio nome, para a lista mostrar essa fonte."""
        recurso = self.empresas.registrar_recurso(
            self.ws, "dominio", "example.com"
        ).entidade
        ocorrencia = self.observacoes.registrar_ocorrencia(
            self.ws,
            recurso,
            fonte=fonte,
            referencia_de_origem=self._id(),
            execucao=self.investigacao(),
            politica_fonte=POLITICA,
        ).entidade
        snapshot = self.observacoes.registrar_snapshot(
            self.ws, ocorrencia, nome.encode(), capturado_em=AGORA
        ).entidade
        self.observacoes.registrar_observacao(
            self.ws,
            snapshot=snapshot,
            ocorrencia=ocorrencia,
            recurso=recurso,
            campo="nome_fantasia",
            valor=nome,
            versao_extracao="1",
            lido_em=AGORA,
            alvo=Alvo("company", company_id),
        )

    def ler_contato(
        self, company_id: str, campo: str, valor: str, alvo: Alvo | None = None
    ) -> None:
        """Uma leitura de contato, como a ficha da empresa mostra."""
        recurso = self.empresas.registrar_recurso(
            self.ws, "dominio", "example.com"
        ).entidade
        ocorrencia = self.observacoes.registrar_ocorrencia(
            self.ws,
            recurso,
            fonte="site",
            referencia_de_origem=self._id(),
            execucao=self.investigacao(),
            politica_fonte=POLITICA,
        ).entidade
        snapshot = self.observacoes.registrar_snapshot(
            self.ws, ocorrencia, f"{valor}".encode(), capturado_em=AGORA
        ).entidade
        self.observacoes.registrar_observacao(
            self.ws,
            snapshot=snapshot,
            ocorrencia=ocorrencia,
            recurso=recurso,
            campo=campo,
            valor=valor,
            versao_extracao="1",
            lido_em=AGORA,
            alvo=alvo or Alvo("company", company_id),
        )

    def afirmar(
        self,
        company_id: str,
        campo: str,
        valor: str,
        *,
        run: str,
        politica: str = POLITICA,
        natureza: Natureza = Natureza.FATO,
        ha_dias: int = 1,
        endereco: str = ENDERECO,
        claim_id: str | None = None,
        sem_evidencia: bool = False,
        alvo: Alvo | None = None,
        pagina: str | None = None,
    ) -> str:
        claim = self.evidencias.registrar_claim(
            self.ws,
            alvo=alvo or Alvo("company", company_id),
            campo=campo,
            valor=valor,
            dimensao=Dimensao.COMERCIAL,
            natureza=natureza,
            claim_id=claim_id or self._id(),
        ).entidade.claim_id
        if not sem_evidencia:
            self.coletar(
                company_id,
                claim,
                campo,
                valor,
                run=run,
                politica=politica,
                ha_dias=ha_dias,
                endereco=endereco,
                alvo=alvo,
                pagina=pagina,
            )
        return claim

    def coletar(
        self,
        company_id: str,
        claim: str,
        campo: str,
        valor: str,
        *,
        run: str,
        politica: str = POLITICA,
        ha_dias: int = 1,
        endereco: str = ENDERECO,
        pagina: str | None = None,
        alvo: Alvo | None = None,
    ) -> None:
        """Uma leitura que apoia o Claim; com `pagina`, a coleta seguinte dela substitui esta."""
        endereco = pagina or endereco
        recurso = self.empresas.registrar_recurso(
            self.ws, "dominio", "example.com"
        ).entidade
        ocorrencia = self.observacoes.registrar_ocorrencia(
            self.ws,
            recurso,
            fonte="site",
            referencia_de_origem=pagina or self._id(),
            execucao=run,
            politica_fonte=politica,
        ).entidade
        quando = AGORA - timedelta(days=ha_dias)
        trecho = f"{campo}: {valor}"
        snapshot = self.observacoes.registrar_snapshot(
            self.ws,
            ocorrencia,
            f"<p>{trecho} ({ha_dias})</p>".encode(),
            capturado_em=quando,
        ).entidade
        observacao = self.observacoes.registrar_observacao(
            self.ws,
            snapshot=snapshot,
            ocorrencia=ocorrencia,
            recurso=recurso,
            campo=campo,
            valor=valor,
            versao_extracao="1",
            lido_em=quando,
            alvo=alvo or Alvo("company", company_id),
        ).entidade
        evidencia = self.evidencias.registrar_evidencia(
            self.ws,
            observation_id=observacao.observation_id,
            snapshot_id=snapshot.snapshot_id,
            trecho=trecho,
            url_origem=endereco,
            tipo="observado",
            evidence_id=self._id(),
        ).entidade
        self.evidencias.vincular(self.ws, claim, evidencia.evidence_id)

    def analisar(
        self,
        company_id: str,
        claims: list[str],
        *,
        condicoes: tuple[str, ...] = (),
        contraindicacoes: tuple[Contraindicacao, ...] = (),
        criterios: tuple[tuple[str, SituacaoDoCriterio], ...] = (),
        oferta_id: str = OFERTA,
        prova: str | None = None,
        **textos: str,
    ) -> str:
        """Sem `criterios`, a análise sai como as de antes deles: nota 7 e lista vazia."""
        oferta = OfertaAnalisada(
            self.ws,
            oferta_id,
            "Automação de processos (n8n)",
            "",
            "Descrição inventada.",
            ("Critério três.", "Critério sete."),
            "v1",
        )
        alvo = Alvo("company", company_id)
        situacoes = tuple(
            self.evidencias.situacao(self.ws, c, prazo=timedelta(days=30))
            for c in claims
        )
        apoio = tuple(v.ref.evidence_id for v in situacoes[0].evidencias)
        if prova:  # a nota cita esta Evidence, ligada ou não a uma afirmação
            apoio = (prova,)
        resultados = tuple(
            ResultadoDoCriterio(t, s, None if s == "sem_informacao" else apoio[0])
            for t, s in criterios
        )
        nota = nota_do_fit([s for _, s in criterios]) if criterios else 7
        estado = "sem_dados" if nota is None else "pontuado"
        servico = ServicoOportunidades(
            self.arm.oportunidades,
            self.evidencias,
            agora=lambda: AGORA,
            novo_id=self._id,
        )
        registro = servico.registrar_analise(
            EntradaDaAnalise(
                self.ws,
                alvo,
                oferta,
                FitDaOferta(self.ws, alvo, oferta_id, estado, nota, resultados),
                situacoes,
            ),
            fit=RegistroDoFit("c" * 64, "calculado", apoio),
            proposicao=RegistroDaProposicao(
                "proposta",
                Proposicao(
                    hipotese=textos.get("hipotese", HIPOTESE),
                    pergunta=textos.get("pergunta", PERGUNTA),
                    condicoes=condicoes,
                    contraindicacoes=contraindicacoes,
                ),
                (claims[0],),
            ),
            chave_da_ia="a" * 64,
            prazo=timedelta(days=30),
        )
        vigente = servico.vigente(self.ws, alvo, oferta_id)
        assert vigente is not None, registro
        return vigente.oportunidade.oportunidade_id


# Ofertas de fábrica do Portfólio, com quantos critérios cada uma atende e não atende;
# os que faltam para o máximo ficam sem informação (#589).
OFERTAS_COM_CRITERIOS = (
    ("automacao-de-processos-n8n", 6, 4),
    ("agentes-de-ia-sob-medida", 4, 0),
    ("integracoes-crm-erp", 0, 3),
    ("producao-de-video-em-motion", 0, 0),
)


def semear_com_criterios(saida: Path) -> None:
    """Uma empresa com uma análise por oferta de fábrica, cada uma com todos os critérios."""
    d = Dossie(saida, prefixo="c")
    try:
        company = d.empresa("Dossiê com Critérios", "empresa-criterios")
        claim = d.afirmar(
            company,
            "canal_de_atendimento",
            "somente por telefone",
            run=d.investigacao(),
            endereco=ENDERECO_LONGO,
        )
        for oferta_id, atende, nao_atende in OFERTAS_COM_CRITERIOS:
            situacoes: list[SituacaoDoCriterio] = ["atende"] * atende
            situacoes += ["nao_atende"] * nao_atende
            situacoes += ["sem_informacao"] * (MAX_CRITERIOS - len(situacoes))
            d.analisar(
                company,
                [claim],
                oferta_id=oferta_id,
                criterios=tuple(
                    (f"Critério sintético {n} sobre o atendimento ao cliente", s)
                    for n, s in enumerate(situacoes, 1)
                ),
            )
    finally:
        d.fechar()


def semear_fonte_longa(saida: Path, company_id: str, nome: str) -> None:
    d = Dossie(saida, prefixo="n")
    try:
        d.ler_nome(company_id, nome, ENDERECO_LONGO)
    finally:
        d.fechar()


def semear_completa(saida: Path, nome: str = "Dossiê Exemplo") -> dict[str, str]:
    """A empresa de referência dos testes de API, de tela e E2E."""
    d = Dossie(saida)
    try:
        company = d.empresa(nome, "empresa-dossie")
        run = d.investigacao()
        ids = {"company": company, "run": run}
        ids["atendimento"] = d.afirmar(
            company, "canal_de_atendimento", "somente por telefone", run=run
        )
        ids["agenda"] = d.afirmar(
            company,
            "agendamento_online",
            "sem agenda on-line",
            run=run,
            endereco=ENDERECO_LONGO,
        )
        ids["restrito"] = d.afirmar(
            company, "telefone", SEGREDO, run=run, politica=POLITICA_RESTRITA
        )
        ids["velho"] = d.afirmar(
            company, "horario", "das 8h às 12h", run=run, ha_dias=900
        )
        ids["conflito_a"] = d.afirmar(company, "porte", "pequeno", run=run)
        ids["conflito_b"] = d.afirmar(company, "porte", "grande", run=run)
        ids["ausente"] = d.afirmar(
            company, "site_oficial", "não encontrado", run=run, sem_evidencia=True
        )
        ids["cpf"] = d.afirmar(company, "responsavel", f"CPF {CPF_SINTETICO}", run=run)
        ids["oportunidade"] = d.analisar(
            company, [ids["atendimento"], ids["agenda"], ids["restrito"]]
        )
        return ids
    finally:
        d.fechar()
