"""Checagem: `tests/` só usa domínios reservados ou listados como exceção.

Em repositório público, exemplos precisam ser claramente fictícios. Este teste varre os
arquivos de texto de `tests/` e falha, citando arquivo e linha, quando acha um domínio
que não seja reservado (RFC 2606 e RFC 6761) nem esteja em `dominios_excecoes.txt`.

Regra de extração (por linha, sem diferenciar maiúsculas):

1. URL com esquema (`esquema://[usuario[:senha]@]host[:porta]/...`): o host é checado,
   com qualquer TLD. Host entre colchetes (IPv6) e IPv4 não são domínio.
2. E-mail (`local@host`): o host é checado, com qualquer TLD.
3. Nome solto (`rotulo.rotulo.tld`): só vale quando o último rótulo está em `TLDS`,
   para não confundir com nome de arquivo (`.py`, `.md`) ou atributo (`obj.campo`).
   Um nome solto com TLD fora de `TLDS` não é detectado: ponha esquema ou use e-mail.
4. Placeholders de formatação (`{host}`, `%s`, `$HOST`, `*`) não são domínio; também não
   são: chamada de método (`log.info(`) e host cuja extensão é de arquivo (`logo@2x.png`).

Permitido:

- reservado: último rótulo `example`, `test`, `invalid`, `localhost`, `local` ou
  `internal` (os dois últimos são de uso especial/privado e não são delegados); ou o próprio
  `example.com`, `example.net`, `example.org` e seus subdomínios;
- rótulo fictício sob sufixo real: o rótulo registrável (o que vem antes do sufixo
  público) é `example`, `example-TEXTO` ou `exampleNUMEROS`, com `xn--` ou números na
  frente quando o teste precisa disso (`123example.med.br`), como `example.com.br`,
  `loja.example.com.br`, `example-a.med.br`, `example.io`. A RFC 2606 não reserva esses
  nomes, mas eles são fictícios à vista. Existem só para os testes que provam o formato do
  sufixo (`.com.br`, `.med.br`, TLD informativo ou de risco) e a distinção entre domínios
  registráveis, que `example.com/.org/.net` não cobrem. Nenhum teste acessa a rede;
- exceção listada em `dominios_excecoes.txt` (cobre o domínio e os subdomínios).

Fora do escopo desta varredura, para não colidir com PRs abertos: os arquivos de
`EXCLUIDOS` (o próprio teste, a lista de exceções e `tests/test_experimento_coleta_*.py`).
`experiments/`, `docs/` e `src/` ficam fora de `tests/` e portanto não são varridos.
"""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path

import pytest

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parents[1]
TESTES = RAIZ / "tests"
ARQUIVO_EXCECOES = AQUI / "dominios_excecoes.txt"

# Caminhos relativos à raiz do repositório, com curinga estilo shell.
EXCLUIDOS = (
    "tests/engenharia/test_dominios_reservados.py",
    "tests/engenharia/dominios_excecoes.txt",
    # Frente separada (PR aberto): este PR não toca nesses arquivos.
    "tests/test_experimento_coleta_*.py",
)
PASTAS_IGNORADAS = {"__pycache__", ".pytest_cache", "node_modules", ".mypy_cache"}

# RFC 2606 e 6761, mais `local` (RFC 6762) e `internal` (ICANN, uso privado): nenhum é delegado.
TLDS_RESERVADOS = {"example", "test", "invalid", "localhost", "local", "internal"}
DOMINIOS_RESERVADOS = {"example.com", "example.net", "example.org"}

# Nome solto só é domínio com um destes TLDs (ver regra 3 no docstring do módulo).
TLDS = (
    "com|net|org|edu|gov|mil|int|info|biz|io|app|dev|ai|co|tech|online|site|store|shop|"
    "xyz|cloud|tv|club|top|page|blog|link|work|live|art|eco|med|ind|ong|click|buzz|me|"
    "br|pt|ar|cl|mx|us|uk|de|fr|es|nl|ru|cn|jp|eu|ca|au|nz|za|ch|se|pe|uy|example|test|invalid"
)

_ROTULO = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
RE_URL = re.compile(
    r"[a-z][a-z0-9+.-]*://(?:[^\s/@?#\"'<>]*@)?(?P<host>\[[0-9a-f:.]+\]|[^\s/:?#\"'<>\\)\]},;]+)",
    re.IGNORECASE,
)
RE_EMAIL = re.compile(
    rf"[a-z0-9._%+-]+@(?P<host>(?:{_ROTULO}\.)+[a-z]{{2,}})(?![\w-])", re.IGNORECASE
)
RE_SOLTO = re.compile(
    rf"(?<![\w.@/%$}}-])(?P<host>(?:{_ROTULO}\.)+(?:{TLDS}))(?![\w-]|\.[a-z0-9]|\()",
    re.IGNORECASE,
)
RE_IPV4 = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}")
# E-mail de aparência com extensão de arquivo (`logo@2x.png`) não é endereço.
EXTENSOES_DE_ARQUIVO = {"png", "jpg", "jpeg", "gif", "webp", "svg", "ico", "css", "js"}
RE_PLACEHOLDER = re.compile(r"[{}$%*<>]")
RE_ENTRADA = re.compile(rf"(?:{_ROTULO}\.)+[a-z]{{2,}}")


def extrair_dominios(linha: str) -> list[str]:
    """Hosts candidatos da linha, em minúsculas, sem repetição e na ordem de aparição."""
    achados: list[tuple[int, str]] = []
    for padrao in (RE_URL, RE_EMAIL, RE_SOLTO):
        achados.extend(
            (m.start("host"), m.group("host")) for m in padrao.finditer(linha)
        )
    vistos: list[str] = []
    for _, host in sorted(achados):
        host = host.lower().rstrip(".")
        if host.startswith("["):  # IPv6 literal
            continue
        if RE_IPV4.fullmatch(host) or RE_PLACEHOLDER.search(host):
            continue
        if host.rsplit(".", 1)[-1] in EXTENSOES_DE_ARQUIVO:
            continue
        if "." not in host and host not in TLDS_RESERVADOS:
            continue  # nome sem ponto, como `localhost` ou `db`, não é domínio registrável
        if "." in host and rotulo_registravel(host) is None:
            continue  # só o sufixo público (`com.br`, `med.br`), sem nome registrável
        if host not in vistos:
            vistos.append(host)
    return vistos


def _sob(host: str, base: str) -> bool:
    return host == base or host.endswith("." + base)


# Mesma aproximação do código de produção para o sufixo composto (`com.br`, `med.br`).
SLDS_COMPOSTOS = {"com", "net", "org", "ind", "art", "eco", "med", "gov", "edu"}
# Aceita prefixo numérico e `xn--` para os testes de "começa com número" e de punycode.
RE_ROTULO_FICTICIO = re.compile(r"(?:xn--)?\d*example(?:-[a-z0-9]+)*\d*")


def rotulo_registravel(host: str) -> str | None:
    """Rótulo logo antes do sufixo público (`example` em `a.example.com.br`)."""
    partes = host.split(".")
    if len(partes) >= 2 and partes[-2] in SLDS_COMPOSTOS and len(partes[-1]) == 2:
        partes = partes[:-2]
    else:
        partes = partes[:-1]
    return partes[-1] if partes else None


def dominio_permitido(host: str, excecoes: set[str]) -> bool:
    rotulos = host.split(".")
    if rotulos[-1] in TLDS_RESERVADOS:
        return True
    if any(_sob(host, base) for base in DOMINIOS_RESERVADOS):
        return True
    rotulo = rotulo_registravel(host)
    if rotulo is not None and RE_ROTULO_FICTICIO.fullmatch(rotulo):
        return True
    return any(_sob(host, base) for base in excecoes)


def carregar_excecoes(texto: str) -> dict[str, str]:
    """Lê `dominio: motivo` por linha; `#` abre comentário de linha inteira."""
    entradas: dict[str, str] = {}
    for numero, bruta in enumerate(texto.splitlines(), start=1):
        linha = bruta.strip()
        if not linha or linha.startswith("#"):
            continue
        dominio, separador, motivo = (parte.strip() for parte in linha.partition(":"))
        if not separador or not motivo:
            raise ValueError(
                f"linha {numero}: use `dominio: motivo` com motivo preenchido"
            )
        if dominio != dominio.lower() or not RE_ENTRADA.fullmatch(dominio):
            raise ValueError(
                f"linha {numero}: domínio inválido ou com maiúsculas: {dominio!r}"
            )
        if dominio in entradas:
            raise ValueError(f"linha {numero}: domínio repetido: {dominio}")
        entradas[dominio] = motivo
    return entradas


def violacoes_do_texto(texto: str, caminho: str, excecoes: set[str]) -> list[str]:
    achados = []
    for numero, linha in enumerate(texto.splitlines(), start=1):
        for host in extrair_dominios(linha):
            if not dominio_permitido(host, excecoes):
                achados.append(f"{caminho}:{numero}: {host}")
    return achados


def arquivos_varridos(testes: Path = TESTES, raiz: Path = RAIZ) -> list[Path]:
    arquivos = []
    for arquivo in sorted(testes.rglob("*")):
        rel = arquivo.relative_to(raiz).as_posix()
        if not arquivo.is_file() or PASTAS_IGNORADAS & set(arquivo.parts):
            continue
        if any(fnmatch.fnmatch(rel, padrao) for padrao in EXCLUIDOS):
            continue
        arquivos.append(arquivo)
    return arquivos


def ler_texto(arquivo: Path) -> str | None:
    try:
        return arquivo.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return None  # binário: nada a varrer


def varrer(testes: Path = TESTES, raiz: Path = RAIZ, excecoes: set[str] | None = None):
    excecoes = set(excecoes or ())
    achados: list[str] = []
    usados: set[str] = set()
    for arquivo in arquivos_varridos(testes, raiz):
        texto = ler_texto(arquivo)
        if texto is None:
            continue
        rel = arquivo.relative_to(raiz).as_posix()
        achados.extend(violacoes_do_texto(texto, rel, excecoes))
        for linha in texto.splitlines():
            for host in extrair_dominios(linha):
                usados.update(base for base in excecoes if _sob(host, base))
    return achados, usados


# --- matriz da regra de extração e de permissão ---------------------------------------

PASSAM = [
    ("a.example", "a.example"),
    ("x.test", "x.test"),
    ("example.com", "example.com"),
    ("www.example.org", "www.example.org"),
    ("loja.example.com", "https://loja.example.com/p"),
    ("x.example.net", "ver x.example.net agora"),
    ("localhost", "http://localhost:8000/x"),
    ("p.example.invalid", "proxy p.example.invalid"),
    ("x.test", "http://user:senha@x.test:8080/a?b=c#d"),
    ("loja.example", "contato@loja.example"),
    ("example.net", "mailto:fulano@example.net"),
    ("a.test", "HTTPS://A.TEST/Caminho"),
    ("example.com.br", "https://example.com.br/"),
    ("loja.example.com.br", "https://www.loja.example.com.br/p"),
    ("example-a.med.br", "https://example-a.med.br:443/"),
    ("example1.org.br", "contato@example1.org.br"),
    ("example.io", "example.io"),
    ("example.xyz", "https://example.xyz/"),
    ("123example.med.br", "https://123example.med.br/"),
    ("xn--example-9qa.med.br", "https://xn--example-9qa.med.br/"),
    ("loja.local", "https://loja.local/"),
    ("x.internal", "https://x.internal/"),
    ("www.gov.br", "https://www.gov.br/pagina"),  # só com a exceção `gov.br`
]
SEM_DOMINIO = [
    "nenhum domínio aqui",
    "http://127.0.0.1:8000/x",
    "http://[::1]:8080/x",
    "10.0.0.1",
    "arquivo.py e README.md e dados.json",
    "self.assertEqual(resp.status_code, 200)",
    "http://{host}/caminho e %s.com e $HOST.com",
    "versao 1.2.3",
    "loja.com.py",
    "logo@2x.png banner@3x.webp",
    'sufixos {"com.br", "org.br", "med.br"} e .org.br',
    'log.info("mensagem") e logger.info(x)',
]
FALHAM = [
    ("loja.com.br", "loja.com.br"),
    ("empresa.com", "empresa.com"),
    ("empresa.com.br", "x@empresa.com.br"),
    ("www.loja.com.br", "https://www.loja.com.br/p?x=1"),
    ("loja.com.br", "http://loja.com.br:8080/"),
    ("loja.com.br", "HTTPS://LOJA.COM.BR"),
    ("dominio-novo.io", "https://sub.dominio-novo.io"),
    ("sub.dominio-novo.io", "https://sub.dominio-novo.io"),
    ("loja.xyz", "loja.xyz"),
    ("instagram.com", "https://www.instagram.com/perfil"),
    ("exemplo.com.br", "https://exemplo.com.br/"),  # `exemplo` não é o rótulo `example`
    ("exampleloja.com.br", "exampleloja.com.br"),
    ("loja-example.com.br", "loja-example.com.br"),
    ("example.com.evil.net", "https://example.com.evil.net/"),
    ("example.com.xyz", "example.com.xyz"),  # o rótulo registrável é `com`
    ("meuexample.com", "meuexample.com"),
    ("sapatos-exemplo.com", "email: contato@sapatos-exemplo.com."),
    ("exemplo.test.com", "exemplo.test.com"),
    ("x.web.app", "https://x.web.app"),
]


@pytest.mark.parametrize(("esperado", "linha"), PASSAM)
def test_dominios_reservados_ou_excecao_passam(esperado, linha):
    hosts = extrair_dominios(linha)
    assert any(h == esperado or h.endswith("." + esperado) for h in hosts), hosts
    assert violacoes_do_texto(linha, "t.py", {"gov.br"}) == []


@pytest.mark.parametrize("linha", SEM_DOMINIO)
def test_texto_sem_dominio_nao_gera_candidato(linha):
    assert extrair_dominios(linha) == []


@pytest.mark.parametrize(("esperado", "linha"), FALHAM)
def test_dominio_registrado_falha_citando_arquivo_e_linha(esperado, linha):
    texto = f"ok\n# nada\n{linha}\n"
    achados = violacoes_do_texto(texto, "tests/exemplo.py", {"gov.br"})
    assert achados, f"{linha!r} devia falhar"
    assert all(a.startswith("tests/exemplo.py:3: ") for a in achados), achados
    assert any(a.endswith(esperado) for a in achados), achados


def test_excecao_cobre_o_dominio_e_os_subdominios_mas_nao_o_sufixo_parecido():
    excecoes = {"gov.br"}
    assert dominio_permitido("gov.br", excecoes)
    assert dominio_permitido("www.receita.gov.br", excecoes)
    assert not dominio_permitido("antigov.br", excecoes)
    assert not dominio_permitido("gov.br.evil.net", excecoes)


@pytest.mark.parametrize(
    ("host", "rotulo"),
    [
        ("loja.example.com.br", "example"),
        ("a.b.example.med.br", "example"),
        ("example.io", "example"),
        ("www.loja.com", "loja"),
        ("x.org.br", "x"),
        ("com.br", None),
    ],
)
def test_rotulo_registravel_respeita_o_sufixo_composto(host, rotulo):
    assert rotulo_registravel(host) == rotulo


def test_varredura_aponta_arquivo_e_linha_numa_arvore_sintetica(tmp_path):
    testes = tmp_path / "tests"
    (testes / "sub").mkdir(parents=True)
    (testes / "sub" / "a.py").write_text('X = "https://a.example"\nY = "loja.com.br"\n')
    (testes / "b.md").write_text("contato@empresa.com.br\n")
    (testes / "bin.dat").write_bytes(b"\xff\xfe loja.com.br")
    (testes / "__pycache__").mkdir()
    (testes / "__pycache__" / "c.py").write_text("loja.com.br\n")
    (testes / "test_experimento_coleta_x.py").write_text("loja.com.br\n")
    achados, _ = varrer(testes, tmp_path)
    assert achados == [
        "tests/b.md:1: empresa.com.br",
        "tests/sub/a.py:2: loja.com.br",
    ]


def test_excecao_nao_usada_e_detectada(tmp_path):
    testes = tmp_path / "tests"
    testes.mkdir()
    (testes / "a.py").write_text("https://www.gov.br/x\n")
    _, usados = varrer(testes, tmp_path, {"gov.br", "dados.gov.br", "osm.org"})
    assert usados == {"gov.br"}  # as outras duas não aparecem: seriam sobra


# --- lista de exceções -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "mensagem"),
    [
        ("gov.br\n", "motivo"),
        ("gov.br:\n", "motivo"),
        ("gov.br:   \n", "motivo"),
        ("GOV.BR: maiúsculas\n", "inválido"),
        ("sem-ponto: x\n", "inválido"),
        ("gov.br: um\ngov.br: dois\n", "repetido"),
    ],
)
def test_lista_de_excecoes_invalida_e_recusada(texto, mensagem):
    with pytest.raises(ValueError, match=mensagem):
        carregar_excecoes(texto)


def test_lista_de_excecoes_aceita_comentario_e_linha_em_branco():
    assert carregar_excecoes("# c\n\ngov.br: fonte pública documentada\n") == {
        "gov.br": "fonte pública documentada"
    }


# --- a árvore real ---------------------------------------------------------------------


def test_lista_de_excecoes_do_repositorio_e_valida_e_sem_sobra():
    excecoes = carregar_excecoes(ARQUIVO_EXCECOES.read_text(encoding="utf-8"))
    _, usados = varrer(excecoes=set(excecoes))
    sobra = sorted(set(excecoes) - usados)
    assert not sobra, (
        f"exceção sem uso em tests/ (remova de dominios_excecoes.txt): {sobra}"
    )
    registrados = [d for d in excecoes if dominio_permitido(d, set())]
    assert not registrados, f"já é reservado, não precisa de exceção: {registrados}"


def test_tests_so_usa_dominios_reservados_ou_excecoes():
    excecoes = carregar_excecoes(ARQUIVO_EXCECOES.read_text(encoding="utf-8"))
    achados, _ = varrer(excecoes=set(excecoes))
    limite = 200
    resumo = "\n".join(achados[:limite])
    if len(achados) > limite:
        resumo += f"\n... e mais {len(achados) - limite}"
    assert not achados, (
        f"{len(achados)} domínio(s) não reservado(s) em tests/ (arquivo:linha: domínio). "
        "Use example.com/.org/.net, *.example ou *.test, ou liste a exceção com motivo em "
        f"tests/engenharia/dominios_excecoes.txt:\n{resumo}"
    )
