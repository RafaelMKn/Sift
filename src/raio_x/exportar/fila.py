"""Filtra leads no formato da fila e os exporta para CSV (o CSV da fila)."""

import csv
import io
import re
import unicodedata
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from typing import Any
from urllib.parse import unquote, urlsplit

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


# Onde cada provedor escreve o perfil: depois de qual começo do caminho vem o nome. Só o
# formato daqui prova o cliente; host ou formato fora dele é dúvida, e o bloqueio vale pelo
# provedor inteiro (#489). Ficam de fora o código curto (maps.app.goo.gl) e o Yelp, que também
# endereça a página por um código com cara de nome.
_NA_RAIZ: tuple[tuple[str, ...], ...] = ((),)
_NO_MAPA = ("maps", "place")
_FORMAS: dict[str, tuple[tuple[str, ...], ...]] = {
    "instagram.com": _NA_RAIZ,
    "facebook.com": _NA_RAIZ,
    "tiktok.com": _NA_RAIZ,
    "x.com": _NA_RAIZ,
    "twitter.com": _NA_RAIZ,
    "linktr.ee": _NA_RAIZ,
    "beacons.ai": _NA_RAIZ,
    "bio.link": _NA_RAIZ,
    "g.page": _NA_RAIZ,
    "wa.me": _NA_RAIZ,
    "shopee.com.br": _NA_RAIZ,
    "magazinevoce.com.br": _NA_RAIZ,
    "mercadolivre.com.br": (("loja",), ("pagina",), ("perfil",)),
    "loja.mercadolivre.com.br": _NA_RAIZ,
    "perfil.mercadolivre.com.br": _NA_RAIZ,
    "amazon.com": (("shops",),),
    "amazon.com.br": (("shops",),),
    "olx.com.br": (("perfil",),),
    "reclameaqui.com.br": (("empresa",),),
    "google.com": (_NO_MAPA,),
    "google.com.br": (_NO_MAPA,),
}
# Regras que dependem de qual é o provedor.
_SO_COM_ARROBA = frozenset(["tiktok.com"])
_SEM_PONTO_NO_NOME = frozenset(["facebook.com"])
# Trechos que são do provedor, não de um cliente. Somam-se às rotas do Instagram da extração.
_DO_PROVEDOR = frozenset(
    [
        "accounts",
        "ads",
        "biz",
        "bookmarks",
        "business",
        "c",
        "category",
        "channel",
        "compose",
        "dialog",
        "discover",
        "empresa",
        "events",
        "explore",
        "fbid",
        "gaming",
        "groups",
        "hashtag",
        "help",
        "home",
        "i",
        "intent",
        "invites",
        "item",
        "items",
        "l",
        "legal",
        "live",
        "login",
        "loja",
        "m",
        "maps",
        "marketplace",
        "media",
        "message",
        "messages",
        "messaging",
        "music",
        "notifications",
        "p",
        "pages",
        "pagina",
        "people",
        "perfil",
        "permalink",
        "pg",
        "photo",
        "photos",
        "policies",
        "post",
        "posts",
        "privacy",
        "product",
        "products",
        "profile",
        "public",
        "r",
        "reel",
        "reels",
        "search",
        "send",
        "settings",
        "share",
        "sharer",
        "shop",
        "shops",
        "signup",
        "status",
        "stories",
        "story",
        "t",
        "tag",
        "terms",
        "universal-link",
        "video",
        "videos",
        "watch",
    ]
)
_SUBDOMINIOS_DO_PROVEDOR = frozenset(
    [
        "admin",
        "ajuda",
        "api",
        "app",
        "blog",
        "br",
        "cdn",
        "en",
        "files",
        "loja",
        "mail",
        "my",
        "painel",
        "pt",
        "shop",
        "site",
        "store",
        "suporte",
        "www",
    ]
)
_NOME = re.compile(r"[a-z0-9_](?:[a-z0-9._-]*[a-z0-9_])?")
# Só o número com o 55: sem o país, o mesmo telefone teria duas identidades.
_TELEFONE_NO_LINK = re.compile(r"55[1-9][0-9]9?[0-9]{8}")
_COORDENADA = re.compile("[-0-9 .,+°'\"nsewo]+")
_DE_PRODUTO = re.compile(r"-i\.[0-9]+\.[0-9]+$")
_DE_ARQUIVO = (".asp", ".aspx", ".htm", ".html", ".jsp", ".php")


def _host(endereco: str, prefixos: Sequence[str] = ()) -> str | None:
    """O host em minúsculas e ASCII, sem `www.`, `m.` e os `prefixos`; `None` se ilegível."""
    try:
        partes = urlsplit(endereco if "://" in endereco else f"https://{endereco}")
        host = (partes.hostname or "").rstrip(".").encode("idna").decode("ascii")
    except (ValueError, UnicodeError):
        return None
    for prefixo in ("www.", "m.", *prefixos):
        host = host.removeprefix(prefixo)
    return host or None


def _dominio_do_endereco(endereco: Any) -> str | None:
    if not isinstance(endereco, str) or not (host := _host(endereco)):
        return None
    return _chave(normalizar_dominio, host)


def _nome_no_mapa(trechos: list[str]) -> str | None:
    """O nome do lugar, seguido só de coordenada e dados do mapa."""
    nome, *resto = trechos
    if any(not t.startswith(("@", "data=")) for t in resto):
        return None
    nome = " ".join(unicodedata.normalize("NFC", nome.replace("+", " ")).split())
    # Vírgula é endereço junto do nome: o mesmo lugar escrito só com o nome não se ligaria.
    if {"%", ";", ","} & set(nome) or _COORDENADA.fullmatch(nome):
        return None
    return nome or None


def _nome_de_perfil(host: str, trechos: list[str]) -> str | None:
    """O nome do cliente num trecho único; `None` se o formato não o prova.

    Número não se liga a nome, então só o `wa.me` identifica por número.
    """
    from raio_x.site.extracao import _ROTAS_INSTAGRAM

    if len(trechos) != 1 or (host in _SO_COM_ARROBA and not trechos[0].startswith("@")):
        return None
    nome = trechos[0].removeprefix("+" if host == "wa.me" else "@")
    if host == "wa.me":
        if not _TELEFONE_NO_LINK.fullmatch(nome):
            return None
        return nome[:4] + nome[-8:]  # o mesmo telefone com e sem o nono dígito
    if (
        not _NOME.fullmatch(nome)
        or nome.isdigit()
        or nome in _ROTAS_INSTAGRAM | _DO_PROVEDOR
        or nome.endswith(_DE_ARQUIVO)
        or _DE_PRODUTO.search(nome)
    ):
        return None
    # Onde o provedor ignora o ponto, ele não separa dois clientes.
    return nome.replace(".", "") if host in _SEM_PONTO_NO_NOME else nome


def pagina_do_provedor(endereco: str, dominio: str) -> str | None:
    """O que identifica a página de um cliente no provedor; `None` quando há dúvida.

    Só o formato conhecido conta. Com subdomínio por cliente, é o rótulo logo antes do domínio
    do provedor; com caminho por cliente, o nome no caminho. Maiúsculas, `www.`, `m.`, barra
    final, parâmetros e âncora não criam outra página.
    """
    from raio_x.coleta import CONSTRUTORES_DE_SITE

    if _dominio_do_endereco(endereco) != dominio:
        return None
    if dominio in CONSTRUTORES_DE_SITE:
        host = _host(endereco) or ""
        sobra = host.removesuffix(f".{dominio}")
        cliente = sobra.rsplit(".", 1)[-1]
        if (
            sobra == host
            or cliente in _SUBDOMINIOS_DO_PROVEDOR
            or not _NOME.fullmatch(cliente)
        ):
            return None
        return f"{cliente}.{dominio}"
    host = _host(endereco, ("mobile.", "web.", "pt-br.")) or ""
    caminho = urlsplit(
        endereco if "://" in endereco else f"https://{endereco}"
    ).path.split("/")
    trechos = [unquote(t).casefold() for t in caminho if t]
    if {".", ".."} & set(trechos):
        return None
    for comeco in _FORMAS.get(host, ()):
        if len(trechos) > len(comeco) and tuple(trechos[: len(comeco)]) == comeco:
            depois = trechos[len(comeco) :]
            if comeco == _NO_MAPA:
                return _nome_no_mapa(depois)
            return _nome_de_perfil(host, depois)
    return None


def separar_por_pagina(
    dominios: Sequence[str],
    enderecos: Iterable[tuple[str, str | None, bool]],
    de_plataforma: Callable[[str], bool],
) -> tuple[tuple[str, ...], dict[str, set[str]]]:
    """Dos domínios de uma empresa bloqueada, quais valem inteiros e quais só pela página.

    `enderecos` são as páginas gravadas dela, `(domínio, endereço, do site)`. Domínio próprio vale
    inteiro. O de provedor compartilhado vale pelas páginas. Página do site lido sem identificação
    não soma nome: no domínio, só a linha também sem identificação sai (ver `pela_pagina`). Sem
    página gravada, ou com dúvida em página que não é do site lido, o domínio vale inteiro.
    """
    from raio_x.coleta import CONSTRUTORES_DE_SITE

    gravados: dict[str, list[tuple[str, bool]]] = {}
    for dominio, endereco, do_site in enderecos:
        gravados.setdefault(dominio, []).append((endereco or "", do_site))
    inteiros = []
    paginas: dict[str, set[str]] = {}
    for dominio in dominios:
        lidos = gravados.pop(dominio, [])
        compartilhado = (
            dominio in CONSTRUTORES_DE_SITE
            or de_plataforma(f"https://{dominio}/")
            or any(de_plataforma(e) for e, _ in lidos)
        )
        achadas = [(pagina_do_provedor(e, dominio), do_site) for e, do_site in lidos]
        if compartilhado and lidos and (None, False) not in achadas:
            paginas[dominio] = {p for p, _ in achadas if p is not None}
        else:
            inteiros.append(dominio)
    for dominio, lidos in gravados.items():
        # Sobra só o site lido em página de terceiro, que não vira domínio da empresa (#467).
        conhecidas = {pagina_do_provedor(e, dominio) for e, _ in lidos} - {None}
        if conhecidas or any(
            de_plataforma(e) and _dominio_do_endereco(e) == dominio for e, _ in lidos
        ):
            paginas[dominio] = {p for p in conhecidas if p is not None}
    return tuple(inteiros), paginas


class _Bloqueados:
    def __init__(
        self,
        bloqueios: Sequence[Bloqueio],
        paginas: Mapping[str, Collection[str]],
    ) -> None:
        self.paginas = {d: frozenset(p) for d, p in paginas.items()}
        ativos = [b for b in bloqueios if b.ativo]
        self.dominios = {b.valor for b in ativos if b.tipo is TipoDeBloqueio.DOMINIO}
        self.telefones = {b.valor for b in ativos if b.tipo is TipoDeBloqueio.TELEFONE}
        self.emails = {b.valor for b in ativos if b.tipo is TipoDeBloqueio.EMAIL}

    def no_texto(self, texto: str) -> bool:
        """Telefone ou e-mail bloqueado escrito dentro de um texto."""
        lido = legivel(texto)
        if any(email in lido.casefold() for email in self.emails):
            return True
        if (self.dominios or self.paginas) and any(
            (chave := _chave(normalizar_email, achado.rstrip("."))) is None
            or self.no_dominio(chave)
            for achado in EMAIL.findall(lido)
        ):
            return True
        partes = {p for numero in self.telefones for p in _trechos(numero)}
        return any(p in d for d in sequencias(lido) for p in partes)

    def no_dominio(self, email: str) -> bool:
        """E-mail já normalizado em domínio bloqueado ou no de uma página bloqueada."""
        from raio_x.coleta import CONSTRUTORES_DE_SITE

        dominios = dominio_do_email(email)
        if dominios & self.dominios:
            return True
        host = email.split("@")[1]
        for dominio in dominios & self.paginas.keys():
            # Só o subdomínio de outro cliente é livre; na raiz do provedor há dúvida.
            if dominio not in CONSTRUTORES_DE_SITE or host == dominio:
                return True
            if any(host == p or host.endswith(f".{p}") for p in self.paginas[dominio]):
                return True
        return False

    def loja(self, loja: dict[str, Any]) -> bool:
        """O domínio ou a página da própria loja está bloqueado: nenhum contato dela sai."""
        return (
            bool(self.dominios)
            and any(
                _chave(normalizar_dominio, loja.get(campo)) in self.dominios
                for campo in ("dominio", "url_final", "url_bruta")
                if loja.get(campo)
            )
        ) or self.pela_pagina(loja)

    def pela_pagina(self, loja: dict[str, Any]) -> bool:
        """No provedor de uma página bloqueada, a loja só sai se for claramente outra página."""
        if not self.paginas:
            return False
        enderecos = [loja[c] for c in ("url_final", "url_bruta") if loja.get(c)]
        lidos = [(e, _dominio_do_endereco(e)) for e in enderecos]
        presentes = {d for _, d in lidos} | {_dominio_do_endereco(loja.get("dominio"))}
        for dominio in self.paginas.keys() & presentes:
            achadas = {pagina_do_provedor(e, dominio) for e, d in lidos if d == dominio}
            if (
                not achadas
                or None in achadas
                or achadas & self.paginas[dominio]
                or any(d is None for _, d in lidos)
            ):
                return True
        return False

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
        if not (self.emails or self.dominios or self.paginas):
            return False
        chave = _chave(normalizar_email, email.get("email"))
        if chave is None:
            return True
        return chave in self.emails or self.no_dominio(chave)


def aplicar_bloqueios(
    lojas: list[dict[str, Any]],
    bloqueios: Iterable[Bloqueio],
    workspace_id: str,
    paginas: Mapping[str, Collection[str]] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """As lojas sem os contatos bloqueados, e quantos saíram. Não altera o que recebeu.

    `paginas` são as páginas bloqueadas em provedor compartilhado, por domínio
    (`separar_por_pagina`), já do Workspace dos bloqueios.
    """
    bloqueados = _Bloqueados(conferir_bloqueios(bloqueios, workspace_id), paginas or {})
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
