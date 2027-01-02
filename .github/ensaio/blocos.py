# blocos.txt -> um arquivo por bloco, com LF. Uso: blocos.py blocos.txt pasta SHA ANTIGO
# Os blocos ficam como no guia (commit ANTIGO). Em <pasta>/antigo saem como estão;
# em <pasta> sai o mesmo texto com o commit trocado pelo SHA em teste.
import re
import sys
from pathlib import Path

origem, pasta, sha, antigo = sys.argv[1], Path(sys.argv[2]), sys.argv[3], sys.argv[4]
partes = re.split(r"^@@ (\S+)\n", Path(origem).read_text(encoding="utf-8"), flags=re.M)[1:]
trocados = 0
for nome, corpo in zip(partes[::2], partes[1::2]):
    for raiz, texto in ((pasta / "antigo", corpo), (pasta, corpo.replace(antigo, sha))):
        destino = raiz / nome
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(texto, encoding="utf-8", newline="\n")
    trocados += antigo in corpo
assert trocados == 3, f"esperava trocar o commit em 3 blocos p2-baixar, achei {trocados}"
print(f"{len(partes) // 2} blocos; commit em teste {sha[:12]}, versão anterior {antigo[:12]}")
