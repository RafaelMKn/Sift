"""Checagem: `tests/` só usa domínios reservados ou listados como exceção.

Em repositório público, exemplos precisam ser claramente fictícios. Este teste varre os
arquivos de texto de `tests/` e falha, citando arquivo e linha, quando acha um domínio
que não seja reservado (RFC 2606 e RFC 6761) nem esteja em `dominios_excecoes.txt`.

Regra de extração (por linha, sem diferenciar maiúsculas):

1. URL com esquema (`esquema://[usuario[:senha]@]host[:porta]/...`): o host é checado,
   com qualquer TLD. Host entre colchetes (IPv6) e IPv4 não são domínio.
2. E-mail (`local@host`): o host é checado, com qualquer TLD.
3. Nome solto (`rotulo.rotulo.tld`): vale quando o último rótulo é um TLD delegado, da lista
   `tlds_iana.txt` (raiz da DNS, inclusive IDN em punycode) ou da lista curta `TLDS`, para
   não confundir com nome de arquivo ou atributo. Ficam de fora, só neste formato, os TLDs
   de `TLDS_AMBIGUOS` (`.py`, `.md`, `.sh`, `.id`, `.name`, `.email`...), que também são
   extensão de arquivo, alias de SQL ou chave de configuração; com esquema ou e-mail eles
   são checados. Em arquivo Python (`.py`, `.py.txt`), o nome solto só vale dentro de
   string e de comentário: `obj.name` e `request.app` no código são atributos.
4. Placeholders de formatação (`{host}`, `%s`, `$HOST`, `*`) não são domínio; também não
   são: chamada de método (`log.info(`) e host cuja extensão é de arquivo (`logo@2x.png`).
5. Texto montado em arquivo Python: o arquivo é lido como árvore sintática e cada f-string,
   concatenação com `+`, `str.format` e `%` é remontado como texto, sem executar nada. Os
   nomes são trocados pelos valores literais de `@pytest.mark.parametrize` da função (caso
   a caso; vários decoradores formam o produto) e pelas constantes de texto do módulo. O
   texto remontado passa pelas regras 1 a 4 e a violação cita a linha onde a expressão
   começa. Nome sem valor conhecido (argumento de fixture, retorno de função) vira
   placeholder e não é domínio. Fora do alcance, de propósito: valores que só existem em
   tempo de execução (fixture, `os.environ`, chamada de função).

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
`EXCLUIDOS` (o próprio teste, as listas `dominios_excecoes.txt` e `tlds_iana.txt` e
`tests/test_experimento_coleta_*.py`).
`experiments/`, `docs/` e `src/` ficam fora de `tests/` e portanto não são varridos.
"""

from __future__ import annotations

import ast
import fnmatch
import io
import itertools
import re
import textwrap
import tokenize
from pathlib import Path

import pytest

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parents[1]
TESTES = RAIZ / "tests"
ARQUIVO_EXCECOES = AQUI / "dominios_excecoes.txt"
ARQUIVO_TLDS = AQUI / "tlds_iana.txt"

# Caminhos relativos à raiz do repositório, com curinga estilo shell.
EXCLUIDOS = (
    "tests/engenharia/test_dominios_reservados.py",
    "tests/engenharia/dominios_excecoes.txt",
    "tests/engenharia/tlds_iana.txt",
    # Frente separada (PR aberto): este PR não toca nesses arquivos.
    "tests/test_experimento_coleta_*.py",
)
PASTAS_IGNORADAS = {"__pycache__", ".pytest_cache", "node_modules", ".mypy_cache"}

# RFC 2606 e 6761, mais `local` (RFC 6762) e `internal` (ICANN, uso privado): nenhum é delegado.
TLDS_RESERVADOS = {"example", "test", "invalid", "localhost", "local", "internal"}
DOMINIOS_RESERVADOS = {"example.com", "example.net", "example.org"}

# Lista curta, anterior à `tlds_iana.txt`; entra junto, para não perder `med`, `ind` e afins.
_TLDS_CURTOS_TEXTO = (
    "com|net|org|edu|gov|mil|int|info|biz|io|app|dev|ai|co|tech|online|site|store|shop|"
    "xyz|cloud|tv|club|top|page|blog|link|work|live|art|eco|med|ind|ong|click|buzz|me|"
    "br|pt|ar|cl|mx|us|uk|de|fr|es|nl|ru|cn|jp|eu|ca|au|nz|za|ch|se|pe|uy|example|test|invalid"
)
TLDS_CURTOS = set(_TLDS_CURTOS_TEXTO.split("|"))
# TLDs delegados que, soltos, quase sempre são outra coisa: extensão de arquivo (`.py`,
# `.md`, `.zip`), alias ou coluna de SQL (`a.id`) e chave de configuração (`user.email`).
TLDS_AMBIGUOS = {
    "py", "md", "sh", "rs", "pl", "zip", "mov", "ps", "cs", "so",
    "id", "pid", "name", "email",
}  # fmt: skip


def carregar_tlds(texto: str) -> set[str]:
    """Lê um TLD por linha, em minúsculas; `#` abre comentário de linha inteira."""
    return {
        linha.strip().lower()
        for linha in texto.splitlines()
        if linha.strip() and not linha.lstrip().startswith("#")
    }


# Nome solto só é domínio com um destes TLDs (ver regra 3 no docstring do módulo).
TLDS_SOLTOS = (
    carregar_tlds(ARQUIVO_TLDS.read_text(encoding="utf-8")) | set(TLDS_CURTOS)
) - TLDS_AMBIGUOS
TLDS = "|".join(re.escape(t) for t in sorted(TLDS_SOLTOS, key=lambda t: (-len(t), t)))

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


# --- arquivo Python: texto de verdade e texto montado -------------------------------------

SUFIXOS_CODIGO = (".py", ".py.txt")
PLACEHOLDER = "{}"
LIMITE_CASOS = (
    256  # teto de combinações por expressão, contra explosão de `parametrize`
)
_TOKENS_DE_TEXTO = {tokenize.STRING, tokenize.COMMENT, tokenize.FSTRING_MIDDLE}


def mascarar_codigo(texto: str) -> str:
    """Troca por espaço tudo que não é string nem comentário, mantendo linhas e colunas.

    Sem como separar código de texto (erro de tokenização), devolve o texto inteiro: é
    melhor apontar nome a mais do que deixar passar.
    """
    linhas = texto.split("\n")
    mascara = [[" "] * len(linha) for linha in linhas]
    try:
        for tok in tokenize.generate_tokens(io.StringIO(texto).readline):
            if tok.type not in _TOKENS_DE_TEXTO:
                continue
            (l1, c1), (l2, c2) = tok.start, tok.end
            for numero in range(l1, l2 + 1):
                linha = linhas[numero - 1]
                inicio = c1 if numero == l1 else 0
                fim = c2 if numero == l2 else len(linha)
                mascara[numero - 1][inicio:fim] = linha[inicio:fim]
    except (tokenize.TokenError, SyntaxError, IndexError):
        return texto
    return "\n".join("".join(linha) for linha in mascara)


def _combinar(partes: list[list[str]]) -> list[str]:
    produto = itertools.islice(itertools.product(*partes), LIMITE_CASOS)
    return ["".join(combinacao) for combinacao in produto]


def _texto(no: ast.AST, caso: dict[str, list[str]]) -> list[str] | None:
    """Valores possíveis de uma expressão de texto, ou None se não for texto conhecido."""
    if isinstance(no, ast.Constant):
        return [no.value] if isinstance(no.value, str) else None
    if isinstance(no, ast.Name):
        return caso.get(no.id)
    if isinstance(no, ast.JoinedStr):
        partes = [
            [v.value]
            if isinstance(v, ast.Constant)
            else (_texto(v.value, caso) or [PLACEHOLDER])
            if isinstance(v, ast.FormattedValue)
            else [PLACEHOLDER]
            for v in no.values
        ]
        return _combinar(partes)
    if isinstance(no, ast.BinOp) and isinstance(no.op, ast.Add):
        esquerda, direita = _texto(no.left, caso), _texto(no.right, caso)
        if esquerda is None and direita is None:
            return None
        return _combinar([esquerda or [PLACEHOLDER], direita or [PLACEHOLDER]])
    if isinstance(no, ast.BinOp) and isinstance(no.op, ast.Mod):
        molde = _texto(no.left, caso)
        if molde is None:
            return None
        itens = no.right.elts if isinstance(no.right, ast.Tuple) else [no.right]
        argumentos = [_texto(item, caso) or [PLACEHOLDER] for item in itens]
        return _aplicar(molde, argumentos, {}, lambda m, a, _k: m % tuple(a))
    if (
        isinstance(no, ast.Call)
        and isinstance(no.func, ast.Attribute)
        and no.func.attr == "format"
    ):
        molde = _texto(no.func.value, caso)
        if molde is None:
            return None
        argumentos = [_texto(a, caso) or [PLACEHOLDER] for a in no.args]
        nomeados = {
            k.arg: _texto(k.value, caso) or [PLACEHOLDER] for k in no.keywords if k.arg
        }
        return _aplicar(molde, argumentos, nomeados, lambda m, a, k: m.format(*a, **k))
    return None


def _aplicar(molde, argumentos, nomeados, formatar) -> list[str]:
    resultado: list[str] = []
    chaves = list(nomeados)
    listas = [*argumentos, *(nomeados[c] for c in chaves)]
    for combinacao in itertools.islice(itertools.product(*listas), LIMITE_CASOS):
        posicionais = list(combinacao[: len(argumentos)])
        por_nome = dict(zip(chaves, combinacao[len(argumentos) :], strict=True))
        for texto in molde:
            try:
                resultado.append(formatar(texto, posicionais, por_nome))
            except (IndexError, KeyError, ValueError, TypeError):
                resultado.append(PLACEHOLDER)
    return resultado


_NAO_LITERAL = object()


def _literal(no: ast.AST, constantes: dict):
    """Valor literal de uma lista de `parametrize`: tuplas, listas, `pytest.param(...)`."""
    if isinstance(no, ast.Constant):
        return no.value
    if isinstance(no, ast.Name):
        return constantes.get(no.id, _NAO_LITERAL)
    if isinstance(no, ast.Tuple | ast.List):
        return [_literal(item, constantes) for item in no.elts]
    if isinstance(no, ast.Call) and (
        getattr(no.func, "attr", getattr(no.func, "id", "")) == "param"
    ):
        return [_literal(arg, constantes) for arg in no.args]
    return _NAO_LITERAL


def _como_texto(valor) -> list[str] | None:
    if isinstance(valor, str | int | float) and not isinstance(valor, bool):
        return [str(valor)]
    return None


def _casos_do_parametrize(decorador: ast.expr, constantes: dict) -> list[dict]:
    if not (
        isinstance(decorador, ast.Call)
        and getattr(decorador.func, "attr", "") == "parametrize"
        and len(decorador.args) >= 2
    ):
        return []
    nomes = _literal(decorador.args[0], constantes)
    if isinstance(nomes, str):
        nomes = [n.strip() for n in nomes.split(",")]
    valores = _literal(decorador.args[1], constantes)
    if not isinstance(nomes, list) or not isinstance(valores, list):
        return []
    casos = []
    for item in valores:
        if len(nomes) == 1:
            item = [item[0] if isinstance(item, list) and len(item) == 1 else item]
        if not isinstance(item, list) or len(item) != len(nomes):
            continue
        caso = {}
        for nome, valor in zip(nomes, item, strict=True):
            texto = _como_texto(valor) if isinstance(nome, str) else None
            if texto is not None:
                caso[nome] = texto
        casos.append(caso)
    return casos


def _casos_da_funcao(funcao, casos: list[dict], constantes: dict) -> list[dict]:
    argumentos = funcao.args
    nomes = {
        a.arg
        for a in (
            *argumentos.posonlyargs,
            *argumentos.args,
            *argumentos.kwonlyargs,
            *filter(None, (argumentos.vararg, argumentos.kwarg)),
        )
    }
    # argumento da função esconde a constante de módulo de mesmo nome
    casos = [{k: v for k, v in caso.items() if k not in nomes} for caso in casos]
    for decorador in funcao.decorator_list:
        parametrizados = _casos_do_parametrize(decorador, constantes)
        if parametrizados:
            produto = itertools.product(casos, parametrizados)
            casos = [
                {**base, **novo}
                for base, novo in itertools.islice(produto, LIMITE_CASOS)
            ]
    return casos


def _constantes_do_modulo(arvore: ast.Module) -> tuple[dict, dict[str, list[str]]]:
    """Constantes literais do módulo e, entre elas, as de texto (também f-string e `+`)."""
    constantes: dict = {}
    textos: dict[str, list[str]] = {}
    for no in arvore.body:
        if not (isinstance(no, ast.Assign) and len(no.targets) == 1):
            continue
        alvo = no.targets[0]
        if not isinstance(alvo, ast.Name):
            continue
        valor = _literal(no.value, constantes)
        if valor is not _NAO_LITERAL:
            constantes[alvo.id] = valor
        texto = _texto(no.value, textos)
        if texto is not None:
            textos[alvo.id] = texto
    return constantes, textos


def textos_montados(fonte: str) -> list[tuple[int, str]]:
    """`(linha, texto)` de cada expressão de texto montada em tempo de execução (regra 5)."""
    try:
        arvore = ast.parse(fonte)
    except (SyntaxError, ValueError, RecursionError):
        return []
    constantes, base = _constantes_do_modulo(arvore)
    achados: list[tuple[int, str]] = []

    def visitar(no: ast.AST, casos: list[dict]) -> None:
        if isinstance(no, ast.FunctionDef | ast.AsyncFunctionDef):
            casos = _casos_da_funcao(no, casos, constantes)
        if isinstance(no, ast.JoinedStr | ast.BinOp | ast.Call):
            textos = [t for caso in casos for t in (_texto(no, caso) or [])]
            if textos:
                achados.extend((no.lineno, t) for t in textos)
                return
        for filho in ast.iter_child_nodes(no):
            visitar(filho, casos)

    visitar(arvore, [base])
    return achados


def hosts_do_texto(texto: str, caminho: str) -> list[tuple[int, str]]:
    """`(linha, host)` de cada candidato do arquivo, na ordem das linhas, sem repetição."""
    codigo = caminho.endswith(SUFIXOS_CODIGO)
    varrido = mascarar_codigo(texto) if codigo else texto
    achados = [
        (numero, host)
        for numero, linha in enumerate(varrido.split("\n"), start=1)
        for host in extrair_dominios(linha)
    ]
    if codigo:
        achados.extend(
            (numero, host)
            for numero, montado in textos_montados(texto)
            for host in extrair_dominios(montado)
        )
    return sorted(dict.fromkeys(achados), key=lambda item: item[0])


def violacoes_do_texto(texto: str, caminho: str, excecoes: set[str]) -> list[str]:
    return [
        f"{caminho}:{numero}: {host}"
        for numero, host in hosts_do_texto(texto, caminho)
        if not dominio_permitido(host, excecoes)
    ]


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
        for _, host in hosts_do_texto(texto, rel):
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
    # nome solto com sufixo público fora da lista curta: o rótulo `example` continua valendo
    ("example.museum", "example.museum"),
    ("example-qa.travel", "ver example-qa.travel agora"),
    ("xn--example-9qa.xn--p1ai", "xn--example-9qa.xn--p1ai"),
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
    # TLDs que também são identificador ou extensão (`.id`, `.name`, `.email`, `.pid`)
    "SELECT a.id FROM achado a JOIN evidencia ev ON ev.id = a.id",
    "git config user.email e user.name; staging.pid",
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
    # achado 2 (L-005): nome solto, sem esquema, sob sufixo público fora da lista curta
    ("fixture-qa.museum", "fixture-qa.museum"),
    ("loja-teste.travel", "ver loja-teste.travel agora"),
    ("meu-site.aero", "meu-site.aero."),
    ("fornecedor.coop", "fornecedor.coop"),
    ("empresa-fake.quest", "empresa-fake.quest"),
    ("empresa.xn--p1ai", "empresa.xn--p1ai"),
    ("sub.fixture-qa.swiss", "sub.fixture-qa.swiss"),
    (
        "xn--fixture-9qa.med.br",
        "https://xn--fixture-9qa.med.br/",
    ),  # punycode sem `example`
    ("example.com.evil.travel", "example.com.evil.travel"),
]


@pytest.mark.parametrize(("esperado", "linha"), PASSAM)
def test_dominios_reservados_ou_excecao_passam(esperado, linha):
    hosts = extrair_dominios(linha)
    assert any(h == esperado or h.endswith("." + esperado) for h in hosts), hosts
    assert violacoes_do_texto(linha, "t.md", {"gov.br"}) == []


@pytest.mark.parametrize("linha", SEM_DOMINIO)
def test_texto_sem_dominio_nao_gera_candidato(linha):
    assert extrair_dominios(linha) == []


@pytest.mark.parametrize(("esperado", "linha"), FALHAM)
def test_dominio_registrado_falha_citando_arquivo_e_linha(esperado, linha):
    texto = f"ok\n# nada\n{linha}\n"
    achados = violacoes_do_texto(texto, "tests/exemplo.md", {"gov.br"})
    assert achados, f"{linha!r} devia falhar"
    assert all(a.startswith("tests/exemplo.md:3: ") for a in achados), achados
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
    (testes / "a.md").write_text("https://www.gov.br/x\n")
    _, usados = varrer(testes, tmp_path, {"gov.br", "dados.gov.br", "osm.org"})
    assert usados == {"gov.br"}  # as outras duas não aparecem: seriam sobra


# --- nome solto em arquivo Python: só em string e comentário (L-005) ---------------------
# `obj.name` e `request.app` são atributos, não domínios; o mesmo nome dentro de uma string
# ou de um comentário é domínio.

CODIGO_SEM_DOMINIO = [
    "servidor = request.app\n",
    "x = obj.museum\nalvo.name = 1\nuser.email\n",
    "self.travel.run(a)\n",
]
CODIGO_FALHAM = [
    pytest.param(
        'URL = "fixture-qa.museum"\n', [(1, "fixture-qa.museum")], id="string"
    ),
    pytest.param(
        "x = 1\n# fixture-qa.museum\n", [(2, "fixture-qa.museum")], id="comentario"
    ),
    pytest.param(
        'def f(x):\n    return f"fixture-qa.museum/{x}"\n',
        [(2, "fixture-qa.museum")],
        id="f-string",
    ),
    pytest.param(
        'DOC = """\nlinha\nver loja-teste.travel\n"""\n',
        [(3, "loja-teste.travel")],
        id="string-de-varias-linhas",
    ),
]


@pytest.mark.parametrize("fonte", CODIGO_SEM_DOMINIO)
def test_atributo_em_codigo_python_nao_e_dominio(fonte):
    assert violacoes_do_texto(fonte, "tests/exemplo.py", set()) == []


@pytest.mark.parametrize(("fonte", "esperado"), CODIGO_FALHAM)
def test_nome_solto_em_string_ou_comentario_python_falha_citando_arquivo_e_linha(
    fonte, esperado
):
    achados = violacoes_do_texto(fonte, "tests/exemplo.py", set())
    assert sorted(achados) == sorted(f"tests/exemplo.py:{n}: {h}" for n, h in esperado)


# --- URL montada em tempo de execução (f-string, concatenação, format) -------------------
# Achado 1 (L-001): o teste monta `https://{rotulo}.{sufixo}/` a partir de `parametrize`; a
# varredura por linha só via `{rotulo}`. A regra 5 do docstring remonta o texto.

MONTADAS_FALHAM = [
    pytest.param(
        """
        import pytest

        @pytest.mark.parametrize(("rotulo", "sufixo"), [("fveap", "org"), ("qvxzk", "org.br")])
        def test_a(rotulo, sufixo):
            r = etapa1_offline(f"https://{rotulo}.{sufixo}/")
        """,
        [(5, "fveap.org"), (5, "qvxzk.org.br")],
        id="fstring-com-parametrize-em-tupla",
    ),
    pytest.param(
        """
        import pytest

        @pytest.mark.parametrize("rotulo", ["example", "fveap"])
        def test_b(rotulo):
            r = etapa1_offline(f"https://{rotulo}.xyz/")
        """,
        [(5, "fveap.xyz")],
        id="fstring-com-parametrize-de-um-nome",
    ),
    pytest.param(
        """
        import pytest

        @pytest.mark.parametrize("rotulo", ["fveap", "qzx"])
        def test_c(rotulo):
            url = "https://{}.xyz/".format(rotulo)
        """,
        [(5, "fveap.xyz"), (5, "qzx.xyz")],
        id="format",
    ),
    pytest.param(
        """
        import pytest

        @pytest.mark.parametrize("rotulo", ["fveap"])
        def test_d(rotulo):
            url = "https://" + rotulo + ".tk/"
        """,
        [(5, "fveap.tk")],
        id="concatenacao",
    ),
    pytest.param(
        """
        NOME = "fveap"

        def test_e():
            url = f"https://{NOME}.org/"
        """,
        [(4, "fveap.org")],
        id="constante-do-modulo",
    ),
    pytest.param(
        """
        import pytest

        @pytest.mark.parametrize("sufixo", ["org", "store"])
        @pytest.mark.parametrize("rotulo", ["fveap"])
        def test_f(rotulo, sufixo):
            url = f"https://{rotulo}.{sufixo}/"
        """,
        [(6, "fveap.org"), (6, "fveap.store")],
        id="dois-parametrize",
    ),
    pytest.param(
        """
        import pytest

        @pytest.mark.parametrize(
            ("rotulo", "sufixo"),
            [pytest.param("fveap", "icu", id="a"), pytest.param("example", "icu", id="b")],
        )
        def test_g(rotulo, sufixo):
            url = f"https://{rotulo}.{sufixo}/"
        """,
        [(8, "fveap.icu")],
        id="pytest-param",
    ),
]
MONTADAS_PASSAM = [
    pytest.param(
        """
        import pytest

        @pytest.mark.parametrize(
            ("rotulo", "sufixo"),
            [("example", "org"), ("example", "com.br"), ("x", "test"), ("example", "xyz")],
        )
        def test_a(rotulo, sufixo):
            url = f"https://{rotulo}.{sufixo}/"
        """,
        id="reservado-ou-rotulo-example",
    ),
    pytest.param(
        """
        def test_b(host, rotulo):
            url = f"https://{host}/p"
            outra = f"https://{rotulo}.org/"
        """,
        id="valor-que-o-teste-nao-conhece-e-placeholder",
    ),
    pytest.param(
        """
        import pytest

        @pytest.mark.parametrize(("objeto", "campo"), [("self", "name"), ("arquivo", "json")])
        def test_c(objeto, campo):
            chave = f"{objeto}.{campo}"
        """,
        id="texto-montado-que-nao-e-dominio",
    ),
]


@pytest.mark.parametrize(("fonte", "esperado"), MONTADAS_FALHAM)
def test_url_montada_falha_citando_arquivo_e_linha(fonte, esperado):
    fonte = textwrap.dedent(fonte).lstrip("\n")
    achados = violacoes_do_texto(fonte, "tests/exemplo.py", set())
    assert sorted(achados) == sorted(f"tests/exemplo.py:{n}: {h}" for n, h in esperado)


@pytest.mark.parametrize("fonte", MONTADAS_PASSAM)
def test_url_montada_com_dominio_permitido_passa(fonte):
    fonte = textwrap.dedent(fonte).lstrip("\n")
    assert violacoes_do_texto(fonte, "tests/exemplo.py", set()) == []


def test_url_montada_com_excecao_listada_conta_como_uso(tmp_path):
    testes = tmp_path / "tests"
    testes.mkdir()
    (testes / "t.py").write_text(
        textwrap.dedent(
            """
            import pytest

            @pytest.mark.parametrize("rotulo", ["www", "api"])
            def test_x(rotulo):
                url = f"https://{rotulo}.instagram.com/"
            """
        )
    )
    achados, usados = varrer(testes, tmp_path, {"instagram.com"})
    assert achados == []
    assert usados == {"instagram.com"}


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
