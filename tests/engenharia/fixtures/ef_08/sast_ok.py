import os
import subprocess

import httpx

subprocess.run(["programa", "argumento"], shell=False, check=True)
httpx.get("https://example.invalid", timeout=5.0, verify=True)
os.getenv("SIFT_MODE")
