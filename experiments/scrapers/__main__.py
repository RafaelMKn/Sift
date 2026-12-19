import sys

from .cli import main

if (
    __name__ == "__main__"
):  # O spawn do multiprocessing reimporta este módulo como __mp_main__.
    sys.exit(main())
