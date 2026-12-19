"""Escrita atômica de bytes e JSON e envelope de versão de esquema."""

import json
import os
import stat
from pathlib import Path
from typing import Any
from uuid import uuid4


def _escrever_tudo(fd: int, dados: bytes) -> None:
    restante = memoryview(dados)
    while restante:
        restante = restante[os.write(fd, restante) :]


def _modo_do_existente(caminho: Path) -> int | None:
    try:
        return stat.S_IMODE(caminho.stat().st_mode)
    except FileNotFoundError:
        return None


def _sincronizar_pasta(pasta: Path) -> None:
    """Torna o rename durável. Em plataformas sem fsync de diretório, segue sem ele."""
    if os.name == "nt":
        return
    try:
        fd = os.open(pasta, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass  # o rename já aconteceu; só a durabilidade imediata fica sem garantia
    finally:
        os.close(fd)


def gravar_bytes_atomico(caminho: Path | str, conteudo: bytes) -> None:
    """Grava `conteudo` em `caminho` sem nunca deixar o arquivo pela metade.

    Temporário na mesma pasta (o rename precisa ficar no mesmo sistema de arquivos),
    `fsync` do conteúdo, `os.replace` e `fsync` da pasta. Se algo falhar antes do
    `os.replace`, o arquivo anterior segue intacto e o temporário é removido.
    """
    destino = Path(caminho)
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporario = destino.with_name(f".{destino.name}.{uuid4().hex}.tmp")
    modo = _modo_do_existente(destino)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    fd = os.open(temporario, flags, 0o600)
    try:
        try:
            if modo is not None and hasattr(os, "fchmod"):
                os.fchmod(fd, modo)
            _escrever_tudo(fd, conteudo)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(temporario, destino)
    except BaseException:
        temporario.unlink(missing_ok=True)
        raise
    _sincronizar_pasta(destino.parent)


def gravar_json_atomico(
    caminho: Path | str, dados: Any, *, versao_esquema: int | None = None
) -> None:
    """Grava JSON (UTF-8, indent=2) de forma atômica; ver `gravar_bytes_atomico`.

    Com `versao_esquema`, `dados` precisa ser um objeto e o campo `versao_esquema` é
    gravado como primeiro campo, substituindo o que `dados` já trouxer. A serialização
    termina antes de tocar o disco: dado não serializável não deixa rastro.
    """
    if versao_esquema is not None:
        if not isinstance(dados, dict):
            raise TypeError("versao_esquema exige que os dados sejam um objeto JSON")
        dados = {
            "versao_esquema": versao_esquema,
            **{k: v for k, v in dados.items() if k != "versao_esquema"},
        }
    texto = json.dumps(dados, ensure_ascii=False, indent=2)
    gravar_bytes_atomico(caminho, texto.encode("utf-8"))


# Envelope de esquema (#5): `{"versao_esquema": N, "dados": ...}`. A versão 1 é o
# formato legado, sem envelope; por isso o envelope começa na versão 2.
_CHAVES_ENVELOPE = {"versao_esquema", "dados"}
VERSAO_ESQUEMA_RESULTADO = 2


class VersaoEsquemaInvalida(ValueError):
    """O arquivo declara uma versão de esquema que não é um inteiro.

    A mensagem cita só o nome do arquivo, nunca o valor declarado nem o caminho; a CLI a
    mostra como recusa (#68).
    """


class VersaoEsquemaNaoSuportada(ValueError):
    """O arquivo declara uma versão de esquema que esta versão do Sift não lê.

    `nome` e `suportada` (quando conhecidos) permitem à CLI montar um motivo sem o valor
    declarado: ver `motivo_versao_recusada`. `seguro` marca a mensagem que já não o traz.
    """

    def __init__(
        self,
        mensagem: str,
        *,
        nome: str | None = None,
        suportada: int | None = None,
        seguro: bool = False,
    ):
        super().__init__(mensagem)
        self.nome = nome
        self.suportada = suportada
        self.seguro = seguro


def motivo_versao_recusada(
    exc: BaseException, *, nome: str | None = None, suportada: int | None = None
) -> str:
    """Motivo de uma recusa de versão que não repete o valor declarado no arquivo.

    A mensagem da exceção pode trazer a versão recebida (contrato do envelope, #5); a CLI
    não a mostra (#68). Cita só o nome do arquivo e a versão vigente, que vêm do código.
    `nome` e `suportada` explícitos valem sobre os da exceção. Mensagem já marcada como
    segura (a da guarda de gravação) segue como está.
    """
    if getattr(exc, "seguro", False):
        return str(exc)
    nome = nome or getattr(exc, "nome", None)
    suportada = suportada if suportada is not None else getattr(exc, "suportada", None)
    if nome is None or suportada is None:
        return (
            "versão de esquema não suportada por esta versão do Sift. "
            "O arquivo não foi alterado."
        )
    return _motivo_nao_suportada(nome, suportada)


def _motivo_nao_suportada(nome: str, suportada: int) -> str:
    return (
        f"{nome}: versão de esquema não suportada por esta versão do Sift "
        f"(suportada: {suportada}). O arquivo não foi alterado."
    )


def conferir_versao_esquema(versao: object, *, suportada: int, nome: str) -> None:
    """Recusa versão não inteira, desconhecida ou mais nova que `suportada`.

    `nome` entra na mensagem; passe só o nome do arquivo, nunca o caminho completo.
    """
    if type(versao) is not int:
        raise VersaoEsquemaInvalida(f"{nome}: versão de esquema inválida.")
    if versao > suportada:
        raise VersaoEsquemaNaoSuportada(
            f"{nome} usa a versão de esquema {versao}, mais nova que a suportada "
            f"({suportada}). Atualize o Sift; o arquivo não foi alterado.",
            nome=nome,
            suportada=suportada,
        )
    if versao != suportada:
        raise VersaoEsquemaNaoSuportada(
            f"{nome}: versão de esquema {versao} desconhecida (suportada: {suportada}).",
            nome=nome,
            suportada=suportada,
        )


def gravar_json_versionado(
    caminho: Path | str, dados: Any, *, versao_esquema: int
) -> None:
    """Grava `dados` no envelope versionado, de forma atômica."""
    gravar_json_atomico(caminho, {"versao_esquema": versao_esquema, "dados": dados})


def _carregar_json(caminho: Path) -> Any:
    """Lê e decodifica o JSON; aninhamento além do limite de recursão é JSON inválido.

    O `RecursionError` do decodificador vira `ValueError`, o mesmo tipo do JSON
    malformado, para seguir o caminho de erro e de recuperação já existente. A
    mensagem leva só o nome do arquivo.
    """
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except RecursionError:
        raise ValueError(
            f"{caminho.name}: JSON inválido (aninhamento excessivo)."
        ) from None


def ler_json_versionado(caminho: Path | str, *, versao_suportada: int) -> Any:
    """Lê um JSON gravado por `gravar_json_versionado` e devolve os `dados`.

    Sem envelope (objeto sem `versao_esquema` ou qualquer outro valor na raiz), o
    conteúdo é a versão 1 legada e volta inteiro; o chamador valida a estrutura.
    Versão maior que a suportada levanta `VersaoEsquemaNaoSuportada`.
    """
    caminho = Path(caminho)
    bruto = _carregar_json(caminho)
    if not isinstance(bruto, dict) or "versao_esquema" not in bruto:
        return bruto
    conferir_versao_esquema(
        bruto["versao_esquema"], suportada=versao_suportada, nome=caminho.name
    )
    if bruto.keys() != _CHAVES_ENVELOPE:
        raise ValueError(f"{caminho.name}: envelope de esquema inválido.")
    return bruto["dados"]


def gravar_json_resultado(caminho: Path | str, registros: list[Any]) -> None:
    """Grava `resultado.json` na versão de esquema vigente."""
    gravar_json_versionado(caminho, registros, versao_esquema=VERSAO_ESQUEMA_RESULTADO)


def conferir_resultado_gravavel(caminho: Path | str) -> None:
    """Recusa sobrescrever `resultado.json` cuja versão de esquema declarada não é gravável.

    Gravável: arquivo ausente, legado (sem `versao_esquema`), de versão inteira de 1 até
    a vigente ou ilegível (JSON inválido). Recusado, sem tocar no arquivo: versão maior
    que a vigente e versão declarada que não é inteira (texto, decimal, booleano, nulo),
    zero ou negativa. A mensagem cita só o nome do arquivo, nunca o valor declarado.
    """
    caminho = Path(caminho)
    try:
        bruto = _carregar_json(caminho)
    except (FileNotFoundError, ValueError):
        return
    if not isinstance(bruto, dict) or "versao_esquema" not in bruto:
        return
    versao = bruto["versao_esquema"]
    if type(versao) is not int or versao < 1:
        raise VersaoEsquemaNaoSuportada(
            f"{caminho.name}: versão de esquema inválida (esperado: inteiro de 1 a "
            f"{VERSAO_ESQUEMA_RESULTADO}). O arquivo não foi alterado.",
            seguro=True,
        )
    if versao > VERSAO_ESQUEMA_RESULTADO:
        raise VersaoEsquemaNaoSuportada(
            _motivo_nao_suportada(caminho.name, VERSAO_ESQUEMA_RESULTADO),
            nome=caminho.name,
            suportada=VERSAO_ESQUEMA_RESULTADO,
            seguro=True,
        )


def ler_json_resultado(caminho: Path | str) -> list[Any]:
    """Lê `resultado.json` (envelope vigente ou lista legada) e devolve os registros."""
    registros = ler_json_versionado(caminho, versao_suportada=VERSAO_ESQUEMA_RESULTADO)
    if not isinstance(registros, list):
        raise ValueError(f"{Path(caminho).name}: a lista de registros é inválida.")
    return registros
