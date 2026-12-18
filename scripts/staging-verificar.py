"""Provas e medições do staging local, só com a biblioteca padrão.

staging-verificar.py escuta --pid PID --porta PORTA
    Lista os sockets em LISTEN do processo e falha se algum não for loopback. Depois tenta
    conectar na mesma porta pelo IP não-loopback do servidor e exige que a conexão falhe.
staging-verificar.py lote --url URL [--repetir N]
    Envia o CSV sintético N vezes pela API e espera cada lote concluir (smoke ponta a ponta).
staging-verificar.py medir --pid PID --url URL [--parado S] [--repetir N]
    Mede RSS e CPU do processo parado (S segundos) e sob N lotes sequenciais.
"""

import argparse
import json
import os
import socket
import sys
import threading
import time
import uuid
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import urlsplit

CSV_EXEMPLO = Path(__file__).resolve().with_name("staging-lote-exemplo.csv")
LOOPBACK = {"127.0.0.1", "::1"}
LIMITE_LOTE_S = 300


def _endereco(hexa: str, v6: bool) -> str:
    ip, _, porta = hexa.partition(":")
    if v6:
        bruto = bytes.fromhex(ip)
        palavras = [bruto[i : i + 4][::-1] for i in range(0, 16, 4)]
        return (
            f"{socket.inet_ntop(socket.AF_INET6, b''.join(palavras))}:{int(porta, 16)}"
        )
    return f"{socket.inet_ntoa(bytes.fromhex(ip)[::-1])}:{int(porta, 16)}"


def sockets_em_escuta(pid: int) -> list[str]:
    """Endereços em LISTEN (tcp/tcp6) cujos inodes pertencem aos descritores do PID."""
    inodes = set()
    for fd in Path(f"/proc/{pid}/fd").iterdir():
        alvo = os.readlink(fd)
        if alvo.startswith("socket:["):
            inodes.add(alvo[8:-1])
    achados = []
    for nome, v6 in (("tcp", False), ("tcp6", True)):
        linhas = Path(f"/proc/{pid}/net/{nome}").read_text().splitlines()[1:]
        for linha in linhas:
            campos = linha.split()
            if campos[3] == "0A" and campos[9] in inodes:
                achados.append(_endereco(campos[1], v6))
    return sorted(achados)


def ip_nao_loopback() -> str | None:
    """IP de saída do servidor, descoberto sem enviar pacote (UDP connect só escolhe a rota)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("192.0.2.1", 9))
            ip = str(sock.getsockname()[0])
        except OSError:
            return None
    return None if ip.startswith("127.") else ip


def comando_escuta(pid: int, porta: int) -> int:
    enderecos = sockets_em_escuta(pid)
    print(f"LISTEN do PID {pid}: {', '.join(enderecos) or 'nenhum'}")
    esperado = {f"{ip}:{porta}" for ip in LOOPBACK}
    if not enderecos or any(e not in esperado for e in enderecos):
        print("FALHA: o processo escuta fora de 127.0.0.1/::1 (ou não escuta).")
        return 1
    ip = ip_nao_loopback()
    if ip is None:
        print("Sem IP não-loopback neste host: teste de conexão externa não aplicável.")
        return 0
    try:
        with socket.create_connection((ip, porta), timeout=3):
            print(f"FALHA: {ip}:{porta} aceitou conexão.")
            return 1
    except OSError as erro:
        print(f"OK: conexão a {ip}:{porta} recusada ({type(erro).__name__}: {erro}).")
    return 0


def _requisitar(
    url: str,
    metodo: str,
    caminho: str,
    corpo: bytes | None = None,
    cabecalhos: dict | None = None,
) -> tuple[int, bytes]:
    partes = urlsplit(url)
    conexao = HTTPConnection(
        partes.hostname or "127.0.0.1", partes.port or 80, timeout=30
    )
    try:
        conexao.request(metodo, caminho, body=corpo, headers=cabecalhos or {})
        resposta = conexao.getresponse()
        return resposta.status, resposta.read()
    finally:
        conexao.close()


def _multipart(nome: str, conteudo: bytes) -> tuple[bytes, str]:
    limite = uuid.uuid4().hex
    corpo = (
        (
            f'--{limite}\r\nContent-Disposition: form-data; name="arquivo"; '
            f'filename="{nome}"\r\nContent-Type: text/csv\r\n\r\n'
        ).encode()
        + conteudo
        + f"\r\n--{limite}--\r\n".encode()
    )
    return corpo, f"multipart/form-data; boundary={limite}"


def rodar_lote(url: str) -> float:
    """Envia o CSV sintético, espera a tarefa concluir e confere a fila. Devolve a duração."""
    inicio = time.monotonic()
    corpo, tipo = _multipart("lote-staging.csv", CSV_EXEMPLO.read_bytes())
    status, bruto = _requisitar(
        url, "POST", "/api/tarefas/lote/upload", corpo, {"Content-Type": tipo}
    )
    if status != 202:
        raise SystemExit(f"upload recusado: HTTP {status} {bruto[:200]!r}")
    tarefa = json.loads(bruto)["id"]
    while time.monotonic() - inicio < LIMITE_LOTE_S:
        status, bruto = _requisitar(url, "GET", f"/api/tarefas/{tarefa}")
        estado = json.loads(bruto)
        if estado["estado"] == "concluida":
            break
        if estado["estado"] == "falhou":
            raise SystemExit(f"lote falhou: {estado.get('erro')}")
        time.sleep(0.5)
    else:
        raise SystemExit(f"lote não terminou em {LIMITE_LOTE_S}s")
    duracao = time.monotonic() - inicio
    _, bruto = _requisitar(url, "GET", "/api/fila")
    lojas = json.loads(bruto)["lojas"]
    if len(lojas) < 2:
        raise SystemExit(
            f"fila com {len(lojas)} lead(s); esperava os 2 do CSV sintético"
        )
    return duracao


def comando_lote(url: str, repetir: int) -> int:
    for numero in range(1, repetir + 1):
        print(f"lote {numero}/{repetir}: concluído em {rodar_lote(url):.1f}s")
    return 0


def _campo_status(pid: int, campo: str) -> int:
    for linha in Path(f"/proc/{pid}/status").read_text().splitlines():
        if linha.startswith(campo + ":"):
            return int(linha.split()[1])
    return 0


def _ticks_cpu(pid: int) -> int:
    campos = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return int(campos[11]) + int(campos[12])  # utime + stime


class Amostrador(threading.Thread):
    def __init__(self, pid: int, intervalo: float = 0.5) -> None:
        super().__init__(daemon=True)
        self.pid, self.intervalo = pid, intervalo
        self.parar = threading.Event()
        self.rss: list[int] = []

    def run(self) -> None:
        while not self.parar.wait(self.intervalo):
            self.rss.append(_campo_status(self.pid, "VmRSS"))


def medir_janela(pid: int, acao: object) -> dict[str, float]:
    """Roda `acao()` amostrando RSS; CPU = ticks consumidos / tempo de relógio."""
    hz = os.sysconf("SC_CLK_TCK")
    amostrador = Amostrador(pid)
    cpu0, t0 = _ticks_cpu(pid), time.monotonic()
    amostrador.start()
    try:
        acao()  # type: ignore[operator]
    finally:
        amostrador.parar.set()
        amostrador.join()
    decorrido = time.monotonic() - t0
    rss = amostrador.rss or [_campo_status(pid, "VmRSS")]
    return {
        "segundos": round(decorrido, 1),
        "cpu_pct": round((_ticks_cpu(pid) - cpu0) / hz / decorrido * 100, 1),
        "rss_medio_mib": round(sum(rss) / len(rss) / 1024, 1),
        "rss_pico_mib": round(max(rss) / 1024, 1),
        "hwm_mib": round(_campo_status(pid, "VmHWM") / 1024, 1),
    }


def comando_medir(pid: int, url: str, parado: int, repetir: int) -> int:
    carga = os.getloadavg()
    print(
        f"ambiente: nproc={os.cpu_count()} loadavg={carga[0]:.2f} {carga[1]:.2f} {carga[2]:.2f}"
    )
    if parado > 0:
        print("parado:", json.dumps(medir_janela(pid, lambda: time.sleep(parado))))
    if repetir > 0:
        print(
            f"sob_lote({repetir}x):",
            json.dumps(medir_janela(pid, lambda: comando_lote(url, repetir))),
        )
    print(f"VmHWM total: {_campo_status(pid, 'VmHWM') / 1024:.1f} MiB")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="comando", required=True)
    esc = sub.add_parser("escuta")
    esc.add_argument("--pid", type=int, required=True)
    esc.add_argument("--porta", type=int, required=True)
    lote = sub.add_parser("lote")
    lote.add_argument("--url", required=True)
    lote.add_argument("--repetir", type=int, default=1)
    med = sub.add_parser("medir")
    med.add_argument("--pid", type=int, required=True)
    med.add_argument("--url", required=True)
    med.add_argument("--parado", type=int, default=30)
    med.add_argument("--repetir", type=int, default=5)
    args = parser.parse_args()
    if args.comando == "escuta":
        return comando_escuta(args.pid, args.porta)
    if args.comando == "lote":
        return comando_lote(args.url, args.repetir)
    return comando_medir(args.pid, args.url, args.parado, args.repetir)


if __name__ == "__main__":
    sys.exit(main())
