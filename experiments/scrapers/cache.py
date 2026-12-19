"""Cache de respostas em disco (chave: URL lógica), usado nas rodadas frio/quente."""

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path


class CacheInvalido(RuntimeError):
    """Entrada de cache ilegível ou incompleta."""


@dataclass(frozen=True)
class Resposta:
    status: int
    location: str | None
    content_type: str | None
    corpo: bytes


class Cache:
    def __init__(self, pasta: Path) -> None:
        self.pasta = pasta
        pasta.mkdir(parents=True, exist_ok=True)

    def _base(self, url: str) -> Path:
        return self.pasta / hashlib.sha256(url.encode()).hexdigest()

    def obter(self, url: str) -> Resposta | None:
        base = self._base(url)
        meta = base.with_suffix(".json")
        if not meta.exists():
            return None
        try:
            dados = json.loads(meta.read_text(encoding="utf-8"))
            corpo = base.with_suffix(".corpo").read_bytes()
            return Resposta(
                int(dados["status"]), dados["location"], dados["content_type"], corpo
            )
        except (OSError, ValueError, KeyError, TypeError) as erro:
            raise CacheInvalido(
                f"entrada de cache ilegível ({type(erro).__name__})"
            ) from erro

    def gravar(self, url: str, resposta: Resposta) -> None:
        """Grava o corpo e, por último, os metadados: sem metadados, a entrada não existe."""
        base = self._base(url)
        meta = {
            "status": resposta.status,
            "location": resposta.location,
            "content_type": resposta.content_type,
        }
        self._atomico(base.with_suffix(".corpo"), resposta.corpo)
        self._atomico(base.with_suffix(".json"), json.dumps(meta).encode())

    def _atomico(self, destino: Path, conteudo: bytes) -> None:
        temporario = destino.with_name(
            f"{destino.name}.{os.getpid()}.{id(conteudo)}.tmp"
        )
        temporario.write_bytes(conteudo)
        os.replace(temporario, destino)

    def bytes_em_disco(self) -> int:
        return sum(f.stat().st_size for f in self.pasta.iterdir() if f.is_file())
