"""Base comum para as falhas esperadas do Sift, independente do transporte."""


class ErroSift(Exception):
    """Falha reconhecida pelo Sift; cada interface decide como apresentá-la."""
