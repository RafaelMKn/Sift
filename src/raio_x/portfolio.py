"""Portfólio de ofertas do workspace, persistido localmente em JSON."""

import csv
import json
import re
import unicodedata
from io import StringIO
from pathlib import Path
from threading import Lock

from raio_x.analise import ARQ_PRODUTOS, _norm_nome
from raio_x.erros import ErroSift
from raio_x.arquivos import (
    VersaoEsquemaInvalida,
    VersaoEsquemaNaoSuportada,
    conferir_versao_esquema,
    gravar_json_atomico,
)


_LOCK = Lock()  # Compartilhado por todas as instâncias no processo.
_CAMPOS_OBRIGATORIOS = ("nome", "descricao", "criterio_3", "criterio_7")
_CAMPOS_TEXTO = (*_CAMPOS_OBRIGATORIOS, "categoria")
_MAX_OFERTAS = 200
_MAX_BYTES_CSV = 1_000_000


class ErroImportacao(ErroSift, ValueError):
    """CSV rejeitado; `erros` descreve os problemas por linha."""

    def __init__(self, erros: list[dict]):
        self.erros = erros
        super().__init__("CSV inválido; nenhuma oferta foi importada.")


def _erro_csv(linha: int, erro: str) -> dict:
    return {"linha": linha, "erro": erro}


def _abrir_csv(texto: str):
    try:
        grande = (
            len(texto) > _MAX_BYTES_CSV or len(texto.encode("utf-8")) > _MAX_BYTES_CSV
        )
    except UnicodeEncodeError as exc:
        raise ErroImportacao(
            [_erro_csv(1, "O CSV deve ser texto UTF-8 válido.")]
        ) from exc
    if grande:
        raise ErroImportacao([_erro_csv(1, "O CSV deve ter no máximo 1 MB.")])

    entrada = StringIO(texto.removeprefix("\ufeff"), newline="")
    for delimitador in (",", ";"):
        entrada.seek(0)
        leitor = csv.reader(entrada, delimiter=delimitador, strict=True)
        try:
            colunas = [c.strip() for c in next(leitor, [])]
        except csv.Error:
            continue  # Um cabeçalho entre aspas pode depender do delimitador correto.
        if "nome" not in colunas and "produto" in colunas:
            colunas[colunas.index("produto")] = "nome"
        if set(_CAMPOS_OBRIGATORIOS).issubset(colunas):
            if len(set(colunas)) != len(colunas):
                raise ErroImportacao(
                    [_erro_csv(1, "Há colunas duplicadas no cabeçalho.")]
                )
            return leitor, colunas
    raise ErroImportacao(
        [
            _erro_csv(
                1,
                "Colunas obrigatórias: nome ou produto, descrição "
                "(descricao), criterio_3 e criterio_7.",
            )
        ]
    )


class PortfolioCorrompido(ErroSift, ValueError):
    """O JSON existente não corresponde ao esquema do portfólio."""


class PortfolioVersaoInvalida(PortfolioCorrompido):
    """`portfolio.json` declara uma versão de esquema que não é um inteiro."""


class PortfolioVersaoNaoSuportada(PortfolioCorrompido):
    """`portfolio.json` foi gravado numa versão de esquema que este Sift não lê."""


# Exceção do leitor de versão → recusa do portfólio (tipos exatos, sem subclasses).
_RECUSA_DE_VERSAO: dict[type[ValueError], type[PortfolioCorrompido]] = {
    VersaoEsquemaNaoSuportada: PortfolioVersaoNaoSuportada,
    VersaoEsquemaInvalida: PortfolioVersaoInvalida,
}


class OfertaInvalida(ErroSift, ValueError):
    """Campos da oferta não atendem ao contrato do portfólio."""


class OfertaNaoEncontrada(ErroSift, LookupError):
    """Não há oferta com o ID informado."""


class NomeDuplicado(OfertaInvalida):
    """Já existe uma oferta com o mesmo nome normalizado."""


def _normalizar_campos(oferta: dict) -> None:
    for campo in _CAMPOS_TEXTO:
        valor = oferta[campo]
        if not isinstance(valor, str):
            raise OfertaInvalida(f"{campo} deve ser texto.")
        valor = valor.strip()
        limite = 120 if campo == "nome" else 2000
        if not valor and campo in _CAMPOS_OBRIGATORIOS:
            raise OfertaInvalida(f"{campo} é obrigatório.")
        if len(valor) > limite:
            raise OfertaInvalida(f"{campo} deve ter no máximo {limite} caracteres.")
        try:
            valor.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise OfertaInvalida(f"{campo} deve ser texto UTF-8 válido.") from exc
        oferta[campo] = valor
    if type(oferta["ordem"]) is not int:
        raise OfertaInvalida("ordem deve ser um inteiro.")
    if type(oferta["ativo"]) is not bool:
        raise OfertaInvalida("ativo deve ser booleano.")


def _validar_oferta(oferta: dict, ofertas: list[dict]) -> dict:
    _normalizar_campos(oferta)
    nome = _norm_nome(oferta["nome"])
    if any(_norm_nome(o["nome"]) == nome and o["id"] != oferta["id"] for o in ofertas):
        raise NomeDuplicado(f"Já existe uma oferta com o nome {oferta['nome']!r}.")
    return oferta


def _slug(nome: str) -> str:
    ascii_nome = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_nome.lower()).strip("-") or "oferta"


# Grava `versao_esquema`; aceita na leitura o nome legado `versao_schema` (#5).
VERSAO_ESQUEMA_PORTFOLIO = 1


def _versao_portfolio(dados: dict) -> object:
    """`versao_esquema`; o nome legado `versao_schema` vale sozinho ou, junto, se for igual."""
    if "versao_esquema" not in dados:
        return dados.get("versao_schema")
    versao = dados["versao_esquema"]
    legado = dados.get("versao_schema", versao)
    if type(legado) is not type(versao) or legado != versao:
        raise ValueError("versao_esquema e versao_schema divergentes")
    return versao


class Portfolio:
    """Lê e mantém as ofertas da saída raiz do workspace."""

    def __init__(self, saida: Path):
        self._arquivo = Path(saida) / "workspace" / "portfolio.json"
        with _LOCK:
            try:
                self._ler()
            except FileNotFoundError:
                self._gravar(self._carregar_seed())

    @staticmethod
    def _carregar_seed() -> list[dict]:
        with ARQ_PRODUTOS.open(encoding="utf-8-sig", newline="") as arquivo:
            return [
                {
                    "id": _slug(linha["produto"]),
                    "nome": linha["produto"],
                    "categoria": linha["categoria"],
                    "descricao": linha["descricao"],
                    "criterio_3": linha["criterio_3"],
                    "criterio_7": linha["criterio_7"],
                    "ativo": True,
                    "ordem": ordem,
                    "versao_matriz": linha["versao_matriz"],
                }
                for ordem, linha in enumerate(csv.DictReader(arquivo), start=1)
            ]

    def _gravar(self, ofertas: list[dict]) -> None:
        gravar_json_atomico(
            self._arquivo, {"ofertas": ofertas}, versao_esquema=VERSAO_ESQUEMA_PORTFOLIO
        )

    def _ler(self) -> list[dict]:
        try:
            dados = json.loads(self._arquivo.read_text(encoding="utf-8"))
            if not isinstance(dados, dict):
                raise ValueError("estrutura inválida")
            conferir_versao_esquema(
                _versao_portfolio(dados),
                suportada=VERSAO_ESQUEMA_PORTFOLIO,
                nome=self._arquivo.name,
            )
            ofertas = dados.get("ofertas")
            if not isinstance(ofertas, list) or len(ofertas) > _MAX_OFERTAS:
                raise ValueError("lista de ofertas inválida")
            ids, nomes = set(), set()
            for oferta in ofertas:
                if not isinstance(oferta, dict):
                    raise ValueError("oferta inválida")
                id_, versao = oferta["id"], oferta["versao_matriz"]
                if not isinstance(id_, str) or not id_ or id_ in ids:
                    raise ValueError("ID inválido ou duplicado")
                if not isinstance(versao, str) or not re.fullmatch(
                    r"v[1-9][0-9]*", versao
                ):
                    raise ValueError("versão da matriz inválida")
                _normalizar_campos(oferta)
                nome = _norm_nome(oferta["nome"])
                if nome in nomes:
                    raise ValueError("nome duplicado")
                ids.add(id_)
                nomes.add(nome)
            return ofertas
        except (VersaoEsquemaNaoSuportada, VersaoEsquemaInvalida) as exc:
            # A mensagem cita só o nome do arquivo e o motivo fixo (nunca o valor nem o caminho).
            raise _RECUSA_DE_VERSAO[type(exc)](str(exc)) from None
        except (ValueError, KeyError, RecursionError) as exc:
            raise PortfolioCorrompido(
                f"Portfólio corrompido em {self._arquivo}: {exc}"
            ) from exc

    def listar(self, incluir_arquivadas: bool = False) -> list[dict]:
        """Retorna as ofertas em ordem, excluindo arquivadas por padrão."""
        with _LOCK:
            ofertas = self._ler()
        return sorted(
            (o for o in ofertas if incluir_arquivadas or o["ativo"]),
            key=lambda o: o["ordem"],
        )

    def produtos_ativos(self) -> list[dict[str, str]]:
        """Expõe apenas os campos consumidos pela análise e pela API."""
        campos = (*_CAMPOS_TEXTO, "versao_matriz")
        return [{campo: oferta[campo] for campo in campos} for oferta in self.listar()]

    @staticmethod
    def _nova_oferta(ofertas: list[dict], campos: dict) -> dict:
        if len(ofertas) >= _MAX_OFERTAS:
            raise OfertaInvalida(
                f"O portfólio comporta no máximo {_MAX_OFERTAS} ofertas."
            )
        oferta = {
            "id": "",
            "ativo": True,
            "versao_matriz": "v1",
            "categoria": "",
            "ordem": max((o["ordem"] for o in ofertas), default=0) + 1,
            **campos,
        }
        _validar_oferta(oferta, ofertas)
        base = _slug(oferta["nome"])
        ids = {o["id"] for o in ofertas}
        id_, sufixo = base, 1
        while id_ in ids:
            sufixo += 1
            id_ = f"{base}-{sufixo}"
        oferta["id"] = id_
        return oferta

    def criar(
        self,
        nome: str,
        descricao: str,
        criterio_3: str,
        criterio_7: str,
        *,
        categoria: str = "",
        ordem: int | None = None,
    ) -> dict:
        """Cria uma oferta ativa com ID estável e versão v1."""
        campos: dict = dict(
            nome=nome,
            descricao=descricao,
            criterio_3=criterio_3,
            criterio_7=criterio_7,
            categoria=categoria,
        )
        if ordem is not None:
            campos["ordem"] = ordem
        with _LOCK:
            ofertas = self._ler()
            oferta = self._nova_oferta(ofertas, campos)
            self._gravar([*ofertas, oferta])
            return oferta

    @staticmethod
    def _oferta_editada(ofertas: list[dict], atual: dict, campos: dict) -> dict:
        editaveis = (*_CAMPOS_TEXTO, "ordem", "ativo")
        if invalidos := campos.keys() - editaveis:
            raise OfertaInvalida(
                f"Campos não editáveis: {', '.join(sorted(invalidos))}."
            )
        oferta = _validar_oferta({**atual, **campos}, ofertas)
        if any(
            oferta[campo] != atual[campo]
            for campo in ("nome", "criterio_3", "criterio_7")
        ):
            oferta["versao_matriz"] = f"v{int(atual['versao_matriz'][1:]) + 1}"
        return oferta

    def atualizar(self, id: str, **campos: object) -> dict:
        """Atualiza apenas os campos informados, preservando o ID da oferta."""
        with _LOCK:
            ofertas = self._ler()
            for indice, atual in enumerate(ofertas):
                if atual["id"] == id:
                    oferta = self._oferta_editada(ofertas, atual, campos)
                    if oferta != atual:
                        ofertas[indice] = oferta
                        self._gravar(ofertas)
                    return oferta
            raise OfertaNaoEncontrada(f"Oferta {id!r} não encontrada.")

    def arquivar(self, id: str) -> dict:
        """Desativa a oferta sem excluí-la do portfólio."""
        return self.atualizar(id, ativo=False)

    def importar_csv(self, texto: str) -> dict[str, int]:
        """Mescla pelo nome normalizado e grava somente se todas as linhas forem válidas."""
        leitor, colunas = _abrir_csv(texto)
        contagem = dict(criadas=0, atualizadas=0, inalteradas=0)
        erros: list[dict] = []
        nomes_csv: set[str] = set()
        with _LOCK:
            ofertas = self._ler()
            por_nome = {_norm_nome(o["nome"]): i for i, o in enumerate(ofertas)}
            while True:
                linha = (
                    leitor.line_num + 1
                )  # Início físico, inclusive para células multilinha.
                try:
                    valores = next(leitor)
                except StopIteration:
                    break
                except csv.Error as exc:
                    erros.append(_erro_csv(linha, f"CSV malformado: {exc}"))
                    break
                if not valores:
                    continue
                if len(valores) != len(colunas):
                    erros.append(
                        _erro_csv(linha, "Número de campos diferente do cabeçalho.")
                    )
                    continue
                campos = {
                    c: v
                    for c, v in zip(colunas, valores, strict=False)
                    if c in _CAMPOS_TEXTO
                }
                nome = _norm_nome(campos["nome"])
                if nome in nomes_csv:
                    erros.append(
                        _erro_csv(linha, f"Nome duplicado no CSV: {campos['nome']!r}.")
                    )
                    continue
                nomes_csv.add(nome)
                try:
                    indice = por_nome.get(nome)
                    if indice is None:
                        oferta = self._nova_oferta(ofertas, campos)
                        por_nome[nome] = len(ofertas)
                        ofertas.append(oferta)
                        contagem["criadas"] += 1
                    else:
                        atual = ofertas[indice]
                        oferta = self._oferta_editada(
                            ofertas, atual, {**campos, "ativo": True}
                        )
                        ofertas[indice] = oferta
                        contagem[
                            "inalteradas" if oferta == atual else "atualizadas"
                        ] += 1
                except OfertaInvalida as exc:
                    erros.append(_erro_csv(linha, str(exc)))
            if erros:
                raise ErroImportacao(erros)
            if contagem["criadas"] or contagem["atualizadas"]:
                self._gravar(ofertas)
        return contagem
