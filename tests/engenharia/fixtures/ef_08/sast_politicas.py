import os
import subprocess

import httpx

# Arquivo de análise estática: não é importado nem executado nos testes.
httpx.get("https://example.invalid")
httpx.Client(timeout=None, verify=False)
subprocess.run(["claude", "--version"], check=True)
os.environ.get("EXEMPLO_API_KEY")
