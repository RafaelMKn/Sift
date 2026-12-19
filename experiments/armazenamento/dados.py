"""Gerador determinístico de estabelecimentos sintéticos para o spike de armazenamento (#10).

Cada registro é uma função pura de (semente, índice): o mesmo par gera sempre os
mesmos bytes, sem depender da ordem de geração nem de `random`. Não há dado
pessoal: CNPJs com dígitos verificadores propositalmente inválidos, nomes e
endereços montados a partir de listas fixas e domínios sob `example.test`.
"""

from __future__ import annotations

import csv
import hashlib
from collections.abc import Iterator
from dataclasses import astuple, dataclass, fields
from pathlib import Path

WORKSPACE = "ws-sintetico"
FONTE = "rfb-sintetica"
VERSAO_FONTE = "2026-12-sintetica"

# Pesos aproximados por UF para concentrar volume como num recorte real.
UFS = (
    ("SP", 22),
    ("MG", 10),
    ("RJ", 8),
    ("PR", 6),
    ("RS", 6),
    ("SC", 5),
    ("BA", 5),
    ("GO", 4),
    ("PE", 4),
    ("CE", 4),
    ("DF", 3),
    ("ES", 3),
    ("PA", 3),
    ("MT", 2),
    ("MS", 2),
    ("AM", 2),
    ("MA", 2),
    ("PB", 2),
    ("RN", 2),
    ("AL", 1),
    ("PI", 1),
    ("SE", 1),
    ("RO", 1),
    ("TO", 1),
    ("AC", 1),
    ("AP", 1),
    ("RR", 1),
)
_UFS_PONDERADAS = tuple(uf for uf, peso in UFS for _ in range(peso))
MUNICIPIOS_POR_UF = 40

# Códigos no formato de subclasse CNAE (7 dígitos), usados só como rótulo.
CNAES = (
    "4781400",
    "4712100",
    "5611201",
    "4751201",
    "4530703",
    "4744001",
    "4771701",
    "9602501",
    "4723700",
    "4520001",
    "5611203",
    "4789099",
    "8599604",
    "4772500",
    "4761003",
    "4755502",
    "4782201",
    "4759899",
    "4729699",
    "4774100",
    "6201501",
    "7319002",
    "8211300",
    "4930202",
)
SITUACOES = ("ATIVA",) * 17 + ("BAIXADA", "INAPTA", "SUSPENSA")
PALAVRAS = (
    "Aurora",
    "Bosque",
    "Cedro",
    "Delta",
    "Estrela",
    "Faro",
    "Granito",
    "Horizonte",
    "Ipê",
    "Jade",
    "Lume",
    "Marés",
    "Nascente",
    "Orla",
    "Prisma",
    "Quartzo",
    "Rumo",
    "Safira",
    "Trilha",
    "Vértice",
)
RAMOS = ("Comércio", "Serviços", "Distribuidora", "Ateliê", "Mercado", "Oficina")
CAMPOS_OBSERVADOS = ("site", "categoria", "situacao")


@dataclass(frozen=True, slots=True)
class Estabelecimento:
    workspace_id: str
    cnpj: str
    cnpj_raiz: str
    razao_social: str
    nome_fantasia: str
    cnae_principal: str
    uf: str
    municipio_codigo: str
    municipio_nome: str
    bairro: str
    logradouro: str
    numero: str
    cep: str
    situacao: str
    data_inicio: str
    dominio: str
    fonte: str
    versao_fonte: str


COLUNAS = tuple(campo.name for campo in fields(Estabelecimento))


@dataclass(frozen=True, slots=True)
class Observacao:
    workspace_id: str
    cnpj: str
    campo: str
    valor: str
    origem: str
    politica: str
    versao: str
    observado_em: str


def _bytes(semente: int, chave: str) -> bytes:
    return hashlib.blake2b(f"{semente}:{chave}".encode(), digest_size=32).digest()


def _escolher(opcoes: tuple[str, ...], valor: int) -> str:
    return opcoes[valor % len(opcoes)]


def _digitos_invalidos(base12: str) -> str:
    """Calcula os DVs reais e os desloca em 1: o CNPJ nunca é válido."""
    pesos1 = (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
    pesos2 = (6, *pesos1)
    soma1 = sum(int(d) * p for d, p in zip(base12, pesos1, strict=True))
    dv1 = 0 if soma1 % 11 < 2 else 11 - soma1 % 11
    soma2 = sum(int(d) * p for d, p in zip(base12 + str(dv1), pesos2, strict=True))
    dv2 = 0 if soma2 % 11 < 2 else 11 - soma2 % 11
    return f"{(dv1 + 1) % 10}{dv2}"


def _filiais(semente: int, empresa: int) -> int:
    """80% das empresas têm só a matriz; as demais têm de 2 a 5 unidades."""
    b = _bytes(semente, f"empresa:{empresa}")
    return 1 if b[0] % 10 < 8 else 2 + b[1] % 4


def _estabelecimento(semente: int, empresa: int, ordem: int) -> Estabelecimento:
    b = _bytes(semente, f"estab:{empresa}:{ordem}")
    e = _bytes(semente, f"empresa-nome:{empresa}")
    raiz = f"9{empresa:07d}"
    base12 = f"{raiz}{ordem:04d}"
    uf = _escolher(_UFS_PONDERADAS, int.from_bytes(b[0:2]))
    mun = b[2] % MUNICIPIOS_POR_UF
    nome = f"{_escolher(PALAVRAS, e[0])} {_escolher(PALAVRAS, e[1])}"
    ano = 1990 + b[8] % 36
    tem_site = b[9] % 10 < 4
    return Estabelecimento(
        workspace_id=WORKSPACE,
        cnpj=base12 + _digitos_invalidos(base12),
        cnpj_raiz=raiz,
        razao_social=f"{_escolher(RAMOS, e[2])} {nome} Sintética {empresa:07d} Ltda",
        nome_fantasia=f"{nome} {ordem}",
        cnae_principal=_escolher(CNAES, int.from_bytes(b[3:5])),
        uf=uf,
        municipio_codigo=f"{uf}{mun:03d}",
        municipio_nome=f"Município Sintético {uf}-{mun:03d}",
        bairro=f"Bairro {_escolher(PALAVRAS, b[5])}",
        logradouro=f"Rua {_escolher(PALAVRAS, b[6])} {_escolher(PALAVRAS, b[7])}",
        numero=str(1 + int.from_bytes(b[10:12]) % 3000),
        cep=f"99{int.from_bytes(b[12:15]) % 1_000_000:06d}",
        situacao=_escolher(SITUACOES, b[15]),
        data_inicio=f"{ano:04d}-{1 + b[16] % 12:02d}-{1 + b[17] % 28:02d}",
        dominio=f"empresa{empresa:07d}.example.test" if tem_site else "",
        fonte=FONTE,
        versao_fonte=VERSAO_FONTE,
    )


def estabelecimentos(total: int, semente: int) -> Iterator[Estabelecimento]:
    """Gera `total` estabelecimentos; matriz e filiais compartilham a raiz."""
    gerados = 0
    empresa = 0
    while gerados < total:
        for ordem in range(1, _filiais(semente, empresa) + 1):
            if gerados == total:
                return
            yield _estabelecimento(semente, empresa, ordem)
            gerados += 1
        empresa += 1


def observacoes(estab: Estabelecimento, observado_em: str) -> list[Observacao]:
    """Três observações de campo por estabelecimento, com origem e política."""
    valores = {
        "site": estab.dominio,
        "categoria": estab.cnae_principal,
        "situacao": estab.situacao,
    }
    return [
        Observacao(
            workspace_id=estab.workspace_id,
            cnpj=estab.cnpj,
            campo=campo,
            valor=valores[campo],
            origem=estab.fonte,
            politica="fonte_oficial",
            versao=estab.versao_fonte,
            observado_em=observado_em,
        )
        for campo in CAMPOS_OBSERVADOS
    ]


def linhas(registros: list[Estabelecimento]) -> list[tuple[str, ...]]:
    return [astuple(r) for r in registros]


def gravar_csv(registros: list[Estabelecimento], destino: Path) -> str:
    """Grava o CSV de staging e devolve o SHA-256 do arquivo."""
    with destino.open("w", encoding="utf-8", newline="") as arquivo:
        escritor = csv.writer(arquivo, lineterminator="\n")
        escritor.writerow(COLUNAS)
        escritor.writerows(linhas(registros))
    return hashlib.sha256(destino.read_bytes()).hexdigest()


def texto_snapshot(semente: int, indice: int, duplicatas: int) -> str:
    """Markdown sintético de 8 a 24 parágrafos; parte dos índices repete o anterior.

    Repete quando o 1º byte do hash do índice é múltiplo de `duplicatas`.
    """
    b = _bytes(semente, f"snapshot:{indice}")
    origem = indice - 1 if indice and b[0] % duplicatas == 0 else indice
    c = _bytes(semente, f"snapshot-corpo:{origem}")
    paragrafos = 8 + c[0] % 17
    corpo = [f"# Página sintética {origem:06d}", ""]
    for p in range(paragrafos):
        d = _bytes(semente, f"par:{origem}:{p}")
        frase = " ".join(_escolher(PALAVRAS, x) for x in d[:24])
        corpo.append(f"{frase}. Contato em https://loja{origem:06d}.example.test/{p}.")
        corpo.append("")
    return "\n".join(corpo)
