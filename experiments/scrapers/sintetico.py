"""Sites sintéticos (só domínios reservados, conteúdo inventado) e o servidor em loopback."""

import csv
import json
import threading
import time
from dataclasses import dataclass, field, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HTML = "text/html; charset=utf-8"
TEXTO = "text/plain; charset=utf-8"
META_SINTETICA = 2  # sites medidos por perfil no comando `sintetico`.
CAMINHO_TERMOS = "/termos"


@dataclass(frozen=True)
class Pagina:
    """`status=0` derruba a conexão sem responder (simula erro de rede)."""

    status: int = 200
    corpo: str = ""
    tipo: str = HTML
    location: str | None = None


@dataclass(frozen=True)
class SiteSintetico:
    perfil: str
    host: str
    paginas: dict[str, Pagina]
    robots: Pagina | None = None  # None: o servidor responde 404 a /robots.txt.
    gabarito: dict[str, list[str]] = field(default_factory=dict)
    esperado: tuple[str, str | None] = ("coletado", None)
    caminho: str = "/"
    papel: str = "titular"
    termos_na_entrada: bool = False  # a amostra traz a URL da página de termos.

    @property
    def url(self) -> str:
        return f"http://{self.host}{self.caminho}"

    @property
    def termos_url(self) -> str | None:
        return f"http://{self.host}{CAMINHO_TERMOS}" if self.termos_na_entrada else None


def _json_ld(nome: str, tipo: str, email: str, telefone: str) -> str:
    dados = {
        "@context": "https://schema.org",
        "@type": tipo,
        "name": nome,
        "description": "Descrição sintética.",
        "email": email,
        "telephone": telefone,
    }
    return f'<script type="application/ld+json">{json.dumps(dados)}</script>'


def _microdados(nome: str, tipo: str, email: str, telefone: str) -> str:
    return (
        f'<div itemscope itemtype="https://schema.org/{tipo}"><h1 itemprop="name">{nome}</h1>'
        f'<span itemprop="email">{email}</span><span itemprop="telephone">{telefone}</span></div>'
    )


def _documento(nome: str, descricao: str, estrutura: str, corpo: str = "") -> str:
    return (
        f'<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">'
        f"<title>{nome} | Início</title>"
        f'<meta name="description" content="{descricao}">'
        f'<meta property="og:site_name" content="{nome}">{estrutura}</head>'
        f"<body><h1>{nome}</h1>{corpo}</body></html>"
    )


def _completo(
    perfil: str,
    host: str,
    nome: str,
    tipo: str,
    formato: str = "jsonld",
    robots: Pagina | None = None,
    extra_head: str = "",
    corpo: str = "",
    telefone_estruturado: bool = True,
) -> SiteSintetico:
    slug = host.split(".")[0]
    email, telefone = (
        f"contato@{host}",
        f"(11) 5550-{1000 + sum(map(ord, slug)) % 9000:04d}",
    )
    descricao = f"Descrição sintética de {nome}."
    fonte = {"jsonld": _json_ld, "microdados": _microdados}
    if formato == "grafo":
        grafo = {
            "@context": "https://schema.org",
            "@graph": [
                {"@type": tipo, "name": nome, "email": email, "telephone": telefone}
            ],
        }
        estrutura = f'<script type="application/ld+json">{json.dumps(grafo)}</script>'
    else:
        estrutura = fonte[formato](
            nome, tipo, email, telefone if telefone_estruturado else ""
        )
        if not telefone_estruturado:
            corpo += f"<p>Telefone: {telefone}</p>"
    gabarito = {
        "titulo": [f"{nome} | Início"],
        "descricao": [descricao],
        "nome": [nome],
        "email": [email],
        "telefone": [telefone],
        "tipo_schema": [tipo],
        "nome_og": [nome],
    }
    pagina = Pagina(corpo=_documento(nome, descricao, estrutura + extra_head, corpo))
    return SiteSintetico(perfil, host, {"/": pagina}, robots, gabarito)


def _recusado(
    perfil: str,
    host: str,
    motivo: str,
    robots: Pagina | None,
    pagina: Pagina | None = None,
) -> SiteSintetico:
    paginas = {"/": pagina or Pagina(corpo=_documento("Recusado", "x", ""))}
    return SiteSintetico(perfil, host, paginas, robots, {}, ("nao_testavel", motivo))


def _pagina_html(texto: str) -> Pagina:
    return Pagina(
        corpo=f"<html><head><title>Termos</title></head><body>{texto}</body></html>"
    )


TERMOS_LIVRES = _pagina_html("<p>Termos de uso. O conteúdo do site é público.</p>")
TERMOS_PROIBEM = _pagina_html(
    "<p>É proibida a coleta de conteúdo por meios automatizados.</p>"
)


def _com_termos(site: SiteSintetico, pagina: Pagina | None) -> SiteSintetico:
    """URL de termos na amostra; `pagina=None` deixa a página de termos ausente (404)."""
    paginas = dict(site.paginas)
    if pagina is not None:
        paginas[CAMINHO_TERMOS] = pagina
    return replace(site, paginas=paginas, termos_na_entrada=True)


def _reserva(site: SiteSintetico) -> SiteSintetico:
    return replace(site, papel="reserva")


def _coletaveis() -> list[SiteSintetico]:
    produto = '<script type="application/ld+json">{"@context":"https://schema.org","@type":"Product","name":"Cadeira Modelo X"}</script>'
    preenchimento = "".join(
        f"<p>Parágrafo sintético {i} sobre o serviço.</p>" for i in range(700)
    )
    formulario = (
        '<form><div class="g-recaptcha" data-sitekey="chave-sintetica"></div></form>'
        + preenchimento
    )
    robots_parcial = Pagina(
        corpo="User-agent: *\nDisallow: /admin\nAllow: /admin/publico\n", tipo=TEXTO
    )
    atraso_2 = Pagina(corpo="User-agent: *\nCrawl-delay: 2\n", tipo=TEXTO)
    return [
        _com_termos(
            _completo(
                "ecommerce",
                "loja-alfa.example.com",
                "Loja Alfa",
                "Organization",
                extra_head=produto,
                robots=robots_parcial,
            ),
            TERMOS_LIVRES,
        ),
        _completo(
            "ecommerce",
            "mercado-beta.example.org",
            "Mercado Beta",
            "Store",
            "microdados",
        ),
        _reserva(
            _completo("ecommerce", "reserva-loja.example.org", "Reserva Loja", "Store")
        ),
        _completo(
            "b2b_servicos",
            "consultoria-gama.example.net",
            "Consultoria Gama",
            "ProfessionalService",
        ),
        _completo(
            "b2b_servicos",
            "engenharia-delta.example.com",
            "Engenharia Delta",
            "Organization",
            "microdados",
            telefone_estruturado=False,
        ),
        _completo(
            "clinica", "clinica-epsilon.example.org", "Clínica Épsilon", "MedicalClinic"
        ),
        _reserva(
            _completo(
                "clinica",
                "odonto-zeta.example.net",
                "Odonto Zeta",
                "Dentist",
                "microdados",
            )
        ),
        _com_termos(
            _completo(
                "saas", "app-eta.example.com", "App Eta", "SoftwareApplication", "grafo"
            ),
            None,
        ),
        _reserva(
            _com_termos(
                _completo(
                    "saas",
                    "plataforma-teta.example.org",
                    "Plataforma Teta",
                    "SoftwareApplication",
                    corpo=formulario,
                ),
                TERMOS_LIVRES,
            )
        ),
        _com_termos(
            _completo(
                "outro",
                "associacao-iota.example.net",
                "Associação Iota",
                "Organization",
                robots=atraso_2,
            ),
            TERMOS_LIVRES,
        ),
    ]


def _recusados() -> list[SiteSintetico]:
    desafio = Pagina(
        corpo="<html><head><title>Verificação</title></head><body><div class='g-recaptcha'></div>captcha</body></html>"
    )
    return [
        _com_termos(
            _recusado("clinica", "termos-proibem.example.com", "termos_proibem", None),
            TERMOS_PROIBEM,
        ),
        _recusado(
            "saas",
            "login-exigido.example.net",
            "exige_login",
            None,
            Pagina(status=401, corpo="<html>entre</html>"),
        ),
        _recusado(
            "outro",
            "bloqueio-robots.example.com",
            "robots_proibe",
            Pagina(corpo="User-agent: *\nDisallow: /\n", tipo=TEXTO),
        ),
        *[
            _reserva(site)
            for site in [
                _recusado(
                    "outro",
                    "robots-fora.example.org",
                    "robots_proibe",
                    Pagina(status=503),
                ),
                _recusado(
                    "outro", "robots-negado.example.net", "bloqueio", Pagina(status=403)
                ),
                _recusado(
                    "outro", "desafio-captcha.example.com", "bloqueio", None, desafio
                ),
                _recusado(
                    "outro",
                    "pagina-negada.example.org",
                    "bloqueio",
                    None,
                    Pagina(status=403, corpo="<html>negado</html>"),
                ),
                _recusado(
                    "outro",
                    "salto-externo.example.net",
                    "redirecionamento_externo",
                    None,
                    Pagina(status=302, location="http://destino-externo.example.com/"),
                ),
                _recusado(
                    "outro",
                    "atraso-excessivo.test",
                    "crawl_delay_acima_do_limite",
                    Pagina(corpo="User-agent: *\nCrawl-delay: 3600\n", tipo=TEXTO),
                ),
                _com_termos(
                    _recusado(
                        "outro",
                        "termos-bloqueados.example.org",
                        "termos_bloqueados",
                        None,
                    ),
                    Pagina(status=403, corpo="<html>negado</html>"),
                ),
            ]
        ],
    ]


def sites_sinteticos() -> list[SiteSintetico]:
    """Na ordem da amostra: titulares e reservas de cada perfil, em ordem de uso."""
    ausente = SiteSintetico(
        "b2b_servicos",
        "pagina-ausente.example.com",
        {},
        None,
        {},
        ("falha", "http_404"),
    )
    return [*_coletaveis(), ausente, *_recusados()]


def escrever_amostra(sites: list[SiteSintetico], pasta: Path) -> tuple[Path, Path]:
    """Grava amostra.csv (perfil,url,termos_url,papel) e gabarito.json (url -> campos)."""
    pasta.mkdir(parents=True, exist_ok=True)
    amostra, gabarito = pasta / "amostra.csv", pasta / "gabarito.json"
    with amostra.open("w", encoding="utf-8", newline="") as arquivo:
        escritor = csv.writer(arquivo)
        escritor.writerow(["perfil", "url", "termos_url", "papel"])
        escritor.writerows(
            [s.perfil, s.url, s.termos_url or "", s.papel] for s in sites
        )
    gabarito.write_text(
        json.dumps({s.url: s.gabarito for s in sites}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    return amostra, gabarito


class ServidorSintetico:
    """Serve os sites por Host em 127.0.0.1 (porta efêmera) e registra cada requisição."""

    def __init__(self, sites: list[SiteSintetico]) -> None:
        self.requisicoes: list[tuple[float, str, str]] = []
        self._trava = threading.Lock()
        self._sites = {s.host: s for s in sites}
        servidor = self

        class Manipulador(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 — nome fixo da API do http.server.
                host = (self.headers.get("Host") or "").split(":")[0].lower()
                servidor._atender(self, host, self.path)

            def log_message(self, *_: object) -> None:
                return

        self._http = ThreadingHTTPServer(("127.0.0.1", 0), Manipulador)
        self._http.daemon_threads = True
        self.porta = self._http.server_address[1]

    def trocar_site(self, site: SiteSintetico) -> None:
        """Muda o que o servidor responde para o host do site (por exemplo, entre rodadas)."""
        with self._trava:
            self._sites = {**self._sites, site.host: site}

    def _pagina(self, host: str, caminho: str) -> Pagina:
        site = self._sites.get(host)
        if site is None:
            return Pagina(404, "host desconhecido", TEXTO)
        if caminho.split("?")[0] == "/robots.txt":
            return site.robots or Pagina(404, "sem robots", TEXTO)
        return site.paginas.get(caminho.split("?")[0], Pagina(404, "ausente", TEXTO))

    def _atender(
        self, manipulador: BaseHTTPRequestHandler, host: str, caminho: str
    ) -> None:
        with self._trava:
            self.requisicoes.append((time.time(), host, caminho))
        pagina = self._pagina(host, caminho)
        if pagina.status == 0:
            manipulador.close_connection = True
            return
        corpo = pagina.corpo.encode("utf-8")
        manipulador.send_response(pagina.status)
        manipulador.send_header("Content-Type", pagina.tipo)
        manipulador.send_header("Content-Length", str(len(corpo)))
        if pagina.location:
            manipulador.send_header("Location", pagina.location)
        manipulador.end_headers()
        manipulador.wfile.write(corpo)

    def gravar_requisicoes(self, caminho: Path) -> None:
        """Uma linha JSON por requisição recebida: instante, Host e caminho."""
        with self._trava, caminho.open("w", encoding="utf-8") as arquivo:
            for instante, host, rota in self.requisicoes:
                linha = {"ts": instante, "host": host, "caminho": rota}
                arquivo.write(json.dumps(linha) + "\n")

    def __enter__(self) -> "ServidorSintetico":
        threading.Thread(target=self._http.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self._http.shutdown()
        self._http.server_close()
