"""Filtra leads no formato da fila e os exporta para CSV (o CSV da fila)."""

import csv
import io
from collections.abc import Callable, Iterable, Sequence
from typing import Any

from raio_x.erros import ErroSift
from raio_x.exportar.texto import EMAIL, legivel, sequencias
from raio_x.listas.bloqueio import Bloqueio, TipoDeBloqueio, conferir_bloqueios
from raio_x.listas.erros import ListaRecusada
from raio_x.listas.normalizacao import (
    dominio_do_email,
    normalizar_dominio,
    normalizar_email,
    normalizar_telefone,
)

FILTROS = (
    "todas",
    "liberadas",
    "aguardando_verificacao",
    "revisao_humana",
    "falhou",
    "duplicada",
    "com_alerta",
)
PORTES = ("micro", "pequeno", "medio", "grande")
COLUNAS = (
    "id",
    "dominio",
    "url_bruta",
    "url_final",
    "status",
    "tipo_negocio",
    "potencial",
    "segmento",
    "porte",
    "dimensoes_liberadas",
    "telefones",
    "whatsapps",
    "emails",
    "top_fit",
    "pendencias",
    "motivo_status",
)
_DIMENSOES = ("comercial", "cs", "suporte", "risco")
_SEPARADOR_LISTAS = " | "


class FiltroInvalido(ErroSift, ValueError):
    """Filtro de status ou porte fora dos valores aceitos."""


def filtrar_lojas(
    lojas: list[dict[str, Any]],
    filtro: str = "todas",
    q: str = "",
    segmento: str | None = None,
    porte: str | None = None,
) -> list[dict[str, Any]]:
    porte = (porte or "").strip()
    if filtro not in FILTROS:
        raise FiltroInvalido("Filtro inválido.")
    if porte and porte not in PORTES:
        raise FiltroInvalido("Porte inválido.")

    q = q.strip().lower()
    segmento = (segmento or "").strip().casefold()

    def passa_filtro(loja: dict[str, Any]) -> bool:
        if filtro == "todas":
            return True
        if filtro == "liberadas":
            return loja["status"] in {"liberada", "parcial"}
        if filtro == "com_alerta":
            return bool(loja.get("alertas"))
        return bool(loja["status"] == filtro)

    return [
        loja
        for loja in lojas
        if passa_filtro(loja)
        and (
            not q
            or any(
                valor is not None and q in str(valor).lower()
                for valor in (
                    loja.get(c) for c in ("id", "dominio", "url_bruta", "url_final")
                )
            )
        )
        and (
            not segmento or (loja.get("segmento") or "").strip().casefold() == segmento
        )
        and (not porte or loja.get("porte") == porte)
    ]


def sanitizar(valor: str) -> str:
    """Prefixa valores que podem ser interpretados como fórmulas.

    Conta o primeiro sinal depois de espaços e quebras de linha; tabulação ou retorno de carro
    no começo já bastam.
    """
    perigoso = valor.startswith(("\t", "\r")) or valor.lstrip().startswith(
        ("=", "+", "-", "@")
    )
    return "'" + valor if perigoso else valor


def _top_fit(fit: list[dict[str, Any]]) -> str:
    pontuados = [
        item for item in fit if item["estado"] == "pontuado" and (item["nota"] or 0) > 0
    ]
    maior_nota = max((item["nota"] for item in pontuados), default=0)
    return _SEPARADOR_LISTAS.join(
        f"{item['produto']} ({maior_nota})"
        for item in pontuados
        if item["nota"] == maior_nota
    )


def linha_csv(loja: dict[str, Any]) -> dict[str, str]:
    """Converte uma loja da fila nas 16 células sanitizadas da exportação."""
    contatos = loja.get("contatos") or {}
    telefones = contatos.get("telefones", [])
    dimensoes = loja.get("dimensoes") or {}
    celulas = {coluna: loja.get(coluna) for coluna in COLUNAS}
    celulas.update(
        dimensoes_liberadas=_SEPARADOR_LISTAS.join(
            d for d in _DIMENSOES if dimensoes.get(d, {}).get("estado") == "liberada"
        ),
        telefones=_SEPARADOR_LISTAS.join(t["numero"] for t in telefones),
        whatsapps=_SEPARADOR_LISTAS.join(
            t["e164"] for t in telefones if t.get("whatsapp")
        ),
        emails=_SEPARADOR_LISTAS.join(e["email"] for e in contatos.get("emails", [])),
        top_fit=_top_fit(loja.get("fit") or []),
        pendencias=_SEPARADOR_LISTAS.join(
            f"{p['dimensao']}: {p['motivo']}" for p in loja.get("pendencias") or []
        ),
    )
    return {
        coluna: sanitizar("" if valor is None else str(valor))
        for coluna, valor in celulas.items()
    }


def gerar_csv(lojas: list[dict[str, Any]]) -> str:
    """Gera CSV pt-BR em memória, com BOM e finais de linha CRLF."""
    saida = io.StringIO(newline="")
    saida.write("\ufeff")
    escritor = csv.writer(
        saida, delimiter=";", lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL
    )
    escritor.writerow(COLUNAS)
    for loja in lojas:
        linha = linha_csv(loja)
        escritor.writerow(linha[coluna] for coluna in COLUNAS)
    return saida.getvalue()


def _chave(normalizar: Callable[[str], str], valor: Any) -> str | None:
    try:
        return normalizar(valor)
    except ListaRecusada:
        return None


def _trechos(numero: str) -> set[str]:
    """O que, achado nos dígitos de um texto, denuncia o telefone bloqueado."""
    digitos = "".join(c for c in numero if c.isdigit())
    if not numero.startswith("+55"):
        return {digitos.lstrip("0")}
    nacional = digitos[2:]
    # O número local já cobre as grafias com DDD e país; o de oito, o link sem o nono.
    local = nacional[2:]
    return {local, nacional[:2] + local[1:]} if len(local) == 9 else {local}


def _sem_bloqueados_no_texto(
    loja: dict[str, Any], bloqueados: "_Bloqueados"
) -> tuple[dict[str, Any], int]:
    """Esvazia a coluna de texto que escreve um contato bloqueado."""
    sujas: dict[str, Any] = {
        coluna: ""
        for coluna in COLUNAS
        if coluna != "cnpj"
        and isinstance(loja.get(coluna), str)
        and bloqueados.no_texto(loja[coluna])
    }
    pendencias = loja.get("pendencias") or []
    limpas = [p for p in pendencias if not bloqueados.no_texto(str(p.get("motivo")))]
    total = len(sujas) + len(pendencias) - len(limpas)
    if len(limpas) != len(pendencias):
        sujas["pendencias"] = limpas
    if bloqueados.no_texto(_top_fit(loja.get("fit") or [])):
        sujas["fit"] = []
        total += 1
    return ({**loja, **sujas} if total else loja), total


class _Bloqueados:
    def __init__(self, bloqueios: Sequence[Bloqueio]) -> None:
        ativos = [b for b in bloqueios if b.ativo]
        self.dominios = {b.valor for b in ativos if b.tipo is TipoDeBloqueio.DOMINIO}
        self.telefones = {b.valor for b in ativos if b.tipo is TipoDeBloqueio.TELEFONE}
        self.emails = {b.valor for b in ativos if b.tipo is TipoDeBloqueio.EMAIL}

    def no_texto(self, texto: str) -> bool:
        """Telefone ou e-mail bloqueado escrito dentro de um texto."""
        lido = legivel(texto)
        if any(email in lido.casefold() for email in self.emails):
            return True
        if self.dominios and any(
            (chave := _chave(normalizar_email, achado.rstrip("."))) is None
            or dominio_do_email(chave) & self.dominios
            for achado in EMAIL.findall(lido)
        ):
            return True
        partes = {p for numero in self.telefones for p in _trechos(numero)}
        return any(p in d for d in sequencias(lido) for p in partes)

    def loja(self, loja: dict[str, Any]) -> bool:
        """O domínio da própria loja está bloqueado: nenhum contato dela sai."""
        return bool(self.dominios) and any(
            _chave(normalizar_dominio, loja.get(campo)) in self.dominios
            for campo in ("dominio", "url_final", "url_bruta")
            if loja.get(campo)
        )

    def telefone(self, telefone: dict[str, Any]) -> bool:
        if not self.telefones:
            return False
        chaves = {
            _chave(normalizar_telefone, telefone[c])
            for c in ("numero", "e164")
            if telefone.get(c)
        }
        # Contato que não dá para conferir não vale como contato livre.
        return None in chaves or bool(chaves & self.telefones)

    def email(self, email: dict[str, Any]) -> bool:
        if not (self.emails or self.dominios):
            return False
        chave = _chave(normalizar_email, email.get("email"))
        if chave is None:
            return True
        return chave in self.emails or bool(dominio_do_email(chave) & self.dominios)


def aplicar_bloqueios(
    lojas: list[dict[str, Any]], bloqueios: Iterable[Bloqueio], workspace_id: str
) -> tuple[list[dict[str, Any]], int]:
    """As lojas sem os contatos bloqueados, e quantos saíram. Não altera o que recebeu."""
    bloqueados = _Bloqueados(conferir_bloqueios(bloqueios, workspace_id))
    total = 0
    limpas = []
    for loja in lojas:
        contatos = loja.get("contatos") or {}
        telefones = contatos.get("telefones", [])
        emails = contatos.get("emails", [])
        tudo = bloqueados.loja(loja)
        livres_t = [t for t in telefones if not (tudo or bloqueados.telefone(t))]
        livres_e = [e for e in emails if not (tudo or bloqueados.email(e))]
        fora = len(telefones) - len(livres_t) + len(emails) - len(livres_e)
        total += fora
        if fora:
            novos = {**contatos, "telefones": livres_t, "emails": livres_e}
            loja = {**loja, "contatos": novos}
        loja, em_texto = _sem_bloqueados_no_texto(loja, bloqueados)
        total += em_texto
        limpas.append(loja)
    return limpas, total
