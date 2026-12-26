"""Manifesto do conector de site (#171, parte 3 da #38), conforme `docs/engenharia/pistas.md`.

O conector aceita um `dominio`, lê as páginas prioritárias do site (HTTP, sem navegador) e
devolve o `cnpj` que o próprio site declara. A fonte é a das regras de coleta de sites
(`docs/coleta/politicas-fontes.md`): o Policy Gate confere os direitos dela, o robots.txt e o ritmo
ficam com o transporte (`raio_x.site.transporte`).
"""

from typing import Final

from raio_x.pistas import Manifesto

FONTE_SITES: Final = "Sites das empresas (HTTPX + lxml, Extruct)"
ADAPTADOR: Final = "leitor_site"
ACAO_LER: Final = "ler_site"

# Inicial, sobre, serviços, contato e agendamento: uma busca por página, no máximo.
PAGINAS_PRIORITARIAS: Final = ("sobre", "servicos", "contato", "agendamento")
LIMITE_DE_PAGINAS: Final = 1 + len(PAGINAS_PRIORITARIAS)

MANIFESTO: Final = Manifesto(
    nome=ADAPTADOR,
    accepts=("dominio",),
    emits=("cnpj",),
    capabilities=(ACAO_LER,),
    custo=2,
    limite=10,
    politica=FONTE_SITES,
    servidor_por_recurso=True,  # um site fora do ar não fecha os outros (#275).
)
