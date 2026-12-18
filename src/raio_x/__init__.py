"""Sift: inteligência comercial e qualificação de leads com evidências verificadas."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("sift")
except PackageNotFoundError:  # rodando de src/ sem instalar
    __version__ = "0.0.0+src"
