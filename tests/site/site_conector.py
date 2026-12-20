"""Apoio dos testes do conector de site (#171): sites falsos, transporte e Policy Gate reais.

Só dados sintéticos: domínios reservados (`example.com`, `example.org`, `example.net`) e CNPJs
gerados por `cnpj_sintetico`. O servidor é um `httpx.MockTransport`, o relógio e a espera são
falsos e o DNS devolve um endereço público de documentação; nada abre rede.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from catalogo_sintetico import cnpj_sintetico
from transporte_falso import HTML, Relogio, Rota, Servidor, pagina

from raio_x.site.conector import BuscadorSite, ConectorSite, abrir_transporte
from raio_x.site.transporte import Limites, Transporte

PUBLICO = "93.184.216.34"
SITE = "https://example.com"
OUTRO = "https://www.example.org"
TERCEIRO = "https://www.example.net"
CNPJ = cnpj_sintetico(11)
CNPJ_OUTRO = cnpj_sintetico(12)


def formatado(cnpj: str) -> str:
    return f"{cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}"


def html(corpo: str, titulo: str = "Clínica Teste") -> bytes:
    texto = f"<!doctype html><html><head><title>{titulo}</title></head><body>{corpo}</body></html>"
    return texto.encode("utf-8")


def menu(base: str = SITE) -> str:
    return (
        f'<nav><a href="{base}/sobre">Quem somos</a> <a href="/servicos">Serviços</a> '
        f'<a href="{base}/contato">Fale conosco</a> <a href="/agendamento">Agendar consulta</a> '
        f'<a href="{OUTRO}/sobre">Sobre o parceiro</a> <a href="/blog">Blog</a></nav>'
    )


def site_completo(base: str = SITE, cnpj: str = CNPJ) -> dict[str, Rota]:
    """Site de uma clínica sintética: inicial, sobre, serviços, contato e agendamento."""
    descricao = (
        "Atendimento humanizado com equipe multidisciplinar, horário marcado e retorno incluído. "
        * 3
    )
    return {
        f"{base}/": pagina(
            html(
                f"<h1>Clínica Teste</h1>{menu(base)}<p>{descricao}</p>"
                f"<p>Clínica Teste Ltda — CNPJ {formatado(cnpj)}</p>"
            )
        ),
        f"{base}/sobre": pagina(
            html(
                f"<h1>Quem somos</h1><p>Fundada para cuidar de pessoas. {descricao}</p>",
                "Sobre",
            )
        ),
        f"{base}/servicos": pagina(
            html(
                "<h1>Nossos serviços</h1><ul><li>Fisioterapia</li><li>Pilates</li></ul>"
                + descricao,
                "Serviços",
            )
        ),
        f"{base}/contato": pagina(
            html(
                "<h1>Contato</h1><p>Telefone: (21) 3333-4444</p>"
                '<p><a href="mailto:contato@clinica.example">contato@clinica.example</a></p>'
                + descricao,
                "Contato",
            )
        ),
        f"{base}/agendamento": pagina(
            html(
                "<h1>Agende sua consulta</h1><p>Escolha o dia.</p>" + descricao,
                "Agendamento",
            )
        ),
    }


def aprovada(url: str) -> dict[str, Any]:
    """Guardrail de URL sintético: aprova. (O real bloqueia os domínios reservados de teste.)"""
    return {"decisao": "APROVADA", "url_limpa": url, "motivos": ""}


def dns_publico(_host: str, _porta: int = 443) -> list[str]:
    return [PUBLICO]


@dataclass
class Ambiente:
    relogio: Relogio
    servidor: Servidor

    def transporte(self, limites: Limites | None = None) -> Transporte:
        return abrir_transporte(
            limites,
            cliente=self.servidor.cliente(),
            relogio=self.relogio.agora,
            dormir=self.relogio.dormir,
            resolvedor_dns=dns_publico,
            guardrail_url=aprova_tudo,
        )

    def conector(self, limites: Limites | None = None) -> ConectorSite:
        return ConectorSite(self.transporte(limites))

    def buscador(self, limites: Limites | None = None) -> BuscadorSite:
        return BuscadorSite(
            limites,
            cliente=self.servidor.cliente(),
            relogio=self.relogio.agora,
            dormir=self.relogio.dormir,
            resolvedor_dns=dns_publico,
            guardrail_url=aprova_tudo,
        )


aprova_tudo: Callable[[str], dict[str, Any]] = aprovada


def ambiente(rotas: Mapping[str, Rota] | None = None) -> Ambiente:
    relogio = Relogio()
    return Ambiente(
        relogio,
        Servidor(relogio, dict(rotas if rotas is not None else site_completo())),
    )


__all__ = ["HTML", "Ambiente", "ambiente", "formatado", "html", "site_completo"]
