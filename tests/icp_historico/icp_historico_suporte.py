"""Cenário sintético do serviço do histórico de ganhos e perdidos (#543)."""

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from itertools import count
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from catalogo_sintetico import FONTE_RFB, estabelecimento

from raio_x import catalogo
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.evidencias import Dimensao, Natureza, ServicoEvidencias
from raio_x.execucao import cadastro
from raio_x.execucao.analise_modelo import Passo
from raio_x.execucao.historico_icp import HistoricoDoIcp
from raio_x.observacoes import ServicoObservacoes
from raio_x.qualificacao import HistoricoDeQualificacoes, Icp

WS = "ws-sintetico"
AGORA = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
SITE = "Sites das empresas (HTTPX + lxml, Extruct)"
PLATAFORMA = "example.org"
PARAMETROS = SimpleNamespace(
    versao="h1",
    hipotese=True,
    parametros=SimpleNamespace(
        minimo_amostra=2, topo=3, maximo_de_linhas=10, limite_de_tokens=500
    ),
)


def de_plataforma(url: str) -> bool:
    return PLATAFORMA in url


def csv(*linhas: str, cabecalho: str = "cnpj,site,resultado,oferta,data") -> bytes:
    return "\n".join((cabecalho, *linhas)).encode()


@dataclass
class Validador:
    """No lugar de `validar_versao` (#542): guarda o que o serviço passou."""

    chamadas: list[dict[str, Any]] = field(default_factory=list)

    def __call__(
        self, historico: Any, observados: Any, **pedido: Any
    ) -> SimpleNamespace:
        self.chamadas.append(
            {"historico": historico, "observados": observados, **pedido}
        )
        grupo = SimpleNamespace(
            total=0,
            passam=0,
            barrados=0,
            sem_dado=0,
            com_posicao=None,
            no_topo=None,
        )
        return SimpleNamespace(
            workspace_id=pedido["workspace_id"],
            oferta=pedido.get("oferta"),
            ganhos=grupo,
            perdidos=grupo,
            aviso=None,
        )


class Cenario:
    """Um Workspace num banco novo e um catálogo público, montados à mão."""

    def __init__(self, raiz: Path) -> None:
        self.pasta = raiz / "banco"
        self.raiz_do_catalogo = raiz / "catalogo"
        self.arm = ArmazenamentoSqlite.abrir(self.pasta)
        self._ids = count(1)
        self.empresas = ServicoEmpresas(
            self.arm.empresas, agora=self.agora, novo_id=self.novo_id
        )
        self.observacoes = ServicoObservacoes(
            self.arm.observacoes, agora=self.agora, novo_id=self.novo_id
        )
        self.evidencias = ServicoEvidencias(
            self.arm.evidencias,
            self.arm.observacoes,
            fonte_restrita=lambda _: False,
            agora=self.agora,
            novo_id=self.novo_id,
        )
        self.validador = Validador()

    def agora(self) -> datetime:
        return AGORA

    def novo_id(self) -> str:
        return f"id-{next(self._ids)}"

    # ------------------------------------------------------------------ serviço
    def servico(
        self,
        *,
        catalogo_ligado: bool = True,
        ofertas: Iterable[Any] = (),
        **troca: Any,
    ) -> HistoricoDoIcp:
        abrir_catalogo: Callable[[], Any] | None = None
        if catalogo_ligado:
            abrir_catalogo = lambda: catalogo.abrir(self.raiz_do_catalogo)  # noqa: E731
        campos: dict[str, Any] = {
            "workspace_id": WS,
            "abrir": lambda: ArmazenamentoSqlite.abrir(self.pasta),
            "parametros": PARAMETROS,
            "validar": self.validador,
            "de_plataforma": de_plataforma,
            "ofertas": lambda: tuple(ofertas),
            "catalogo": abrir_catalogo,
            "agora": self.agora,
            "novo_id": self.novo_id,
        }
        return HistoricoDoIcp(**{**campos, **troca})

    def publicar(self, *registros: dict[str, Any]) -> None:
        catalogo.publicar(
            self.raiz_do_catalogo,
            estabelecimentos=registros,
            fonte_estabelecimentos=FONTE_RFB,
        )

    # ------------------------------------------------------------------ empresas
    def empresa(self, id_: str, *, workspace: str = WS) -> Alvo:
        self.empresas.registrar_company(workspace, f"Empresa {id_}", company_id=id_)
        return Alvo("company", id_)

    def unidade(
        self, id_: str, *, empresa: str, cnpj: str | None = None, workspace: str = WS
    ) -> Alvo:
        self.empresas.registrar_estabelecimento(
            workspace, empresa, establishment_id=id_, cnpj_completo=cnpj
        )
        return Alvo("establishment", id_)

    def _pagina_lida(
        self,
        tipo: str,
        recurso: str,
        pagina: str,
        conteudo: str,
        *,
        fonte: str = SITE,
        workspace: str = WS,
    ) -> tuple[Any, Any, Any]:
        identidade = self.empresas.registrar_recurso(workspace, tipo, recurso).entidade
        ocorrencia = self.observacoes.registrar_ocorrencia(
            workspace,
            identidade,
            fonte=fonte,
            referencia_de_origem=pagina,
            execucao="avulsa",
            politica_fonte=fonte,
        ).entidade
        snapshot = self.observacoes.registrar_snapshot(
            workspace, ocorrencia, conteudo.encode(), capturado_em=AGORA
        ).entidade
        return identidade, ocorrencia, snapshot

    def dominio_da(self, empresa: Alvo, dominio: str, *, workspace: str = WS) -> None:
        """O domínio vira recurso da empresa por uma observação que a tem como alvo."""
        recurso, ocorrencia, snapshot = self._pagina_lida(
            "dominio",
            dominio,
            f"https://{dominio}/",
            f"<p>{dominio}</p>",
            workspace=workspace,
        )
        self.observacoes.registrar_observacao(
            workspace,
            snapshot=snapshot,
            ocorrencia=ocorrencia,
            recurso=recurso,
            campo="dominio",
            valor=dominio,
            versao_extracao="teste-1",
            lido_em=AGORA,
            alvo=empresa,
        )

    # ------------------------------------------------------------------ valores
    def cadastro(
        self, unidade: Alvo, cnpj: str, *, mes: str = "2026-12", **campos: Any
    ) -> None:
        """Os campos da RFB como o produto grava; `mes` decide se ainda estão no prazo."""
        registro = estabelecimento(0, cnpj=cnpj, **campos)
        registro["cnaes_secundarios"] = tuple(registro["cnaes_secundarios"])
        linha = cadastro.LinhaDoCadastro(
            catalogo.Estabelecimento(**registro), FONTE_RFB.fonte, mes
        )
        resultado = cadastro.registrar(
            workspace_id=WS,
            alvo=unidade,
            execucao=f"cadastro-{mes}",
            ler_cadastro=lambda _: linha,
            empresas=self.empresas,
            observacoes=self.observacoes,
            evidencias=self.evidencias,
            fonte_restrita=lambda _: False,
            transacao=self.arm.execucao.transacao,
            agora=self.agora,
        )
        assert resultado.situacao == cadastro.SituacaoDoCadastro.REGISTRADO

    def claim_do_site(
        self,
        alvo: Alvo,
        campo: str,
        valor: str,
        *,
        dominio: str | None = None,
        pagina: str | None = None,
        fonte: str = SITE,
    ) -> None:
        """Claim sustentado por uma página lida; com `dominio`, leva o domínio ao alvo."""
        endereco = f"https://example.net/{alvo.id}/{campo}"
        tipo, recurso = "url_canonica", endereco
        if dominio is not None:
            endereco, tipo, recurso = f"https://{dominio}/", "dominio", dominio
        pagina = pagina or endereco
        trecho = f"Dado sintético do site: {valor}"
        _, _, snapshot = self._pagina_lida(
            tipo, recurso, pagina, f"<p>{trecho}</p>", fonte=fonte
        )
        claim_id = self.novo_id()
        self.evidencias.registrar_claim(
            WS,
            alvo=alvo,
            campo=campo,
            valor=valor,
            dimensao=Dimensao.COMERCIAL,
            natureza=Natureza.FATO,
            claim_id=claim_id,
        )
        self.evidencias.registrar_evidencia(
            WS,
            snapshot_id=snapshot.snapshot_id,
            trecho=trecho,
            url_origem=pagina,
            tipo="observado",
            evidence_id=f"evidencia-{claim_id}",
        )
        self.evidencias.vincular(WS, claim_id, f"evidencia-{claim_id}")

    def preparacao(
        self,
        alvo: Alvo,
        tipo_de_negocio: str | None,
        *,
        estado: str = "concluido",
        workspace: str = WS,
    ) -> None:
        """Um item de preparação de análise como o que a fila grava."""
        run = self.novo_id()
        self.arm.execucao.inserir_execucao(
            workspace, run, "avulsa", None, AGORA.isoformat()
        )
        resultado = {
            "conteudo": {
                "resolucao": {"alvo": [alvo.tipo, alvo.id]},
                "tipo_negocio": tipo_de_negocio,
            }
        }
        with self.arm.execucao.transacao():
            self.arm.tx.execute(
                "INSERT INTO work_item (workspace_id, work_item_id, investigation_run_id,"
                " acao, recurso, escopo, estado, tentativas, limite_tentativas,"
                " resultado_parcial, criado_em, atualizado_em)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, 0, 1, ?, ?, ?)",
                (
                    workspace,
                    self.novo_id(),
                    run,
                    Passo.PREPARAR.value,
                    "analise",
                    "sintetico",
                    estado,
                    json.dumps(resultado),
                    AGORA.isoformat(),
                    AGORA.isoformat(),
                ),
            )

    # ------------------------------------------------------------------ ICP
    def icp(
        self,
        *obrigatorios: str,
        impeditivos: tuple[str, ...] = (),
        versao: int = 1,
    ) -> None:
        historico = HistoricoDeQualificacoes(
            self.arm.qualificacoes,
            lambda *_: None,  # só grava versão; não qualifica
            agora=self.agora,
        )
        historico.gravar_icp(
            Icp(WS, "icp", versao, obrigatorios, impeditivos=impeditivos)
        )

    def testar(
        self,
        servico: HistoricoDoIcp,
        oferta: str | None = None,
        *,
        versao: int = 1,
    ) -> dict[str, Any]:
        """Roda o teste e devolve o que o serviço passou para a conta."""
        servico.testar(versao, oferta)
        return self.validador.chamadas[-1]
