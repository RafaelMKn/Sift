"""Formato do valor de cada campo do critério do ICP, conferido ao salvar na tela (#329).

`criterios_icp.ler` confere a forma `campo:operador:valor` e continua valendo para os gates. Aqui
ficam os formatos dos valores observados: valor fora deles é aceito pelos gates e nunca bate.
"""

import re

from raio_x.execucao import criterios_icp
from raio_x.verificacao_evidencia import TIPOS_NEGOCIO

__all__ = ["formato_esperado"]

# Por campo: o valor inteiro (`um_de`), o prefixo (`comeca_com`) e o texto para quem digitou.
_FORMATOS: dict[str, tuple[str, str, str]] = {
    "uf": (
        r"[A-Z]{2}",
        r"[A-Z]{1,2}",
        "Em uf, use a sigla do estado com duas letras maiúsculas, como SP.",
    ),
    "municipio_codigo": (
        r"[0-9A-Za-z]{1,16}",
        r"[0-9A-Za-z]{1,16}",
        "Em municipio_codigo, use o código do município, só letras e números (até 16).",
    ),
    "cnae_principal": (
        r"[0-9]{7}",
        r"[0-9]{1,7}",
        "Em cnae_principal, use 7 dígitos, sem ponto, como 8630503; "
        "no começa com, até 7 dígitos, sem ponto, como 8630.",
    ),
    "telefone": (
        r"[0-9]{8,15}",
        r"[0-9]{1,15}",
        "Em telefone, use só dígitos, com o código do país, como 5511900000000.",
    ),
    "email": (
        r"[^\s@A-Z]+@[^\s@A-Z]+\.[^\s@A-Z]+",
        r"[^\s@A-Z]+(@[^\s@A-Z]*)?",
        "Em email, use letras minúsculas e sem espaços, como contato@loja.example.",
    ),
    "perfil_social": (
        r"[a-z0-9_.-]+/[a-z0-9_.-]+",
        r"[a-z0-9_.-]+(/[a-z0-9_.-]*)?",
        "Em perfil_social, use a rede e o nome em minúsculas, como instagram/loja.",
    ),
}
_TIPOS = (
    f"Em tipo_negocio, use um destes: {', '.join(TIPOS_NEGOCIO)} (ou o começo de um)."
)


def formato_esperado(criterio: criterios_icp.Criterio) -> str | None:
    """A orientação quando um valor está fora do formato do campo; `None` quando todos servem."""
    if criterio.operador is criterios_icp.Operador.PRESENTE:
        return None
    prefixo = criterio.operador is criterios_icp.Operador.COMECA_COM
    if criterio.campo == "tipo_negocio":
        return None if all(_tipo(v, prefixo) for v in criterio.valores) else _TIPOS
    inteiro, comeco, texto = _FORMATOS[criterio.campo]
    padrao = re.compile(comeco if prefixo else inteiro)
    return None if all(map(padrao.fullmatch, criterio.valores)) else texto


def _tipo(valor: str, prefixo: bool) -> bool:
    if prefixo:
        return any(t.startswith(valor) for t in TIPOS_NEGOCIO)
    return valor in TIPOS_NEGOCIO
