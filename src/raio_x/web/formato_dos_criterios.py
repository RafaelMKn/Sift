"""Formato do valor de cada campo do critério do ICP, conferido ao salvar e ativar na tela (#329).

`criterios_icp.ler` confere a forma `campo:operador:valor` e continua valendo para os gates. Aqui
ficam os formatos dos valores observados (valor fora deles é aceito pelos gates e nunca bate) e o
limite que impede um contato inteiro num critério (#477).
"""

import re

from raio_x.execucao import criterios_icp
from raio_x.verificacao_evidencia import TIPOS_NEGOCIO

__all__ = ["formato_esperado"]

# Um telefone tem 8 dígitos ou mais: com até 7 por valor, nenhum cabe num critério.
_MAX_DIGITOS = 7
# Por campo: o valor inteiro (`um_de`; `None` quando o campo não aceita), o prefixo (`comeca_com`)
# e o texto para quem digitou.
_FORMATOS: dict[str, tuple[str | None, str, str]] = {
    "uf": (
        r"[A-Z]{2}",
        r"[A-Z]{1,2}",
        "Em uf, use a sigla do estado com duas letras maiúsculas, como SP.",
    ),
    "municipio_codigo": (
        r"[0-9A-Za-z]{1,16}",
        r"[0-9A-Za-z]{1,16}",
        "Em municipio_codigo, use o código do município, só letras e números "
        "(até 16, com até 7 dígitos).",
    ),
    "cnae_principal": (
        r"[0-9]{7}",
        r"[0-9]{1,7}",
        "Em cnae_principal, use 7 dígitos, sem ponto, como 8630503; "
        "no começa com, até 7 dígitos, sem ponto, como 8630.",
    ),
    "telefone": (
        None,
        r"[0-9]{1,4}",
        "Em telefone, use presente ou comeca_com com 1 a 4 dígitos (país e DDD), "
        "como telefone:comeca_com:5521.",
    ),
    "email": (
        None,
        r"[^\s@A-Z]+@?",
        "Em email, use presente ou comeca_com só com a parte antes do @, em letras minúsculas, "
        "sem espaços e com até 7 dígitos, como contato@.",
    ),
    "perfil_social": (
        r"[a-z0-9_.-]+/[a-z0-9_.-]+",
        r"[a-z0-9_.-]+(/[a-z0-9_.-]*)?",
        "Em perfil_social, use a rede e o nome em minúsculas, com até 7 dígitos, "
        "como instagram/loja.",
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
    padrao = comeco if prefixo else inteiro
    if padrao is None:
        return texto
    return None if all(_serve(v, padrao) for v in criterio.valores) else texto


def _serve(valor: str, padrao: str) -> bool:
    return (
        bool(re.fullmatch(padrao, valor))
        and sum(map(str.isdigit, valor)) <= _MAX_DIGITOS
    )


def _tipo(valor: str, prefixo: bool) -> bool:
    if prefixo:
        return any(t.startswith(valor) for t in TIPOS_NEGOCIO)
    return valor in TIPOS_NEGOCIO
