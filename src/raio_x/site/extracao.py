"""Extração determinística de dados de uma página de site, sem IA e sem rede (#170, parte 2 da #38).

`extrair(url, html)` recebe a URL da página e o HTML já buscado e devolve `DadosDoSite`: cada
valor vem com a origem (URL da página, seletor e trecho) para rastrear até a fonte. Campo não
encontrado fica ausente (tupla vazia). Contrato completo: `docs/engenharia/site.md`.

Ordem: o JSON-LD é lido do HTML como veio (Extruct); depois a árvore é sanitizada (sem script,
estilo, comentário, atributo de evento nem elemento embutido) e só então saem o texto e os links.
"""

import json
import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Final, NamedTuple
from urllib.parse import parse_qs, unquote, urljoin, urlsplit, urlunsplit

import lxml.html
from extruct.jsonld import JsonLdExtractor
from lxml import etree
from lxml.html.clean import Cleaner
from publicsuffixlist import PublicSuffixList

from raio_x import empresas
from raio_x.contatos import LIMITE, extrair_contatos
from raio_x.empresas import IdentidadeInvalida, normalizar_cnpj
from raio_x.erros import ErroSift
from raio_x.mascara_cpf import CPF_MASCARA, mascarar_cpf_no_nome

LIMITE_HTML: Final = 2_000_000
LIMITE_URL: Final = 2048
LIMITE_TRECHO: Final = 160
LIMITE_LISTA: Final = 20
LIMITE_JSON_LD: Final = 60
SELETOR_JSON_LD: Final = 'script[type="application/ld+json"]'

# `Organization` e os subtipos dele no vocabulário do schema.org (baixado em 23/12/2026), sem
# `Physician` e os subtipos, que podem ser uma pessoa. Tipo fora da lista vira descarte.
TIPOS_DE_ORGANIZACAO: Final = frozenset(
    """
    AccountingService AdultEntertainment Airline AmusementPark AnimalShelter ArchiveOrganization
    ArtGallery Attorney Audiology AutoBodyShop AutoDealer AutoPartsStore AutoRental AutoRepair
    AutoWash AutomatedTeller AutomotiveBusiness Bakery BankOrCreditUnion BarOrPub BeautySalon
    BedAndBreakfast BikeStore BookStore BowlingAlley Brewery CafeOrCoffeeShop Campground Casino
    ChildCare ClothingStore CollegeOrUniversity ComedyClub CommunityHealth ComputerStore
    Consortium ConvenienceStore Cooperative Corporation CovidTestingFacility DanceGroup DaySpa
    Dentist DepartmentStore Dermatology DiagnosticLab DietNutrition Distillery
    DryCleaningOrLaundry EducationalOrganization Electrician ElectronicsStore ElementarySchool
    Emergency EmergencyService EmploymentAgency EntertainmentBusiness ExerciseGym
    FastFoodRestaurant FinancialService FireStation Florist FoodEstablishment FundingAgency
    FundingScheme FurnitureStore GardenStore GasStation GeneralContractor Geriatric GolfCourse
    GovernmentOffice GovernmentOrganization GroceryStore Gynecologic HVACBusiness HairSalon
    HardwareStore HealthAndBeautyBusiness HealthClub HighSchool HobbyShop
    HomeAndConstructionBusiness HomeGoodsStore Hospital Hostel Hotel HousePainter IceCreamShop
    InsuranceAgency InternetCafe JewelryStore LegalService Library LibrarySystem LiquorStore
    LocalBusiness Locksmith LodgingBusiness MedicalBusiness MedicalClinic MedicalOrganization
    MensClothingStore MiddleSchool Midwifery MobilePhoneStore Motel MotorcycleDealer
    MotorcycleRepair MovieRentalStore MovieTheater MovingCompany MusicGroup MusicStore NGO
    NailSalon NewsMediaOrganization NightClub Notary Nursing Obstetric OfficeEquipmentStore
    Oncologic OnlineBusiness OnlineMarketplace OnlineStore Ophthalmology Optician Optometric
    Organization Otolaryngologic OutletStore PawnShop Pediatric PerformingGroup PetStore
    Pharmacy Physiotherapy PlasticSurgery Plumber Podiatric PoliceStation PoliticalParty
    PostOffice Preschool PrimaryCare ProfessionalService Project Psychiatric PublicHealth
    PublicSwimmingPool RadioStation RealEstateAgent RecyclingCenter ResearchOrganization
    ResearchProject Resort Restaurant RoofingContractor School SearchRescueOrganization
    SelfStorage ShoeStore ShoppingCenter SkiResort SportingGoodsStore SportsActivityLocation
    SportsClub SportsOrganization SportsTeam StadiumOrArena Store TattooParlor TelevisionStation
    TennisComplex TheaterGroup TireShop TouristInformationCenter ToyStore TravelAgency
    VacationRental VeterinaryCare WholesaleStore Winery WorkersUnion
    """.split()  # noqa: SIM905
)

# Endereço escrito sem esquema (`outra.example/sobre`); com essas terminações é arquivo do site.
_HOST_SEM_ESQUEMA: Final = re.compile(r"(?:[\w-]+\.)+([\w-]{2,})(?::[0-9]+)?")
_EXTENSOES_DE_PAGINA: Final = frozenset({"html", "htm", "php", "asp", "aspx", "jsp"})
_FIM_DO_HOST: Final = re.compile(r"[/?#]")
_PONTOS: Final = frozenset(".\u3002\uff0e\uff61")

_BLOCOS: Final = frozenset(
    [
        "address",
        "article",
        "aside",
        "blockquote",
        "body",
        "br",
        "dd",
        "div",
        "dl",
        "dt",
        "fieldset",
        "figcaption",
        "figure",
        "footer",
        "form",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "tbody",
        "td",
        "tfoot",
        "th",
        "thead",
        "tr",
        "ul",
    ]
)
_TITULOS: Final = frozenset(f"h{n}" for n in range(1, 7))
_PROPRIEDADES_JSON_LD: Final = (
    "name",
    "legalName",
    "url",
    "sameAs",
    "telephone",
    "email",
    "taxID",
)
_PROPRIEDADES_DE_CONTATO: Final = ("telephone", "email", "taxID")
_PROPRIEDADES_DE_LINK: Final = ("url", "sameAs")
_PROFUNDIDADE_JSON_LD: Final = 8
_NOS_JSON_LD: Final = 500
_BLOCOS_JSON_LD: Final = 20
_TIPO_SERVICO: Final = "Service"
_LIMITE_DE_TEXTO: Final = 300
# A ordem em que o endereço é montado.
_PARTES_DO_ENDERECO: Final = (
    "streetAddress",
    "addressLocality",
    "addressRegion",
    "postalCode",
    "addressCountry",
)
# Em minúsculas: o `@type` de pessoa é comparado sem diferenciar a caixa.
_TIPOS_DE_PESSOA: Final = frozenset(
    {"person", "patient", "physician", "individualphysician"}
)

# A captura inclui os separadores de normalizar_cnpj. A forma decide se é
# seguro atribuir os dígitos a um único número, antes de publicar o campo.
_RE_CNPJ = re.compile(r"(?<![\w./-])\d(?:[ ./-]*+\d){13}(?!\d|[./-]\d)")
_MASCARA_CNPJ = re.compile(
    r"\d{2}(?: ?\. ?)?\d{3}(?: ?\. ?)?\d{3}(?: ?/ ?)?\d{4}(?: ?- ?)?\d{2}"
)
_GRUPOS_CNPJ = re.compile(r"\d{2} \d{3} \d{3} \d{4} \d{2}")
_ROTULO_CNPJ = re.compile(r"\bCNPJ ?:? ?\Z", re.IGNORECASE)
_RE_FRASE = re.compile(r"(?<=[.!?;])\s+")
_FRASE_CNPJ = re.compile(r"(?<=[!?;]) |(?<=\.) (?!\d)")
_RE_WA_ME = re.compile(r"/\+?(\d{10,15})/?")
_RE_FONE_WA = re.compile(r"\+?\d{10,15}")
_RE_ZAP = re.compile(
    r"\b(?:whats\s?app|zap|wpp)\b[^\d+(\n]{0,25}(?P<resto>[+(\d][^\n]{0,30})",
    re.IGNORECASE,
)
_HOSTS_WHATSAPP: Final = frozenset(
    {"api.whatsapp.com", "web.whatsapp.com", "whatsapp.com"}
)

_TITULOS_DE_SERVICOS: Final = frozenset(
    {
        "servicos",
        "nossos servicos",
        "o que fazemos",
        "solucoes",
        "nossas solucoes",
        "areas de atuacao",
        "especialidades",
    }
)
_IDS_DE_SERVICOS: Final = ("servicos", "services", "solucoes")
_LIMITE_SERVICO: Final = 120
_PAGINAS_INSTITUCIONAIS: Final = frozenset(
    {
        "sobre",
        "sobre nos",
        "quem somos",
        "institucional",
        "a empresa",
        "empresa",
        "equipe",
        "nossa equipe",
        "contato",
        "contatos",
        "fale conosco",
        "servicos",
        "nossos servicos",
        "trabalhe conosco",
        "politica de privacidade",
        "privacidade",
        "termos de uso",
        "termos",
    }
)
# Gramática local conservadora. A consulta e o fragmento nunca compõem a origem.
_PERFIL_INSTAGRAM = re.compile(
    r"https://(?:www\.)?instagram\.com/(?P<nome>[a-z0-9_.]{1,30})/?"
    r"(?:[?#][!-~]*)?",
    re.ASCII | re.IGNORECASE,
)
_ROTAS_INSTAGRAM: Final = frozenset(
    [
        "_u",
        "about",
        "accounts",
        "ads",
        "api",
        "auth",
        "blog",
        "business",
        "challenge",
        "channels",
        "contact",
        "create",
        "developer",
        "developers",
        "direct",
        "directory",
        "download",
        "emails",
        "embed",
        "explore",
        "go",
        "graphql",
        "help",
        "l",
        "legal",
        "link",
        "links",
        "live",
        "login",
        "logout",
        "oauth",
        "oembed",
        "out",
        "p",
        "post",
        "posts",
        "press",
        "privacy",
        "push",
        "qr",
        "redirect",
        "redirector",
        "reel",
        "reels",
        "s",
        "share",
        "sharing",
        "static",
        "stories",
        "story",
        "tags",
        "terms",
        "tv",
        "url",
        "web",
    ]
)
_AGREGADORES: Final = (
    "linktr.ee",
    "beacons.ai",
    "bio.link",
    "guiamais.com.br",
    "telelistas.net",
    "apontador.com.br",
    "reclameaqui.com.br",
    "tripadvisor.com",
    "tripadvisor.com.br",
    "yelp.com",
    "yelp.com.br",
    "g.page",
    "maps.app.goo.gl",
)

_LIMPEZA = Cleaner(
    scripts=True,
    javascript=True,
    comments=True,
    style=True,
    inline_style=True,
    processing_instructions=True,
    # embedded remove a marca embed sem apagar o texto que o parser pôs dentro dela.
    embedded=True,
    frames=True,
    forms=True,
    meta=True,
    links=True,
    page_structure=False,
    remove_unknown_tags=False,
    safe_attrs_only=True,
    safe_attrs=frozenset({"href"}),
    kill_tags={"svg", "math", "template", "noscript", "object", "applet"},
)


def limpar_arvore(arvore: Any) -> None:
    """Limpa a árvore no lugar antes de ler o texto, os links e os campos do site."""
    _LIMPEZA(arvore)


class ExtracaoInvalida(ErroSift, ValueError):
    """URL ou HTML recusado antes da extração. A mensagem não repete o que foi recebido."""


@dataclass(frozen=True, slots=True)
class Origem:
    """De onde o valor saiu: a URL da página, o seletor do ponto e o contexto em memória e o recorte exato."""

    url: str = field(repr=False)
    seletor: str
    trecho: str = field(repr=False)
    recorte: str = field(default="", repr=False, compare=False)

    @property
    def via(self) -> str:
        if self.seletor == SELETOR_JSON_LD:
            return "organizacao"
        return "link" if "href" in self.seletor else "texto"


@dataclass(frozen=True, slots=True)
class Campo:
    """Um valor extraído e a sua origem. `rotulo` só é usado no JSON-LD (`Tipo.propriedade`)."""

    valor: str = field(repr=False)
    origem: Origem
    rotulo: str = ""


@dataclass(frozen=True, slots=True)
class Declarado:
    """Propriedade institucional de um nó do JSON-LD, com todos os `@type` dele."""

    propriedade: str  # "legalName", "address" ou "description"
    campo: Campo
    tipos: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DadosDoSite:
    """Campos extraídos de uma página. Campo não encontrado é uma tupla vazia."""

    url: str
    json_ld: tuple[Campo, ...] = ()
    cnpjs: tuple[Campo, ...] = ()
    servicos: tuple[Campo, ...] = ()
    links_institucionais: tuple[Campo, ...] = ()
    links_agregadores: tuple[Campo, ...] = ()
    emails: tuple[Campo, ...] = ()
    telefones: tuple[Campo, ...] = ()
    whatsapps: tuple[Campo, ...] = ()
    # Um resumo construído por outro leitor não prova que a identidade foi lida por inteiro.
    identidade_completa: bool = False
    perfis_declarados: tuple[Campo, ...] = ()
    declarados: tuple[Declarado, ...] = ()
    # O mesmo, da organização sem `url` que outro nó cita por `@id`: pode não ser a do site.
    citados: tuple[Declarado, ...] = ()
    # `name` e `legalName` de nó de pessoa da página, em `casefold`.
    nomes_de_pessoa: tuple[str, ...] = field(default=(), repr=False)
    perfis_json: tuple[Campo, ...] = ()
    descartes_contato: tuple[tuple[str, str], ...] = ()
    # O conector ainda precisa enxergar todos os CNPJs ao avaliar a identidade.
    cnpjs_alheios: frozenset[str] = field(default=frozenset(), repr=False)


@dataclass(slots=True)
class _Leitura:
    """Sinal local à página. Qualquer perda impede usar o resumo para provar unicidade."""

    completa: bool = True


class _Pedaco(NamedTuple):
    texto: str
    seletor: str
    tipo: str  # "texto", "href" ou "json"
    propriedade: str = ""


# ------------------------------------------------------------------ entrada


def _validar_url(url: object) -> str:
    erro = ExtracaoInvalida("URL da página inválida: informe uma URL http(s) com host.")
    if not isinstance(url, str) or not url or len(url) > LIMITE_URL:
        raise erro
    if any(ord(c) <= 32 or ord(c) == 127 for c in url):
        raise erro
    try:
        partes = urlsplit(url)
        partes.port  # noqa: B018 - porta inválida levanta ValueError
    except ValueError:
        raise erro from None
    if partes.scheme not in ("http", "https") or not partes.hostname:
        raise erro
    if partes.username is not None or partes.password is not None:
        raise erro
    return urlunsplit(partes._replace(fragment=""))


def _validar_html(html: object) -> str:
    if not isinstance(html, str) or not html.strip():
        raise ExtracaoInvalida("HTML inválido: informe o texto da página, não vazio.")
    if len(html) > LIMITE_HTML:
        raise ExtracaoInvalida(f"HTML acima do limite de {LIMITE_HTML} caracteres.")
    return html


def _ler_arvore(html: str, leitura: _Leitura) -> Any:
    parser = lxml.html.HTMLParser(encoding="utf-8")
    try:
        arvore = lxml.html.document_fromstring(
            html.encode("utf-8", errors="replace"), parser=parser
        )
    except (etree.LxmlError, ValueError):
        raise ExtracaoInvalida("HTML inválido: a página não pôde ser lida.") from None
    if parser.error_log.filter_from_errors() or re.search(
        r"[\x00\ufffd\ud800-\udfff]", html
    ):
        leitura.completa = False
    return arvore


# ------------------------------------------------------------------ texto


def _compactar(texto: str) -> str:
    return " ".join(texto.split())


def _sem_acento(texto: str) -> str:
    base = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in base if not unicodedata.combining(c)).casefold()


def _texto_seguro(valor: object, limite: int = 300) -> str | None:
    """Texto de uma só linha, sem marcação nem caractere de controle; senão `None`."""
    if not isinstance(valor, str):
        return None
    texto = _compactar(valor)
    if not texto or len(texto) > limite or "<" in texto or ">" in texto:
        return None
    if any(unicodedata.category(c) == "Cc" for c in texto):
        return None
    return texto


def _seletor(elemento: Any) -> str:
    tags: list[str] = []
    no = elemento
    while no is not None and len(tags) < 3:
        tags.append(no.tag if isinstance(no.tag, str) else "?")
        no = no.getparent()
    return " > ".join(reversed(tags))


def _frases(texto: str, seletor: str, separador: re.Pattern[str]) -> Iterator[_Pedaco]:
    for frase in separador.split(texto):
        if frase:
            yield _Pedaco(frase, seletor, "texto")


def _href_de_contato(elemento: Any) -> _Pedaco | None:
    href = unquote(str(elemento.get("href") or "").strip())
    for esquema in ("mailto:", "tel:"):
        if href.lower().startswith(esquema):
            return _Pedaco(_compactar(href), f'a[href^="{esquema}"]', "href")
    return None


def _diverge(ancora: Any) -> bool:
    href = str(ancora.get("href") or "").strip()
    if href.lower().startswith("tel:"):
        numeros = extrair_contatos(unquote(href).split("?", 1)[0])["telefones"]
        destino = numeros[0]["e164"] if len(numeros) == 1 else None
    else:
        digitos = _digitos_do_link(href)
        destino = _e164_de_whatsapp(digitos) if digitos else None
    if not destino:
        return False
    texto = ancora.text_content()
    if re.search(r"\bcpf\b", texto, re.I):
        return True
    if not re.search(r"\d", texto):
        return False
    rotulo = extrair_contatos(texto)["telefones"]
    return [n["e164"] for n in rotulo] != [destino]


def _pedacos_da_pagina(
    arvore: Any, divergentes: set[Any]
) -> tuple[list[_Pedaco], list[_Pedaco]]:
    """Texto visível por bloco (inline junta, bloco separa) e os `mailto:` e `tel:` do HTML."""
    saida: list[_Pedaco] = []
    identidade: list[_Pedaco] = []
    buffer: list[str] = []
    pilha: list[str] = []

    def esvaziar() -> None:
        texto = _compactar("".join(buffer))
        seletor = pilha[-1] if pilha else ""
        frases = list(_frases(texto, seletor, _RE_FRASE))
        saida.extend(frases)
        # Só para o CNPJ, o ponto entre grupos de dígitos não termina a frase.
        if re.search(r"\d ?\. \d", texto):
            identidade.extend(_frases(texto, seletor, _FRASE_CNPJ))
        else:
            identidade.extend(frases)
        buffer.clear()

    eventos = etree.iterwalk(arvore, events=("start", "end"))
    for evento, no in eventos:
        if not isinstance(no.tag, str):
            continue
        bloco = no.tag in _BLOCOS
        if evento == "start":
            if bloco:
                esvaziar()
                pilha.append(_seletor(no))
            if no in divergentes:
                esvaziar()
                eventos.skip_subtree()
                continue
            if no.tag == "a" and (href := _href_de_contato(no)):
                saida.append(href)
                identidade.append(href)
            buffer.append(no.text or "")
        else:
            if bloco:
                esvaziar()
                pilha.pop()
            buffer.append(no.tail or "")
    esvaziar()
    return saida, identidade


def _origem(url: str, pedaco: _Pedaco, inicio: int, fim: int) -> Origem:
    """Até 160 caracteres do mesmo bloco, com o valor inteiro se couber."""
    texto = pedaco.texto
    margem = max(0, (LIMITE_TRECHO - (fim - inicio)) // 2)
    esquerda = max(0, min(inicio - margem, len(texto) - LIMITE_TRECHO))
    return Origem(
        url,
        pedaco.seletor,
        texto[esquerda : esquerda + LIMITE_TRECHO],
        texto[inicio:fim],
    )


def _email(url: str, p: _Pedaco, valor: str) -> Iterator[Campo]:
    achado = re.search(re.escape(valor), p.texto, re.I | re.ASCII)
    if achado:
        yield Campo(valor, _origem(url, p, *achado.span()))


_ROTULO_CPF = re.compile(r"\bcpf\b[^0-9]*$", re.I)
_FORMATO_CPF = re.compile(r"\d{3}[. ]\d{3}[. ]\d{3}[-. ]\d{2}")


_ROTULO_TELEFONE = re.compile(
    r"\b(?:telefone|tel|fone|celular|cel|contato|whats\s?app|zap|wpp)\b[^0-9]*$", re.I
)


def _pode_ser_cpf(p: _Pedaco, m: re.Match[str]) -> bool:
    antes = p.texto[max(0, m.start() - LIMITE_TRECHO) : m.start()]
    depois = p.texto[m.end() : m.end() + LIMITE_TRECHO]
    if _ROTULO_CPF.search(antes) or re.match(r"\s*[(\[]\s*cpf\b", depois, re.I):
        return True
    if _FORMATO_CPF.fullmatch(m.group()):
        return True
    # Onze dígitos soltos também podem ser um CPF. Exija indicação de telefone.
    return (
        p.tipo == "texto"
        and re.fullmatch(r"\d{11}", m.group()) is not None
        and not m.group().startswith("0800")
        and not _ROTULO_TELEFONE.search(antes)
    )


def _telefone(url: str, p: _Pedaco, valor: str) -> Iterator[Campo]:
    # O extrator de contatos devolve E.164 e uma apresentação formatada, sem a posição.
    # Localize a grafia original e exija que ela sozinha reproduza o mesmo número.
    local = valor[2:] if valor.startswith("55") and len(valor) in (12, 13) else valor
    prefixo = r"(?:\+?55[ .-]?)?\(?0?" if local != valor else r"\+?"
    padrao = prefixo + r"[ .()-]{0,2}".join(local)
    for m in re.finditer(
        r"(?<![\w/.,=@+\-])" + padrao + r"(?![\w/]|[.,\-]\d)", p.texto
    ):
        if _pode_ser_cpf(p, m):
            continue
        encontrados = extrair_contatos(m.group())["telefones"]
        if encontrados and encontrados[0]["e164"] == valor:
            yield Campo(valor, _origem(url, p, *m.span()))
            return


def _unicos(
    campos: Iterable[Campo], limite: int = LIMITE, *, leitura: _Leitura | None = None
) -> tuple[Campo, ...]:
    vistos: dict[str, Campo] = {}
    for campo in campos:
        if len(vistos) >= limite:
            if leitura is not None:
                leitura.completa = False
            break
        vistos.setdefault(campo.valor, campo)
    return tuple(vistos.values())


# ------------------------------------------------------------------ JSON-LD


def _sem_repeticao(pares: list[tuple[str, Any]]) -> dict[str, Any]:
    objeto = dict(pares)
    if len(objeto) != len(pares):
        raise ValueError("Chave JSON repetida.")
    return objeto


def _numero_invalido(_: str) -> None:
    raise ValueError("Constante numérica inválida em JSON.")


def _bloco_integro(bloco: Any, itens: list[Any]) -> bool:
    """Extruct tolera sintaxe inválida e pode omitir itens ou sobrescrever chaves.

    Só atesta o bloco se a decodificação estrita do mesmo texto concordar com ele.
    A extração habitual continua aproveitando o que o Extruct conseguiu ler.
    """
    try:
        objeto = json.loads(
            bloco.text or "",
            object_pairs_hook=_sem_repeticao,
            parse_constant=_numero_invalido,
        )
        lista = objeto if isinstance(objeto, list) else [objeto]
        return (
            len(lista) <= _NOS_JSON_LD
            and all(isinstance(i, dict) for i in lista)
            and lista == itens
        )
    except (ValueError, RecursionError):
        return False


def _blocos_json_ld(arvore: Any, leitura: _Leitura) -> Iterator[Any]:
    """Não ampliar o que o Extruct lê. Um tipo equivalente não lido invalida a prova."""
    quantidade = 0
    for bloco in arvore.iter("script"):
        tipo = bloco.get("type", "")
        if tipo.partition(";")[0].strip().lower() != "application/ld+json":
            continue
        if tipo != "application/ld+json":
            leitura.completa = False
            continue
        quantidade += 1
        if quantidade > _BLOCOS_JSON_LD:
            leitura.completa = False
            break
        yield bloco


def _nos_json_ld(
    arvore: Any, leitura: _Leitura
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(todos os nós com `@type`, só os do topo de cada bloco).

    Objetos JSON-LD (Extruct), um bloco por vez: bloco ilegível é ignorado, os demais ficam."""
    extrator = JsonLdExtractor()
    itens: list[Any] = []
    for bloco in _blocos_json_ld(arvore, leitura):
        try:
            lidos = extrator.extract_items(bloco)
        except (ValueError, RecursionError):
            leitura.completa = False
            continue
        if leitura.completa and not _bloco_integro(bloco, lidos):
            leitura.completa = False
        itens.extend(lidos)
    todos = [no for item in itens for no in _percorrer(item, leitura) if "@type" in no]
    return todos, list(_do_topo(itens))


def _do_topo(itens: list[Any]) -> Iterator[dict[str, Any]]:
    """O objeto do bloco e os membros do `@graph` dele; o que vem aninhado fica fora."""
    for item in itens[:_NOS_JSON_LD]:
        if not isinstance(item, dict):
            continue
        grafo = item.get("@graph")
        membros = grafo if isinstance(grafo, list) else [grafo]
        for no in (item, *membros[:_NOS_JSON_LD]):
            if isinstance(no, dict) and "@type" in no:
                yield no


def _identidade_legivel(no: dict[str, Any]) -> bool:
    if "taxID" not in no:
        return True
    valores = no["taxID"]
    lista = valores if isinstance(valores, list) else [valores]
    if not _tipos(no) or not 0 < len(lista) <= LIMITE_LISTA:
        return False
    try:
        for valor in lista:
            normalizar_cnpj(_texto_seguro(valor) or "")
    except IdentidadeInvalida:
        return False
    return True


def _percorrer(
    valor: Any, leitura: _Leitura, profundidade: int = 0
) -> Iterator[dict[str, Any]]:
    if not isinstance(valor, dict | list):
        return
    if profundidade > _PROFUNDIDADE_JSON_LD:
        leitura.completa = False
        return
    if len(valor) > _NOS_JSON_LD:
        leitura.completa = False
    if isinstance(valor, dict):
        if not _identidade_legivel(valor):
            leitura.completa = False
        yield valor
        filhos = list(valor.values())
    else:
        filhos = valor
    for filho in filhos[:_NOS_JSON_LD]:
        yield from _percorrer(filho, leitura, profundidade + 1)


def _tipos(no: dict[str, Any]) -> list[str]:
    brutos = no.get("@type")
    lista = brutos if isinstance(brutos, list) else [brutos]
    tipos = [_texto_seguro(t, 80) for t in lista]
    return [t.rstrip("/").rsplit("/", 1)[-1] for t in tipos if t]


def _valores(no: dict[str, Any], propriedade: str, base: str) -> list[str]:
    brutos = no.get(propriedade)
    lista = brutos if isinstance(brutos, list) else [brutos]
    textos = [_texto_seguro(v) for v in lista[:LIMITE_LISTA]]
    if propriedade in _PROPRIEDADES_DE_LINK:
        return [u for t in textos if t and (u := _link(t, base))]
    return [t for t in textos if t]


def _campos_json_ld(nos: list[dict[str, Any]], url: str) -> Iterator[tuple[str, Campo]]:
    """(tipo, campo) de cada propriedade permitida; o tipo `@type` sai como o próprio valor."""
    for no in nos:
        for tipo in _tipos(no):
            origem = Origem(url, SELETOR_JSON_LD, tipo)
            yield tipo, Campo(tipo, origem, "@type")
            for propriedade in _PROPRIEDADES_JSON_LD:
                for valor in _valores(no, propriedade, url):
                    origem = Origem(url, SELETOR_JSON_LD, valor[:LIMITE_TRECHO])
                    yield tipo, Campo(valor, origem, f"{tipo}.{propriedade}")


def _json_ld(
    nos: list[dict[str, Any]], url: str, leitura: _Leitura
) -> tuple[Campo, ...]:
    campos = (c for _, c in _campos_json_ld(nos, url))
    unicos = dict.fromkeys(campos)
    if len(unicos) > LIMITE_JSON_LD:
        leitura.completa = False
    return tuple(unicos)[:LIMITE_JSON_LD]


def _pedacos_json_ld(nos: list[dict[str, Any]], url: str) -> list[_Pedaco]:
    saida = []
    for no in nos:
        for propriedade in _PROPRIEDADES_DE_CONTATO:
            for valor in _valores(no, propriedade, url):
                saida.append(_Pedaco(valor, SELETOR_JSON_LD, "json", propriedade))
    return saida


def _servicos_json_ld(nos: list[dict[str, Any]], url: str) -> Iterator[Campo]:
    for tipo, campo in _campos_json_ld(nos, url):
        if tipo == _TIPO_SERVICO and campo.rotulo == f"{tipo}.name":
            yield Campo(campo.valor, campo.origem)


# ------------------------------------------------------------------ institucional


def nome_do_tipo(tipo: str) -> str:
    """`schema:Person` e `#Person` valem `Person`; a forma de URL já chega sem o caminho."""
    return tipo.rpartition(":")[2].rpartition("#")[2]


def e_tipo_de_pessoa(tipos: Iterable[str]) -> bool:
    return any(nome_do_tipo(t).casefold() in _TIPOS_DE_PESSOA for t in tipos)


def _lista(valor: Any) -> list[Any]:
    return valor[:LIMITE_LISTA] if isinstance(valor, list) else [valor]


def _enderecos(no: dict[str, Any]) -> Iterator[tuple[str, str]]:
    """(endereço montado, a parte mais longa dele, que serve de trecho)."""
    for objeto in _lista(no.get("address")):
        if not isinstance(objeto, dict):
            continue
        if "@type" in objeto and "PostalAddress" not in map(
            nome_do_tipo, _tipos(objeto)
        ):
            continue
        partes = [t for p in _PARTES_DO_ENDERECO if (t := _texto_seguro(objeto.get(p)))]
        valor = ", ".join(partes)
        if partes and len(valor) <= _LIMITE_DE_TEXTO:
            yield valor, max(partes, key=len)


def _declarado(
    propriedade: str,
    valor: str,
    trecho: str,
    tipos: tuple[str, ...],
    url: str,
) -> Declarado:
    original = valor
    mascarado = mascarar_cpf_no_nome(valor)
    if mascarado != valor:
        # O trecho tem de ser literal e não pode levar o CPF: a parte mais longa entre máscaras.
        valor = mascarado
        trecho = max(mascarado.split(CPF_MASCARA), key=len).strip()
    origem = Origem(url, SELETOR_JSON_LD, trecho[:LIMITE_TRECHO], original)
    return Declarado(propriedade, Campo(valor, origem), tipos)


def _descricoes(no: dict[str, Any]) -> list[str]:
    brutos = _lista(no.get("description"))
    return [t for b in brutos if (t := _texto_seguro(b, _LIMITE_DE_TEXTO))]


@lru_cache(maxsize=1)
def _sufixos() -> PublicSuffixList:
    return PublicSuffixList()


def _host_sem_esquema(texto: str) -> str:
    """O host de `outra.example/sobre`; vazio quando o começo não é um host."""
    inicio = _FIM_DO_HOST.split(texto, maxsplit=1)[0]
    achado = _HOST_SEM_ESQUEMA.fullmatch(inicio)
    return inicio if achado and not _arquivo_do_site(inicio) else ""


def _arquivo_do_site(inicio: str) -> bool:
    return inicio.rpartition(".")[2].lower() in _EXTENSOES_DE_PAGINA


def _dominio_registravel(endereco: str) -> str | None:
    """Domínio registrável do endereço escrito.

    `None` quando não é endereço de site nenhum (caminho desta página, URN); `""` quando é
    endereço, mas não se lê."""
    texto = endereco.strip()
    if _host_sem_esquema(texto):
        texto = "//" + texto
    try:
        partes = urlsplit(texto)
        # urlsplit só valida a porta ao ler .port e trata a porta vazia como ausente.
        if partes.port is None and partes.netloc.endswith(":"):
            return ""
        host = (partes.hostname or "").rstrip(".")
    except ValueError:
        return ""  # Endereço ilegível não é prova de que o nó é deste site.
    if partes.scheme not in ("", "http", "https"):
        return None
    if not host:
        return "" if partes.scheme or texto.startswith("//") else None
    if ":" in host or re.fullmatch(r"[0-9.]+", host):
        return host  # IP não tem domínio registrável.
    return _sufixos().privatesuffix(host) or host


def _site_da_url(texto: str) -> str | None:
    """O domínio da `url` de um nó, `None` para caminho deste site e `""` na forma incomum.

    Só conta como deste site o que é claramente dele. Forma incomum não prova de quem é o nó:
    esquema que não é `http` nem `https`, barra invertida, esquema sem as duas barras, host sem
    esquema seguido direto de consulta ou âncora, e começo com ponto que não é host."""
    inicio = _FIM_DO_HOST.split(texto, maxsplit=1)[0]
    if host := _host_sem_esquema(texto):
        comum = texto[len(host) :][:1] in ("", "/")
    elif ":" in inicio:
        comum = inicio.lower() in ("http:", "https:")
    else:
        comum = (
            inicio in (".", "..")
            or _PONTOS.isdisjoint(inicio)
            or _arquivo_do_site(inicio)
        )
    return _dominio_registravel(texto) if comum and "\\" not in texto else ""


def _sites_do_no(no: dict[str, Any], url: str) -> set[str]:
    """Os domínios das `url` que o nó declara; caminho relativo vale o desta página.

    `url` que não é texto, como um objeto com `@id`, ou que não se lê entra como `""`: o nó
    declara um site, e não se sabe qual."""
    daqui = _dominio_registravel(url) or ""
    sites: set[str] = set()
    for valor in _lista(no.get("url")):
        if valor is None or (isinstance(valor, str) and not valor.strip()):
            continue
        texto = _texto_seguro(valor, LIMITE_URL)
        site = _site_da_url(texto) if texto else ""
        sites.add(daqui if site is None else site)
    return sites


def _de_outro_site(no: dict[str, Any], url: str) -> bool:
    """Pela `url`; sem ela, pelo `@id` com endereço de outro domínio."""
    daqui = _dominio_registravel(url) or ""
    sites = _sites_do_no(no, url)
    if sites:
        return daqui not in sites
    identificador = _texto_seguro(no.get("@id"))
    dominio = _dominio_registravel(identificador) if identificador else None
    return dominio is not None and dominio != daqui


def _referenciados(topo: list[dict[str, Any]]) -> frozenset[str]:
    """Os `@id` que um nó do topo cita por dentro, fora o dele mesmo."""
    citados: set[str] = set()
    for no in topo:
        proprio = no.get("@id")
        pilha: list[Any] = [v for chave, v in no.items() if chave != "@graph"]
        while pilha:
            item = pilha.pop()
            if isinstance(item, list):
                pilha.extend(item)
            elif isinstance(item, dict):
                citado = item.get("@id")
                if isinstance(citado, str) and citado != proprio:
                    citados.add(citado)
                pilha.extend(item.values())
    return frozenset(citados)


def _e_organizacao(no: dict[str, Any]) -> bool:
    tipos = _tipos(no)
    nomes = map(nome_do_tipo, tipos)
    return not (e_tipo_de_pessoa(tipos) or TIPOS_DE_ORGANIZACAO.isdisjoint(nomes))


def _identificadores(nos: list[dict[str, Any]]) -> set[str]:
    return {i for no in nos if isinstance(i := no.get("@id"), str)}


class _Escolha(NamedTuple):
    """Os nós da empresa do site e as organizações citadas que ficaram de fora."""

    empresa: list[dict[str, Any]]
    citados: list[dict[str, Any]]


def _nos_da_empresa(topo: list[dict[str, Any]], url: str) -> _Escolha:
    """Os nós do topo que podem falar pela empresa do site.

    Se há organização que declara a `url` deste domínio, só ela (e o que tem o mesmo `@id`).
    Senão, fica fora o nó de outro site e o que outro nó cita por `@id`.
    Nos dois casos, separamos as organizações citadas sem site para explicar a perda."""
    daqui = _dominio_registravel(url) or ""
    proprios = [
        no for no in topo if _e_organizacao(no) and daqui in _sites_do_no(no, url)
    ]
    mesmos = _identificadores(proprios)
    vistos = set(map(id, proprios))
    referenciados = _referenciados(topo)
    escolha = _Escolha([], [])
    for no in topo:
        ids = _identificadores([no])
        if id(no) in vistos or ids & mesmos:
            escolha.empresa.append(no)
        elif _de_outro_site(no, url):
            continue
        elif ids & referenciados:
            if _e_organizacao(no):
                escolha.citados.append(no)
        elif not proprios:
            escolha.empresa.append(no)
    return escolha


def _institucionais_do_no(
    no: dict[str, Any], url: str, mantidos: frozenset[Campo]
) -> Iterator[tuple[str, str, str]]:
    """(propriedade, valor, trecho) do que um nó declara."""
    # Nó que o limite de campos cortou não propõe razão social.
    if all(c in mantidos for _, c in _campos_json_ld([no], url)):
        yield from (("legalName", n, n) for n in _valores(no, "legalName", url))
    yield from (("address", valor, trecho) for valor, trecho in _enderecos(no))
    yield from (("description", t, t) for t in _descricoes(no))


def _declarados(
    nos: list[dict[str, Any]], url: str, mantidos: frozenset[Campo]
) -> tuple[Declarado, ...]:
    """Razão social, endereço e descrição dos nós recebidos. Nó de pessoa fica fora."""
    saida: dict[str, dict[tuple[str, tuple[str, ...]], Declarado]] = {
        "legalName": {},
        "address": {},
        "description": {},
    }
    for no in nos:
        tipos = tuple(map(nome_do_tipo, _tipos(no)))
        if e_tipo_de_pessoa(tipos):
            continue
        for propriedade, valor, trecho in _institucionais_do_no(no, url, mantidos):
            vistos = saida[propriedade]
            limite = LIMITE_JSON_LD if propriedade == "legalName" else LIMITE_LISTA
            if len(vistos) < limite:
                vistos.setdefault(
                    (valor, tipos), _declarado(propriedade, valor, trecho, tipos, url)
                )
    return tuple(d for vistos in saida.values() for d in vistos.values())


def _nomes_de_pessoa(nos: list[dict[str, Any]], url: str) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            # Mascarado como a razão social, para os dois continuarem comparáveis.
            mascarar_cpf_no_nome(valor).casefold()
            for no in nos
            if e_tipo_de_pessoa(_tipos(no))
            for propriedade in ("name", "legalName")
            for valor in _valores(no, propriedade, url)
        )
    )


# ------------------------------------------------------------------ CNPJ


def _forma_inequivoca(achado: re.Match[str]) -> bool:
    numero = achado.group()
    # O texto já está compactado. Basta olhar o rótulo local, mesmo em blocos longos.
    prefixo = achado.string[max(0, achado.start() - 8) : achado.start()]
    rotulado = _ROTULO_CNPJ.search(prefixo) is not None
    if _MASCARA_CNPJ.fullmatch(numero):
        # Um ponto seguido de espaço pode ser o fim de uma frase independente.
        if " " in numero and not rotulado:
            return numero.count(".") == 2 and "/" in numero and "-" in numero
        return True
    # Só espaços entre grupos exigem o rótulo e a divisão exata da máscara.
    # Não formar um CNPJ concatenando, por exemplo, dois números de sete dígitos.
    return rotulado and _GRUPOS_CNPJ.fullmatch(numero) is not None


def _cnpjs(pedacos: list[_Pedaco], url: str, leitura: _Leitura) -> tuple[Campo, ...]:
    def achados() -> Iterator[Campo]:
        for pedaco in pedacos:
            for achado in _RE_CNPJ.finditer(pedaco.texto):
                if not _forma_inequivoca(achado):
                    leitura.completa = False
                    continue
                try:
                    cnpj = normalizar_cnpj(achado.group())
                except IdentidadeInvalida:
                    leitura.completa = False
                    continue
                yield Campo(cnpj, _origem(url, pedaco, *achado.span()))

    return _unicos(achados(), leitura=leitura)


# ------------------------------------------------------------------ contatos


def _contatos(pedacos: list[_Pedaco]) -> list[tuple[_Pedaco, dict[str, Any]]]:
    return [
        (
            p,
            extrair_contatos(
                re.split(r"[?#]", p.texto, maxsplit=1)[0]
                if p.tipo == "href"
                else p.texto
            ),
        )
        for p in pedacos
    ]


def _emails(
    contatos: list[tuple[_Pedaco, dict[str, Any]]], url: str
) -> tuple[Campo, ...]:
    return _unicos(
        campo
        for p, achados in contatos
        if p.propriedade in ("", "email")
        and not (p.tipo == "href" and p.texto.lower().startswith("tel:"))
        for e in achados["emails"]
        for campo in _email(url, p, str(e["email"]))
    )


def _telefones(
    contatos: list[tuple[_Pedaco, dict[str, Any]]], url: str
) -> tuple[Campo, ...]:
    return _unicos(
        campo
        for p, achados in contatos
        if p.propriedade in ("", "telephone")
        and not (p.tipo == "href" and p.texto.lower().startswith("mailto:"))
        for t in achados["telefones"]
        for campo in _telefone(url, p, str(t["e164"]))
    )


def _e164_de_whatsapp(digitos: str) -> str | None:
    """Normaliza o número de um link pelo mesmo critério de `raio_x.contatos`."""
    telefones = extrair_contatos(f"wa.me/{digitos}")["telefones"]
    return str(telefones[0]["e164"]) if telefones else None


def _digitos_do_link(href: str) -> str | None:
    """Número escrito no link do próprio site. Link sem número (botão genérico) dá `None`."""
    try:
        partes = urlsplit(href.strip())
    except ValueError:
        return None
    host = (partes.hostname or "").removeprefix("www.")
    if partes.scheme not in ("http", "https"):
        return None
    if host == "wa.me":
        achado = _RE_WA_ME.fullmatch(partes.path)
        return achado.group(1) if achado else None
    if host in _HOSTS_WHATSAPP and partes.path.rstrip("/") == "/send":
        fones = parse_qs(partes.query).get("phone", [])
        if len(fones) == 1 and _RE_FONE_WA.fullmatch(fones[0]):
            return fones[0].lstrip("+")
    return None


def _whatsapp_de_links(arvore: Any, url: str, divergentes: set[Any]) -> Iterator[Campo]:
    for ancora in arvore.iter("a"):
        href = str(ancora.get("href") or "")
        digitos = _digitos_do_link(href)
        e164 = _e164_de_whatsapp(digitos) if digitos else None
        if e164 and ancora not in divergentes:
            host = "wa.me" if "wa.me" in href else "whatsapp.com"
            origem = Origem(
                url,
                f'a[href*="{host}"]',
                _compactar(ancora.text_content())[:LIMITE_TRECHO],
                digitos or "",
            )
            yield Campo(e164, origem)


def _whatsapp_de_texto(pedacos: list[_Pedaco], url: str) -> Iterator[Campo]:
    """Número que o texto declara logo depois da palavra WhatsApp (o primeiro que couber)."""
    for pedaco in pedacos:
        if pedaco.tipo != "texto":
            continue
        for declarado in _RE_ZAP.finditer(pedaco.texto):
            telefones = extrair_contatos(declarado.group("resto"))["telefones"]
            elegiveis = [t for t in telefones if t["whatsapp"]]
            if elegiveis:
                yield from _telefone(url, pedaco, str(elegiveis[0]["e164"]))


# ------------------------------------------------------------------ serviços e links


def _item_de_servico(item: Any, url: str) -> Campo | None:
    texto = _texto_seguro(item.text_content(), _LIMITE_SERVICO)
    return Campo(texto, Origem(url, _seletor(item), texto)) if texto else None


def _irmaos_ate_o_proximo_titulo(titulo: Any) -> Iterator[Any]:
    nivel = int(titulo.tag[1])
    for irmao in titulo.itersiblings():
        if (
            isinstance(irmao.tag, str)
            and irmao.tag in _TITULOS
            and int(irmao.tag[1]) <= nivel
        ):
            return
        yield irmao


def _itens_sob_titulos(arvore: Any) -> Iterator[Any]:
    for titulo in arvore.iter(*sorted(_TITULOS)):
        if (
            _sem_acento(_compactar(titulo.text_content())).strip(" :")
            in _TITULOS_DE_SERVICOS
        ):
            for irmao in _irmaos_ate_o_proximo_titulo(titulo):
                if isinstance(irmao.tag, str):
                    yield from irmao.iter("li")


def _secoes_de_servicos(arvore: Any) -> frozenset[Any]:
    """Seções que o `id` marca como de serviços. Lida antes da limpeza, que descarta o `id`."""
    return frozenset(
        secao
        for secao in arvore.iter("section", "div")
        if _sem_acento(secao.get("id") or "") in _IDS_DE_SERVICOS
    )


def _itens_em_secoes(arvore: Any, marcadas: frozenset[Any]) -> Iterator[Any]:
    for secao in arvore.iter("section", "div"):
        if secao in marcadas:
            yield from secao.iter("li")


def _servicos(
    arvore: Any, marcadas: frozenset[Any], nos: list[dict[str, Any]], url: str
) -> tuple[Campo, ...]:
    itens = (*_itens_sob_titulos(arvore), *_itens_em_secoes(arvore, marcadas))
    do_html = (c for i in itens if (c := _item_de_servico(i, url)))
    return _unicos((*do_html, *_servicos_json_ld(nos, url)), LIMITE_LISTA)


def _link(href: str, base: str) -> str | None:
    """URL http(s) absoluta, sem fragmento nem credencial; senão `None`."""
    bruto = href.strip()
    if not bruto or bruto.startswith("#") or len(bruto) > LIMITE_URL:
        return None
    try:
        partes = urlsplit(urljoin(base, bruto))
        partes.port  # noqa: B018 - porta inválida levanta ValueError
    except ValueError:
        return None
    if partes.scheme not in ("http", "https") or not partes.hostname:
        return None
    if partes.username is not None or partes.password is not None:
        return None
    return urlunsplit(partes._replace(fragment=""))


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.")


def _institucional(link: str, texto: str) -> bool:
    caminho = [_sem_acento(s).replace("-", " ") for s in urlsplit(link).path.split("/")]
    nomes = {_sem_acento(texto).strip(" :"), *caminho}
    return bool(nomes & _PAGINAS_INSTITUCIONAIS)


def _perfil(href: str, url: str, seletor: str) -> Campo | None:
    if len(href) > LIMITE_URL or "\\" in href:
        return None
    perfil = _PERFIL_INSTAGRAM.fullmatch(href)
    if not perfil:
        return None
    nome = perfil["nome"]
    if nome.lower() in _ROTAS_INSTAGRAM or nome.strip(".") != nome or ".." in nome:
        return None
    valor = empresas.normalizar_recurso("perfil_plataforma", f"instagram/{nome}")
    return Campo(valor, Origem(url, seletor, nome, href[: perfil.end("nome")]))


def _perfis_declarados(arvore: Any, url: str) -> Iterator[Campo]:
    """Leia o href da árvore limpa sem resolver caminhos ou decodificar escapes."""
    for posicao, ancora in enumerate(arvore.iter("a"), start=1):
        href = str(ancora.get("href") or "")
        if campo := _perfil(href, url, f"(//a)[{posicao}]/@href"):
            yield campo


def _perfis_json(nos: list[dict[str, Any]], url: str) -> Iterator[Campo]:
    for no in nos:
        for href in _lista(no.get("sameAs"))[:LIMITE_LISTA]:
            if isinstance(href, str) and (campo := _perfil(href, url, SELETOR_JSON_LD)):
                yield campo


def _recusas(
    nos: list[dict[str, Any]], escolha: _Escolha, url: str
) -> Iterator[tuple[str, str]]:
    validos = {id(no) for no in escolha.empresa if _e_organizacao(no)}
    citados = set(map(id, escolha.citados))
    for no in nos:
        if id(no) in validos:
            continue
        motivo = "organizacao_citada" if id(no) in citados else "contato_de_terceiro"
        partes = _pedacos_json_ld([no], url)
        contatos = _contatos(partes)
        for campo, valores in (
            ("cnpj", _cnpjs(partes, url, _Leitura())),
            ("telefone", _telefones(contatos, url)),
            ("email", _emails(contatos, url)),
            ("perfil_social", tuple(_perfis_json([no], url))),
        ):
            for _ in valores:
                yield campo, motivo


def _agregador(link: str) -> bool:
    partes = urlsplit(link)
    host = _host(link)
    if any(host == d or host.endswith(f".{d}") for d in _AGREGADORES):
        return True
    google = host.startswith("google.") or host.startswith("maps.google.")
    return google and partes.path.startswith("/maps")


def _links(arvore: Any, url: str) -> tuple[tuple[Campo, ...], tuple[Campo, ...]]:
    institucionais: list[Campo] = []
    agregadores: list[Campo] = []
    for ancora in arvore.iter("a"):
        link = _link(str(ancora.get("href") or ""), url)
        if not link:
            continue
        texto = _compactar(ancora.text_content())
        campo = Campo(link, Origem(url, "a[href]", texto[:LIMITE_TRECHO]))
        if _agregador(link):
            agregadores.append(campo)
        elif _host(link) == _host(url) and _institucional(link, texto):
            institucionais.append(campo)
    return (
        _unicos(institucionais, LIMITE_LISTA),
        _unicos(agregadores, LIMITE_LISTA),
    )


# ------------------------------------------------------------------ entrada principal


def _whatsapps(
    arvore: Any, pedacos: list[_Pedaco], url: str, divergentes: set[Any]
) -> tuple[Campo, ...]:
    return _unicos(
        (
            *_whatsapp_de_links(arvore, url, divergentes),
            *_whatsapp_de_texto(pedacos, url),
        )
    )


def extrair(url: str, html: str) -> DadosDoSite:
    """Extrai os campos de uma página. Sem rede e sem IA; `ExtracaoInvalida` se a entrada não serve."""
    url = _validar_url(url)
    leitura = _Leitura()
    arvore = _ler_arvore(_validar_html(html), leitura)
    nos, topo = _nos_json_ld(arvore, leitura)
    secoes = _secoes_de_servicos(arvore)
    limpar_arvore(arvore)
    divergentes = {a for a in arvore.iter("a") if _diverge(a)}
    da_pagina, identidade = _pedacos_da_pagina(arvore, divergentes)
    do_json = _pedacos_json_ld(nos, url)
    escolha = _nos_da_empresa(topo, url)
    proprios = [no for no in escolha.empresa if _e_organizacao(no)]
    da_empresa = _pedacos_json_ld(proprios, url)
    pedacos = da_empresa + da_pagina
    contatos = _contatos(pedacos)
    institucionais, agregadores = _links(arvore, url)
    json_ld = _json_ld(nos, url, leitura)
    cnpjs = _cnpjs(do_json + identidade, url, leitura)
    identificadores = [p for p in da_empresa if p.propriedade == "taxID"]
    identificadores.extend(p for p in identidade if p.tipo == "texto")
    aceitos = {c.valor: c for c in _cnpjs(identificadores, url, _Leitura())}
    recusas = tuple(_recusas(nos, escolha, url))
    return DadosDoSite(
        url=url,
        json_ld=json_ld,
        cnpjs=tuple(aceitos.get(c.valor, c) for c in cnpjs),
        cnpjs_alheios=frozenset(c.valor for c in cnpjs if c.valor not in aceitos),
        perfis_json=_unicos(_perfis_json(proprios, url), LIMITE_LISTA),
        descartes_contato=recusas
        + (("telefone", "numero_divergente"),) * len(divergentes),
        identidade_completa=leitura.completa,
        servicos=_servicos(arvore, secoes, nos, url),
        links_institucionais=institucionais,
        links_agregadores=agregadores,
        emails=_emails(contatos, url),
        telefones=_telefones(contatos, url),
        whatsapps=_whatsapps(arvore, pedacos, url, divergentes),
        perfis_declarados=_unicos(_perfis_declarados(arvore, url), LIMITE_LISTA),
        declarados=_declarados(escolha.empresa, url, frozenset(json_ld)),
        citados=_declarados(escolha.citados, url, frozenset(json_ld)),
        nomes_de_pessoa=_nomes_de_pessoa(nos, url),
    )


def campos_da_empresa(dados: DadosDoSite) -> Iterator[tuple[str, Campo]]:
    """Campos elegíveis e sua grafia na fonte, na mesma ordem para proposta e conferência."""
    yield from (("cnpj", c) for c in dados.cnpjs if c.valor not in dados.cnpjs_alheios)
    pessoas = frozenset(dados.nomes_de_pessoa)
    nomes = {
        "legalName": "razao_social",
        "address": "endereco",
        "description": "descricao_institucional",
    }
    for d in dados.declarados:
        if TIPOS_DE_ORGANIZACAO.isdisjoint(d.tipos) or e_tipo_de_pessoa(d.tipos):
            continue
        if d.propriedade == "legalName" and d.campo.valor.casefold() in pessoas:
            continue
        yield nomes[d.propriedade], d.campo
    numeros = (*dados.telefones, *dados.whatsapps)
    # Uma âncora pode repetir o número como texto. O destino é a prova mais específica.
    prioridade = {"organizacao": 0, "link": 1, "texto": 2}
    por_numero: dict[str, Campo] = {}
    for t in numeros:
        anterior = por_numero.setdefault(t.valor, t)
        if prioridade[t.origem.via] < prioridade[anterior.origem.via]:
            por_numero[t.valor] = t
    yield from (("telefone", t) for t in por_numero.values())
    yield from (("email", e) for e in dados.emails)
    yield from (
        ("perfil_social", p) for p in (*dados.perfis_json, *dados.perfis_declarados)
    )
