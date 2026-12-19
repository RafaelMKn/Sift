"""Relatório de contagens do dry-run e da carga (#104). As chaves são as mesmas nos dois lados."""

from collections import Counter
from dataclasses import dataclass

from raio_x.migracao_beta.leitura import (
    TIPO_CONSULTA,
    TIPO_LOTE,
    TIPO_RAIZ,
    Inventario,
    classificar,
)

# O que a migração grava, por tipo. `leads` é também o número de Companies, de execuções e de
# registros legados (um de cada por Lead); `recursos` conta domínios distintos.
CHAVES_DE_CONTAGEM = (
    "lotes",
    "ofertas",
    "leads",
    "execucoes",
    "registros_legado",
    "recursos",
    "ocorrencias",
    "snapshots",
    "evidencias",
    "observacoes",
)


@dataclass(frozen=True)
class RelatorioMigracao:
    """O que a migração leu e o que ela criaria, sem ter escrito nada."""

    contagens: dict[str, int]
    nao_migra: dict[str, int]  # motivo -> quantidade do que fica só no registro legado
    leads_por_origem: dict[str, int]  # lote, consulta e raiz
    leads_por_lote: dict[str, int]
    markdown_por_layout: dict[
        str, int
    ]  # arquivos presentes no disco: `md/<id>.md` e `NNN.md` direto
    markdown_ausente_por_layout: dict[
        str, int
    ]  # informados pelo registro e ausentes (ou fora da pasta), por layout
    leads_sem_rodada: int
    pastas_de_lote_fora_do_historico: int

    def como_texto(self) -> str:
        linhas = ["Contagens previstas:"]
        linhas += [
            f"  {chave}: {self.contagens[chave]}" for chave in CHAVES_DE_CONTAGEM
        ]
        linhas.append("Leads por origem: " + _par(self.leads_por_origem))
        linhas.append("Leads por lote: " + (_par(self.leads_por_lote) or "nenhum"))
        linhas.append(
            "Markdown presente, por layout: " + _par(self.markdown_por_layout)
        )
        linhas.append(
            "Markdown ausente, por layout: " + _par(self.markdown_ausente_por_layout)
        )
        linhas.append(f"Leads sem rodada: {self.leads_sem_rodada}")
        linhas.append(
            f"Pastas em lotes/ fora do histórico (não migram): {self.pastas_de_lote_fora_do_historico}"
        )
        linhas.append("Não vira entidade (fica no registro legado):")
        linhas += [f"  {motivo}: {n}" for motivo, n in self.nao_migra.items()] or [
            "  nada"
        ]
        return "\n".join(linhas)


def _par(contagem: dict[str, int]) -> str:
    return ", ".join(f"{k}={v}" for k, v in contagem.items())


def planejar(inventario: Inventario) -> RelatorioMigracao:
    """Aplica a mesma classificação da carga a todo registro e soma o que seria criado."""
    contagens = dict.fromkeys(CHAVES_DE_CONTAGEM, 0)
    contagens["lotes"] = len(inventario.lotes)
    contagens["ofertas"] = len(inventario.ofertas)
    nao_migra: Counter[str] = Counter()
    por_origem: Counter[str] = Counter({TIPO_LOTE: 0, TIPO_CONSULTA: 0, TIPO_RAIZ: 0})
    por_lote: Counter[str] = Counter({lote.lote_id: 0 for lote in inventario.lotes})
    por_layout: Counter[str] = Counter({"md": 0, "direto": 0})
    ausentes: Counter[str] = Counter({"md": 0, "direto": 0})
    sem_rodada = 0
    recursos: set[str] = set()
    for origem in inventario.registros:
        lead = classificar(origem)
        nao_migra.update(lead.nao_migra)
        por_origem[origem.tipo_origem] += 1
        if origem.lote_id is not None:
            por_lote[origem.lote_id] += 1
        if lead.layout:
            (por_layout if lead.markdown_presente else ausentes)[lead.layout] += 1
        sem_rodada += lead.rodada_id is None
        for chave in ("leads", "execucoes", "registros_legado"):
            contagens[chave] += 1
        if lead.recurso is not None:
            contagens["ocorrencias"] += 1
            recursos.add(lead.recurso)
        if lead.conteudo is not None:
            contagens["snapshots"] += 1
        contagens["evidencias"] += len(lead.evidencias)
        contagens["observacoes"] += len(lead.contatos)
    contagens["recursos"] = len(recursos)
    if inventario.registros_extras_de_consulta:
        nao_migra["registro_extra_de_consulta"] = (
            inventario.registros_extras_de_consulta
        )
    return RelatorioMigracao(
        contagens=contagens,
        nao_migra=dict(sorted(nao_migra.items())),
        leads_por_origem=dict(por_origem),
        leads_por_lote=dict(sorted(por_lote.items())),
        markdown_por_layout=dict(por_layout),
        markdown_ausente_por_layout=dict(ausentes),
        leads_sem_rodada=sem_rodada,
        pastas_de_lote_fora_do_historico=inventario.pastas_de_lote_fora_do_historico,
    )
