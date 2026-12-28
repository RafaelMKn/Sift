"""Leitura em lote para ligar o histórico de ganhos e perdidos às empresas (#543).

Só lê, e o número de consultas não depende do número de linhas. O banco não guarda o dono de um
domínio: `dominios_para_bloqueio` diz os domínios de cada empresa e a inversão é em memória. Use
dentro de `ExecucaoSqlite.leitura`.
"""

import json
from collections import defaultdict
from collections.abc import Callable, Collection

from raio_x.db.sqlite_base import todos
from raio_x.db.sqlite_em_lote import _ALVOS, _NA, ArmazenamentoEmLote

_ALVO_DO_ITEM = "json_extract(resultado_parcial, '$.conteudo.resolucao.alvo[{}]')"


class LeituraDoHistorico(ArmazenamentoEmLote):
    def unidades_por_cnpj(self, cnpjs: Collection[str]) -> dict[str, str]:
        """A unidade do Workspace de cada CNPJ que tem uma."""
        linhas = self._linhas(
            "SELECT cnpj_completo, establishment_id FROM establishment"  # noqa: S608
            f" WHERE workspace_id = ? AND cnpj_completo IN {_NA}",
            sorted(cnpjs),
        )
        return {x["cnpj_completo"]: x["establishment_id"] for x in linhas}

    def donos_dos_dominios(
        self, de_plataforma: Callable[[str], bool]
    ) -> dict[str, tuple[str, ...]]:
        """As empresas do Workspace donas de cada domínio."""
        linhas = self._linhas(
            "SELECT company_id FROM company WHERE workspace_id = ? ORDER BY company_id"
        )
        dominios = self.empresas.dominios_para_bloqueio(
            self.ws, [x["company_id"] for x in linhas], de_plataforma
        )
        donos: dict[str, list[str]] = defaultdict(list)
        for company_id, da_empresa in dominios.items():
            for dominio in da_empresa:
                donos[dominio].append(company_id)
        return {dominio: tuple(empresas) for dominio, empresas in donos.items()}

    def unidades_das_empresas(
        self, company_ids: Collection[str]
    ) -> dict[str, list[tuple[str, str | None]]]:
        """(unidade, CNPJ) de cada empresa pedida."""
        unidades: dict[str, list[tuple[str, str | None]]] = {c: [] for c in company_ids}
        linhas = self._linhas(
            "SELECT company_id, establishment_id, cnpj_completo FROM establishment"  # noqa: S608
            f" WHERE workspace_id = ? AND company_id IN {_NA} ORDER BY establishment_id",
            sorted(unidades),
        )
        for x in linhas:
            unidade = x["establishment_id"], x["cnpj_completo"]
            unidades[x["company_id"]].append(unidade)
        return unidades

    def empresas_das_unidades(
        self, establishment_ids: Collection[str]
    ) -> dict[str, str]:
        """A empresa de cada unidade do Workspace; id que não é de unidade fica de fora."""
        linhas = self._linhas(
            "SELECT establishment_id, company_id FROM establishment"  # noqa: S608
            f" WHERE workspace_id = ? AND establishment_id IN {_NA}",
            sorted(set(establishment_ids)),
        )
        return {x["establishment_id"]: x["company_id"] for x in linhas}

    def adiantar_claims(self, alvos: Collection[tuple[str, str]]) -> None:
        """Claims, provas e origens dos alvos, para a situação de cada um sair sem consulta."""
        self._evidencias_de(sorted(set(alvos)), set())

    def tipos_de_negocio(
        self, preparar: str, alvos: Collection[tuple[str, str]]
    ) -> dict[tuple[str, str], str]:
        """O tipo de negócio da última preparação concluída de cada alvo, quando ela o tem."""
        tipo, id_ = _ALVO_DO_ITEM.format(0), _ALVO_DO_ITEM.format(1)
        cursor = self._arm.tx.execute(
            "SELECT alvo_tipo, alvo_id, negocio FROM ("  # noqa: S608 — só constantes.
            f" SELECT {tipo} AS alvo_tipo, {id_} AS alvo_id,"
            " json_extract(resultado_parcial, '$.conteudo.tipo_negocio') AS negocio,"
            f" ROW_NUMBER() OVER (PARTITION BY {tipo}, {id_} ORDER BY rowid DESC) AS ordem"
            " FROM work_item WHERE workspace_id = ? AND acao = ? AND estado = 'concluido')"
            f" WHERE ordem = 1 AND negocio IS NOT NULL AND (alvo_tipo, alvo_id) IN {_ALVOS}",
            (self.ws, preparar, json.dumps(sorted(set(alvos)))),
        )
        return {(x["alvo_tipo"], x["alvo_id"]): x["negocio"] for x in todos(cursor)}
