"""contatos.py — Extrai telefones e e-mails do markdown coletado da loja.

    extrair_contatos(texto) -> {
        "telefones": [{"numero": "(11) 91234-5678", "e164": "5511912345678",
                       "whatsapp": "https://wa.me/5511912345678" | None, "celular": bool}],
        "emails": [{"email": "sac@loja.example", "mailto": "mailto:sac@loja.example"}],
    }

Determinístico (regex), sem IA. Números brasileiros saem em E.164 sem o '+'.
0800 não ganha link de WhatsApp. Rejeita sequências com cara de CNPJ, CPF, CEP, preço
e data; e-mails que são nome de imagem (logo@2x.png) ou de domínio fictício/de sistema.
Ordem de aparição preservada, sem duplicatas, no máximo LIMITE de cada.
"""

import re
from collections.abc import Callable, Iterator
from typing import cast
from urllib.parse import unquote

from raio_x.mascara_cpf import cpf_valido, rotulo_cpf

LIMITE = 5

_ESCAPE = re.compile(r"\\([_.\-*@+()\[\]])")
_DESTINO = re.compile(r"[^)\s]*")

_SEP = r"[\s.\-]?"
_ENVIO_WA = r"whatsapp\.com/send/?\?"


def _padrao(destinos_wa: str) -> re.Pattern[str]:
    """Os formatos reconhecidos; só muda o que pode vir antes do número de um link."""
    return re.compile(
        r"(?P<wa>(?:" + destinos_wa + r")\+?(?P<wa_num>\d{10,15}))"
        r"|(?P<email>(?<![\w.%+-])[A-Za-z0-9][A-Za-z0-9._%+-]*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)"
        r"|(?P<tel0800>(?<![\w/.,=@-])0800"
        + _SEP
        + r"\d{3}"
        + _SEP
        + r"\d{4}(?![\w/]|[.,\-]\d))"
        r"|(?P<tel>(?<![\w/.,=@+-])(?:\+?55"
        + _SEP
        + r")?\(?0?(?P<ddd>[1-9]{2})\)?"
        + _SEP
        + r"(?P<loc>9"
        + _SEP
        + r"\d{4}"
        + _SEP
        + r"\d{4}|[2-5]\d{3}"
        + _SEP
        + r"\d{4})(?![\w/]|[.,\-]\d))"
    )


# A definição do que é reconhecido. Para percorrer um texto, use `_achados`.
_PADRAO = _padrao(r"wa\.me/|" + _ENVIO_WA + r"(?:[^\s\"'<>]*?&)?phone=")
# O mesmo padrão, repartido para cada trecho do texto ser percorrido uma vez só.
_SEM_ENVIO = _padrao(r"wa\.me/")
_ENVIO_DIRETO = _padrao(_ENVIO_WA + "phone=")
_INICIO_DE_ENVIO = re.compile(_ENVIO_WA)
_FONE_DIRETO = re.compile(r"phone=\+?\d{10}")
_FONE_SEGUINTE = re.compile(r"&phone=\+?\d{10}")
_FIM_DE_ENDERECO = re.compile(r"[\s\"'<>]")

_EXT_ARQUIVO = {
    "png",
    "jpg",
    "jpeg",
    "gif",
    "webp",
    "svg",
    "avif",
    "bmp",
    "ico",
    "tif",
    "tiff",
    "css",
    "js",
    "json",
    "mp4",
    "webm",
    "mp3",
    "pdf",
    "woff",
    "woff2",
    "ttf",
    "php",
    "html",
}
_DOMINIOS_FALSOS = (
    "example.com",
    "example.org",
    "example.net",
    "exemplo.com",
    "exemplo.com.br",
    "email.com",
    "seudominio.com",
    "seudominio.com.br",
    "dominio.com",
    "dominio.com.br",
    "domain.com",
    "test.com",
    "teste.com",
    "sentry.io",
    "wixpress.com",
    "localhost",
)
_LOCAIS_FALSOS = {
    "seuemail",
    "seu-email",
    "seu.email",
    "email",
    "nome",
    "usuario",
    "user",
    "exemplo",
}


def _marcas(texto: str, abertura: str) -> Iterator[tuple[int, int, int]]:
    """Posições da abertura, do `]` e do `)` de cada `abertura...](...)` do markdown."""
    inicio = 0
    while (comeco := texto.find(abertura, inicio)) >= 0:
        meio = texto.find("]", comeco + len(abertura))
        if meio < 0:
            return
        # Toda abertura antes deste `]` para nele, então a busca segue depois dele.
        inicio = meio + 1
        if not texto.startswith("(", inicio):
            continue
        fim = texto.find(")", inicio + 1)
        if fim < 0:
            return
        yield comeco, meio, fim
        inicio = fim + 1


def _sem_imagens(texto: str) -> str:
    partes: list[str] = []
    resto = 0
    for comeco, _, fim in _marcas(texto, "!["):
        partes += (texto[resto:comeco], " ")
        resto = fim + 1
    partes.append(texto[resto:])
    return "".join(partes)


def _links_abertos(texto: str) -> str:
    """Troca `[texto](destino)` pelo texto seguido do destino."""
    partes: list[str] = []
    resto = 0
    for comeco, meio, fim in _marcas(texto, "["):
        # O padrão aceita o vazio, então sempre há correspondência.
        destino = cast(re.Match[str], _DESTINO.match(texto, meio + 2)).group()
        partes += (
            texto[resto:comeco],
            f" {texto[comeco + 1 : meio]} {unquote(destino)} ",
        )
        resto = fim + 1
    partes.append(texto[resto:])
    return "".join(partes)


def _limpar(texto: str) -> str:
    return _ESCAPE.sub(r"\1", _links_abertos(_sem_imagens(texto or "")))


def _posicoes(padrao: re.Pattern[str], texto: str) -> Callable[[int], int]:
    """A primeira posição do padrão a partir de `i`, para valores de `i` só crescentes."""
    achado = -1

    def a_partir_de(i: int) -> int:
        nonlocal achado
        if achado < i:
            m = padrao.search(texto, i)
            achado = m.start() if m else len(texto)
        return achado

    return a_partir_de


def _envios(texto: str) -> Iterator[tuple[int, re.Pattern[str]]]:
    """Cada link de envio que tem número, com o padrão que o lê."""
    fone = _posicoes(_FONE_SEGUINTE, texto)
    fim = _posicoes(_FIM_DE_ENDERECO, texto)
    for envio in _INICIO_DE_ENVIO.finditer(texto):
        parametros = envio.end()
        # `&phone=` dentro do endereço tem prioridade sobre o `phone=` logo no começo.
        if fone(parametros) < fim(parametros):
            yield envio.start(), _PADRAO
        elif _FONE_DIRETO.match(texto, parametros):
            yield envio.start(), _ENVIO_DIRETO


def _achados(texto: str) -> Iterator[re.Match[str]]:
    """Os mesmos trechos de `_PADRAO.finditer`, em tempo proporcional ao texto."""
    envios = _envios(texto)
    envio = next(envios, None)
    outro = _SEM_ENVIO.search(texto)
    lido = 0
    while True:
        while envio and envio[0] < lido:
            envio = next(envios, None)
        if outro and outro.start() < lido:
            outro = _SEM_ENVIO.search(texto, lido)
        if envio and (not outro or envio[0] <= outro.start()):
            achado = envio[1].match(texto, envio[0])
        else:
            achado = outro
        if not achado:
            return
        yield achado
        lido = achado.end()


def _telefone_br(ddd: str, local: str) -> dict:
    celular = len(local) == 9
    numero = f"({ddd}) {local[:-4]}-{local[-4:]}"
    e164 = f"55{ddd}{local}"
    return {
        "numero": numero,
        "e164": e164,
        "whatsapp": f"https://wa.me/{e164}",
        "celular": celular,
    }


def _de_whatsapp(digitos: str) -> dict | None:
    if len(digitos) in (10, 11):
        digitos = "55" + digitos
    if digitos.startswith("55") and len(digitos) in (12, 13):
        ddd, local = digitos[2:4], digitos[4:]
        if "0" in ddd or (len(local) == 9 and local[0] != "9"):
            return None
        return _telefone_br(ddd, local)
    if len(digitos) < 8:
        return None  # número estrangeiro: mantém o que o próprio site linkou
    return {
        "numero": f"+{digitos}",
        "e164": digitos,
        "whatsapp": f"https://wa.me/{digitos}",
        "celular": True,
    }


def _email_valido(email: str) -> bool:
    local, dominio = email.rsplit("@", 1)
    tld = dominio.rsplit(".", 1)[-1]
    if not re.fullmatch(r"[a-z]{2,24}", tld) or tld in _EXT_ARQUIVO:
        return False
    if re.search(r"@\d+x\.", email):  # logo@2x.png e afins
        return False
    if any(dominio == d or dominio.endswith("." + d) for d in _DOMINIOS_FALSOS):
        return False
    if local in _LOCAIS_FALSOS or re.fullmatch(
        r"[0-9a-f]{16,}", local
    ):  # chaves de sentry etc.
        return False
    return ".." not in email and not local.startswith(".") and not local.endswith(".")


def _cpf_rotulado(m: re.Match[str]) -> bool:
    """Use a posição original, antes de remover o zero de um suposto fixo."""
    numero = m.group("wa_num") or m.group()
    if m.group("wa") and len(numero) == 13:
        numero = numero.removeprefix("55")
    if not cpf_valido(numero):
        return False
    if rotulo_cpf(m):
        return True
    if not m.group("wa"):
        return False
    # _limpar põe o texto do link antes do destino. Não recrie o contato
    # quando o destino apenas repete o documento rotulado no próprio texto.
    antes = m.string[max(0, m.start() - 120) : m.start()]
    copia = re.search(r"(?<![0-9])[0-9]{11}(?=\s*(?:https?://)?(?:api\.)?$)", antes)
    return bool(copia and copia.group() == numero and rotulo_cpf(copia))


def telefone_comercial(valor: str) -> bool:
    """A exceção da base exige que o campo inteiro tenha formato telefônico."""
    achado = _PADRAO.fullmatch(valor.strip())
    return bool(achado and (achado.group("tel") or achado.group("tel0800")))


def extrair_contatos(texto: str) -> dict:
    telefones: list[dict] = []
    emails: list[dict[str, str]] = []
    vistos_tel, vistos_email = set(), set()

    def add_tel(t: dict | None) -> None:
        if t and t["e164"] not in vistos_tel and len(telefones) < LIMITE:
            vistos_tel.add(t["e164"])
            telefones.append(t)

    for m in _achados(_limpar(texto)):
        if _cpf_rotulado(m):
            continue
        if m.group("wa"):
            add_tel(_de_whatsapp(m.group("wa_num")))
        elif m.group("email"):
            email = m.group("email").rstrip(".-").lower()
            if (
                email not in vistos_email
                and len(emails) < LIMITE
                and _email_valido(email)
            ):
                vistos_email.add(email)
                emails.append({"email": email, "mailto": f"mailto:{email}"})
        elif m.group("tel0800"):
            d = re.sub(r"\D", "", m.group("tel0800"))
            add_tel(
                {
                    "numero": f"{d[:4]} {d[4:7]} {d[7:]}",
                    "e164": d,
                    "whatsapp": None,
                    "celular": False,
                }
            )
        else:
            add_tel(_telefone_br(m.group("ddd"), re.sub(r"\D", "", m.group("loc"))))
    return {"telefones": telefones, "emails": emails}
