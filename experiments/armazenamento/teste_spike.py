"""Testes do spike de armazenamento (#10) (unittest da biblioteca padrão; fora do pytest do produto).

Rodar da raiz do repositório:

    uv run -q --no-project --python 3.12 \
      --with-requirements experiments/armazenamento/requirements.txt \
      python -m unittest discover -s experiments/armazenamento -p 'teste_*.py' -v
"""

from __future__ import annotations

import io
import json
import os
import queue
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import opcao_duckdb as ddb
import opcao_snapshots as snaps
from concorrencia import rodar
from dados import estabelecimentos, gravar_csv, texto_snapshot
from medir import FalhaDeInvariante, trocar_atomico

SPIKE = Path(__file__).with_name("spike.py")
PEQUENO = [
    "--estabelecimentos",
    "300",
    "--repeticoes",
    "1",
    "--consultas",
    "3",
    "--leitores",
    "1",
    "--duracao",
    "0.5",
    "--snapshots",
    "20",
]


class _BaseCli(unittest.TestCase):
    """Roda a CLI real (`spike.py` em subprocesso) com TMPDIR numa pasta própria.

    Assim o teste enxerga a pasta de trabalho temporária que a execução cria
    (`sift-spike-*`) e confere se ela foi removida ou mantida.
    """

    def setUp(self) -> None:
        self.base = Path(tempfile.mkdtemp(prefix="teste-spike-cli-"))
        self.addCleanup(shutil.rmtree, self.base, True)
        self.tmp = self.base / "tmp"
        self.tmp.mkdir()
        self.status = self.base / "status.txt"

    def _ambiente(self) -> dict[str, str]:
        return {**os.environ, "TMPDIR": str(self.tmp)}

    def _cli(
        self, *args: str, stdout: int | io.IOBase = subprocess.PIPE
    ) -> subprocess.CompletedProcess[str]:
        # Argumentos fixos: o próprio interpretador e o script desta pasta.
        return subprocess.run(  # noqa: S603
            [sys.executable, str(SPIKE), *args],
            stdout=stdout,
            stderr=subprocess.PIPE,
            text=True,
            timeout=600,
            check=False,
            env=self._ambiente(),
        )

    def _cli_bytes(
        self, ambiente: dict[str, str], *args: str
    ) -> subprocess.CompletedProcess[bytes]:
        """Roda a CLI real lendo o stdout como bytes, com variáveis extras."""
        return subprocess.run(  # noqa: S603
            [sys.executable, str(SPIKE), *args],
            capture_output=True,
            timeout=600,
            check=False,
            env={**self._ambiente(), **ambiente},
        )

    def _cli_com_falhas(
        self, simulacoes: tuple[str, ...], *args: str
    ) -> subprocess.CompletedProcess[str]:
        """Roda a CLI com falhas injetadas; ver `_ENVOLTORIO` para os tipos."""
        return subprocess.run(  # noqa: S603
            [
                sys.executable,
                "-c",
                _ENVOLTORIO,
                str(SPIKE),
                ",".join(simulacoes),
                str(self.status),
                *args,
            ],
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
            env=self._ambiente(),
        )

    def _pastas_de_trabalho(self) -> list[Path]:
        return sorted(self.tmp.iterdir())

    @staticmethod
    def _linhas(proc: subprocess.CompletedProcess[str], prefixo: str) -> list[str]:
        return [x for x in proc.stderr.splitlines() if x.startswith(prefixo)]

    def _sem_traceback(self, proc: subprocess.CompletedProcess[str]) -> None:
        self.assertNotIn("Traceback", proc.stderr, proc.stderr[-2000:])
        if self.status.exists():
            self.assertNotIn("traceback=", self.status.read_text(encoding="utf-8"))


class TesteRelatorioNoStdout(_BaseCli):
    """O relatório sai no stdout (Markdown ou JSON) e a pasta temporária some."""

    def test_markdown_por_padrao_e_pasta_temporaria_removida(self) -> None:
        proc = self._cli(*PEQUENO)

        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        self.assertTrue(proc.stdout.startswith("# Resultados do spike"))
        with self.assertRaises(ValueError):
            json.loads(proc.stdout)
        self.assertEqual(proc.stderr, "")
        self.assertEqual(self._pastas_de_trabalho(), [])

    def test_json_e_um_documento_valido_com_as_tres_opcoes(self) -> None:
        proc = self._cli("--json", *PEQUENO)

        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        dados = json.loads(proc.stdout)
        for chave in ("sqlite", "duckdb", "parquet", "snapshots"):
            self.assertIn(chave, dados)
        self.assertTrue(dados["respostas_identicas_entre_opcoes"])
        self.assertEqual(proc.stderr, "")
        self.assertEqual(self._pastas_de_trabalho(), [])

    def test_manter_preserva_a_pasta_e_avisa_o_caminho(self) -> None:
        proc = self._cli("--manter", *PEQUENO)

        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        self.assertTrue(proc.stdout.startswith("# Resultados do spike"))
        pastas = self._pastas_de_trabalho()
        self.assertEqual(len(pastas), 1)
        self.assertTrue(pastas[0].name.startswith("sift-spike-"))
        self.assertEqual(
            self._linhas(proc, "AVISO:"),
            [f"AVISO: pasta de trabalho mantida em {pastas[0]}."],
        )
        self.assertTrue((pastas[0] / "estabelecimentos.csv").is_file())

    def test_stdout_que_nao_aceita_escrita_sai_com_1_sem_traceback(self) -> None:
        if not os.path.exists("/dev/full"):
            self.skipTest("/dev/full indisponível")
        with open("/dev/full", "w", encoding="utf-8") as cheio:
            proc = self._cli(*PEQUENO, stdout=cheio)

        self.assertEqual(proc.returncode, 1, proc.stderr[-2000:])
        self.assertEqual(
            len(self._linhas(proc, "FALHA: não foi possível escrever o relatório")), 1
        )
        self._sem_traceback(proc)
        self.assertEqual(self._pastas_de_trabalho(), [])


class TesteCodificacaoDoRelatorio(_BaseCli):
    """O relatório é UTF-8 no stdout, qualquer que seja o locale (L-026)."""

    ASCII = {"PYTHONIOENCODING": "ascii"}

    def test_markdown_sai_em_utf_8_com_o_terminal_em_ascii(self) -> None:
        proc = self._cli_bytes(self.ASCII, *PEQUENO)

        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        texto = proc.stdout.decode("utf-8")
        self.assertTrue(texto.startswith("# Resultados do spike"))
        self.assertIn("Duração total do spike", texto)
        self.assertEqual(proc.stderr, b"")
        self.assertEqual(self._pastas_de_trabalho(), [])

    def test_json_sai_em_utf_8_com_o_terminal_em_ascii(self) -> None:
        proc = self._cli_bytes(self.ASCII, "--json", *PEQUENO)

        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        dados = json.loads(proc.stdout.decode("utf-8"))
        self.assertTrue(dados["respostas_identicas_entre_opcoes"])
        self.assertEqual(proc.stderr, b"")
        self.assertEqual(self._pastas_de_trabalho(), [])

    def test_relatorio_que_nao_codifica_sai_com_1_e_diagnostico(self) -> None:
        proc = self._cli_com_falhas(("relatorio_nao_codifica",), *PEQUENO)

        self.assertEqual(proc.returncode, 1, proc.stderr[-2000:])
        self.assertEqual(proc.stdout, "")
        self.assertEqual(
            len(self._linhas(proc, "FALHA: não foi possível escrever o relatório")), 1
        )
        self._sem_traceback(proc)
        self.assertEqual(self._pastas_de_trabalho(), [])


class TesteArgumentos(_BaseCli):
    """Argumento inválido sai com 2 antes de criar qualquer pasta."""

    def test_opcoes_removidas_saem_com_2_por_argumento_desconhecido(self) -> None:
        for opcao, valor in (("--saida", "relatorios"), ("--dir", "trabalho")):
            with self.subTest(opcao):
                proc = self._cli(opcao, str(self.base / valor), *PEQUENO)

                self.assertEqual(proc.returncode, 2, proc.stderr[-2000:])
                self.assertEqual(proc.stdout, "")
                self.assertIn(f"unrecognized arguments: {opcao}", proc.stderr)
                self._sem_traceback(proc)
                self.assertEqual(self._pastas_de_trabalho(), [])
                self.assertFalse((self.base / valor).exists())

    def test_valores_invalidos_saem_com_2(self) -> None:
        casos = (
            ("--estabelecimentos", "0"),
            ("--repeticoes", "-1"),
            ("--consultas", "abc"),
            ("--leitores", "1,0"),
            ("--leitores", ","),
            ("--duracao", "0"),
            ("--snapshots", "x"),
        )
        for opcao, valor in casos:
            with self.subTest(opcao=opcao, valor=valor):
                proc = self._cli(opcao, valor)

                self.assertEqual(proc.returncode, 2, proc.stderr[-2000:])
                self.assertEqual(proc.stdout, "")
                self.assertIn(f"argument {opcao}", proc.stderr)
                self._sem_traceback(proc)
                self.assertEqual(self._pastas_de_trabalho(), [])


class TesteFalhasEmitidasPelaCli(_BaseCli):
    """Falhas de medição e de limpeza, injetadas só na operação alvo.

    Contrato: 0 sucesso, 1 invariante ou erro de medição, 2 argumento inválido.
    A limpeza e a emissão de aviso nunca mudam o exit nem geram traceback.
    """

    def _status(self) -> str:
        return self.status.read_text(encoding="utf-8").strip()

    def test_invariante_falha_com_1_stdout_vazio_e_pasta_removida(self) -> None:
        proc = self._cli_com_falhas(("invariante",), *PEQUENO)

        self.assertEqual(proc.returncode, 1, proc.stderr[-2000:])
        self.assertEqual(proc.stdout, "")
        self.assertEqual(self._linhas(proc, "FALHA:"), ["FALHA: invariante simulada"])
        self._sem_traceback(proc)
        self.assertEqual(self._pastas_de_trabalho(), [])

    def test_erro_de_medicao_falha_com_1_sem_traceback(self) -> None:
        proc = self._cli_com_falhas(("medicao",), *PEQUENO)

        self.assertEqual(proc.returncode, 1, proc.stderr[-2000:])
        self.assertEqual(proc.stdout, "")
        self.assertEqual(
            self._linhas(proc, "FALHA:"),
            ["FALHA: erro de medição (OSError): [Errno 5] erro simulado de medição"],
        )
        self._sem_traceback(proc)
        self.assertEqual(self._pastas_de_trabalho(), [])

    def test_falha_ao_criar_a_pasta_de_trabalho_sai_com_1(self) -> None:
        proc = self._cli_com_falhas(("mkdtemp",), *PEQUENO)

        self.assertEqual(proc.returncode, 1, proc.stderr[-2000:])
        self.assertEqual(proc.stdout, "")
        self.assertEqual(
            len(self._linhas(proc, "FALHA: não foi possível criar a pasta")), 1
        )
        self._sem_traceback(proc)

    def test_manter_com_invariante_preserva_a_pasta_e_mantem_o_exit_1(self) -> None:
        proc = self._cli_com_falhas(("invariante",), "--manter", *PEQUENO)

        self.assertEqual(proc.returncode, 1, proc.stderr[-2000:])
        self.assertEqual(proc.stdout, "")
        pastas = self._pastas_de_trabalho()
        self.assertEqual(len(pastas), 1)
        self.assertEqual(
            self._linhas(proc, "AVISO:"),
            [f"AVISO: pasta de trabalho mantida em {pastas[0]}."],
        )
        self._sem_traceback(proc)

    def test_rmtree_que_nao_remove_avisa_uma_vez_e_o_sucesso_continua_0(self) -> None:
        proc = self._cli_com_falhas(("rmtree_nao_remove",), *PEQUENO)

        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        self.assertTrue(proc.stdout.startswith("# Resultados do spike"))
        pastas = self._pastas_de_trabalho()
        self.assertEqual(len(pastas), 1)
        self.assertEqual(
            self._linhas(proc, "AVISO:"),
            [f"AVISO: não foi possível remover {pastas[0]}; remova à mão."],
        )
        self._sem_traceback(proc)

    def test_rmtree_que_nao_remove_nao_muda_o_exit_1_da_invariante(self) -> None:
        proc = self._cli_com_falhas(
            ("invariante", "rmtree_nao_remove"), "--json", *PEQUENO
        )

        self.assertEqual(proc.returncode, 1, proc.stderr[-2000:])
        self.assertEqual(proc.stdout, "")
        pastas = self._pastas_de_trabalho()
        self.assertEqual(len(pastas), 1)
        self.assertEqual(
            self._linhas(proc, "AVISO:"),
            [f"AVISO: não foi possível remover {pastas[0]}; remova à mão."],
        )
        self.assertEqual(self._linhas(proc, "FALHA:"), ["FALHA: invariante simulada"])
        self._sem_traceback(proc)

    def test_rmtree_que_levanta_oserror_vira_aviso_sem_mudar_o_exit(self) -> None:
        proc = self._cli_com_falhas(("invariante", "rmtree_erro"), *PEQUENO)

        self.assertEqual(proc.returncode, 1, proc.stderr[-2000:])
        pastas = self._pastas_de_trabalho()
        self.assertEqual(len(pastas), 1)
        self.assertEqual(
            self._linhas(proc, "AVISO:"),
            [f"AVISO: não foi possível remover {pastas[0]}; remova à mão."],
        )
        self._sem_traceback(proc)

    def test_stderr_quebrado_nao_muda_o_exit_nem_levanta(self) -> None:
        """Nem o aviso nem a mensagem de falha podem derrubar a CLI."""
        proc = self._cli_com_falhas(
            ("invariante", "rmtree_nao_remove", "stderr_quebrado"), *PEQUENO
        )

        self.assertEqual(proc.stdout, "")
        self.assertEqual(self._status(), "exit=1")
        self.assertEqual(len(self._pastas_de_trabalho()), 1)

    def test_stderr_quebrado_no_sucesso_continua_0_com_o_relatorio(self) -> None:
        proc = self._cli_com_falhas(("rmtree_nao_remove", "stderr_quebrado"), *PEQUENO)

        self.assertTrue(proc.stdout.startswith("# Resultados do spike"))
        self.assertEqual(self._status(), "exit=0")
        self.assertEqual(len(self._pastas_de_trabalho()), 1)


# Roda `spike.py` como `__main__` depois de trocar chamadas do sistema para
# simular a falha no instante certo. Argumentos: script, simulações separadas por
# vírgula, arquivo de status e os argumentos da CLI. Tipos de simulação:
#   invariante        `medir.exigir` levanta `FalhaDeInvariante("invariante simulada")`
#   medicao           `dados.gravar_csv` levanta `OSError` (erro de medição)
#   mkdtemp           `tempfile.mkdtemp("sift-spike-")` levanta `OSError`
#   rmtree_nao_remove `shutil.rmtree` da pasta `sift-spike-*` não remove nada
#   rmtree_erro       `shutil.rmtree` da pasta `sift-spike-*` levanta `OSError`
#   stderr_quebrado   toda escrita (`write`) em `sys.stderr` levanta `OSError`
#   relatorio_nao_codifica  o Markdown tem um surrogate isolado: não vira UTF-8
# O arquivo de status recebe `exit=<código>` ou `traceback=<Tipo>`.
_ENVOLTORIO = r"""
import os, runpy, shutil, sys, tempfile
script, especificacao, status = sys.argv[1:4]
sys.argv = [script, *sys.argv[4:]]
sys.path.insert(0, os.path.dirname(script))
simula = {item for item in especificacao.split(",") if item}
real_rmtree, real_mkdtemp = shutil.rmtree, tempfile.mkdtemp

def injetado(tipo):
    print(f"INJETADO {tipo}", file=sys.__stderr__)

def do_spike(path):
    return os.path.basename(str(path)).startswith("sift-spike-")

def falso_rmtree(path, *args, **kw):
    if do_spike(path) and "rmtree_nao_remove" in simula:
        injetado("rmtree_nao_remove")
        return None
    if do_spike(path) and "rmtree_erro" in simula:
        injetado("rmtree_erro")
        raise OSError(5, "erro simulado no rmtree", str(path))
    return real_rmtree(path, *args, **kw)

def falso_mkdtemp(*args, **kw):
    if "mkdtemp" in simula and kw.get("prefix") == "sift-spike-":
        injetado("mkdtemp")
        raise OSError(28, "erro simulado ao criar a pasta")
    return real_mkdtemp(*args, **kw)

class Quebrado:
    def write(self, texto):
        raise OSError(5, "erro simulado no stderr")
    def flush(self):
        pass  # o multiprocessing descarrega o stderr antes do fork

shutil.rmtree, tempfile.mkdtemp = falso_rmtree, falso_mkdtemp
if "invariante" in simula:
    import medir
    def falsa_exigir(*args, **kw):
        injetado("invariante")
        raise medir.FalhaDeInvariante("invariante simulada")
    medir.exigir = falsa_exigir
if "medicao" in simula:
    import dados
    def falso_gravar_csv(*args, **kw):
        injetado("medicao")
        raise OSError(5, "erro simulado de medição")
    dados.gravar_csv = falso_gravar_csv
if "relatorio_nao_codifica" in simula:
    import relatorio
    relatorio.markdown = lambda resultado: "relat\udcf3rio"
if "stderr_quebrado" in simula:
    sys.stderr = Quebrado()

resultado, codigo = None, 0
try:
    runpy.run_path(script, run_name="__main__")
except SystemExit as saida:
    resultado = f"exit={saida.code}"
    codigo = saida.code
except BaseException as erro:
    resultado = f"traceback={type(erro).__name__}"
    raise
finally:
    sys.stderr = sys.__stderr__
    with open(status, "w", encoding="utf-8") as arquivo:
        arquivo.write(resultado or "exit=None")
sys.exit(codigo)
"""


class TesteRestoreSnapshots(unittest.TestCase):
    """Regressão: restore com item ausente passava sem divergência."""

    TEXTOS = [texto_snapshot(150, i, duplicatas=5) for i in range(30)]

    def setUp(self) -> None:
        self.base = Path(tempfile.mkdtemp(prefix="teste-snap-"))
        self.addCleanup(shutil.rmtree, self.base, True)

    def test_restore_completo_passa(self) -> None:
        resultado = snaps.medir(self.base, self.TEXTOS, 1)
        self.assertEqual(resultado["documentos"], 30)

    def _copia_que_perde(self, sql: str) -> object:
        original = shutil.copyfile

        def copiar(
            origem: object, destino: object, *args: object, **kw: object
        ) -> object:
            retorno = original(origem, destino, *args, **kw)  # type: ignore[arg-type]
            if Path(str(destino)).name.startswith("snap-blob-restaurado"):
                con = sqlite3.connect(str(destino))
                con.execute(sql)
                con.commit()
                con.close()
            return retorno

        return copiar

    def test_restore_s1_sem_um_blob_falha(self) -> None:
        perder = self._copia_que_perde(
            "DELETE FROM snapshot_conteudo WHERE id = (SELECT min(id) FROM snapshot_conteudo)"
        )
        with (
            mock.patch.object(shutil, "copyfile", perder),
            self.assertRaisesRegex(FalhaDeInvariante, "restore incompleto"),
        ):
            snaps.medir(self.base, self.TEXTOS, 1)

    def test_restore_s1_sem_uma_referencia_falha(self) -> None:
        perder = self._copia_que_perde(
            "DELETE FROM snapshot WHERE fonte_id = (SELECT min(fonte_id) FROM snapshot)"
        )
        with (
            mock.patch.object(shutil, "copyfile", perder),
            self.assertRaisesRegex(FalhaDeInvariante, "restore incompleto"),
        ):
            snaps.medir(self.base, self.TEXTOS, 1)

    def test_restore_s2_sem_um_arquivo_falha(self) -> None:
        original = shutil.copytree

        def copiar_perdendo(
            origem: object, destino: object, *args: object, **kw: object
        ) -> object:
            retorno = original(origem, destino, *args, **kw)  # type: ignore[arg-type]
            if Path(str(destino)).name.startswith("snap-arquivos-restaurado"):
                next(Path(str(destino)).rglob("*.md.gz")).unlink()
            return retorno

        with (
            mock.patch.object(shutil, "copytree", copiar_perdendo),
            self.assertRaisesRegex(FalhaDeInvariante, "restore incompleto"),
        ):
            snaps.medir(self.base, self.TEXTOS, 1)

    def test_restore_s2_com_referencia_para_outro_arquivo_falha(self) -> None:
        original = shutil.copytree

        def copiar_trocando(
            origem: object, destino: object, *args: object, **kw: object
        ) -> object:
            retorno = original(origem, destino, *args, **kw)  # type: ignore[arg-type]
            if Path(str(destino)).name.startswith("snap-arquivos-restaurado"):
                con = sqlite3.connect(Path(str(destino)) / "snapshots.sqlite")
                fonte, sha = con.execute(
                    "SELECT fonte_id, sha256 FROM snapshot ORDER BY fonte_id LIMIT 1"
                ).fetchone()
                (outro,) = con.execute(
                    "SELECT caminho FROM snapshot WHERE sha256 <> ? LIMIT 1", (sha,)
                ).fetchone()
                con.execute(
                    "UPDATE snapshot SET caminho = ? WHERE fonte_id = ?", (outro, fonte)
                )
                con.commit()
                con.close()
            return retorno

        with (
            mock.patch.object(shutil, "copytree", copiar_trocando),
            self.assertRaisesRegex(FalhaDeInvariante, "restore incompleto"),
        ):
            snaps.medir(self.base, self.TEXTOS, 1)


class TesteVersoesParquet(unittest.TestCase):
    """Regressão: publicações concorrentes reaproveitavam versões."""

    def setUp(self) -> None:
        self.base = Path(tempfile.mkdtemp(prefix="teste-parquet-"))
        self.addCleanup(shutil.rmtree, self.base, True)
        registros = list(estabelecimentos(400, 150))
        self.csv = self.base / "entrada.csv"
        gravar_csv(registros, self.csv)
        self.raiz = self.base / "catalogo"
        self.params = [(r.uf, r.cnae_principal) for r in registros[:5]]

    def _versoes(self) -> list[str]:
        return sorted(p.name for p in (self.raiz / "versoes").iterdir())

    def test_mesma_entrada_e_no_op(self) -> None:
        primeira = ddb.publicar(self.csv, self.raiz)
        segunda = ddb.publicar(self.csv, self.raiz)
        self.assertTrue(primeira["gravou"])
        self.assertFalse(segunda["gravou"])
        self.assertEqual(len(self._versoes()), 1)

    def test_dois_ensaios_concorrentes_nao_repetem_versao(self) -> None:
        ddb.publicar(self.csv, self.raiz)
        publicadas = 1
        for leitores in (1, 2):
            r = rodar(
                ddb.escritor_parquet,
                (str(self.csv), str(self.raiz)),
                ddb.leitor_parquet,
                (str(self.raiz), self.params),
                leitores,
                1.5,
            )
            self.assertEqual(r["erros_leitura"], 0)
            self.assertGreater(r["escritor"]["commits"], 0)
            publicadas += r["escritor"]["commits"]
        # Cada publicação grava uma versão nova; nenhuma é reaproveitada.
        self.assertEqual(len(self._versoes()), publicadas)

    def _ler(self) -> dict:
        inicio = threading.Event()
        inicio.set()
        fila: queue.Queue = queue.Queue()
        ddb.leitor_parquet(str(self.raiz), self.params, inicio, 0.3, fila)
        return fila.get_nowait()[1]

    def test_leitor_nao_retorna_dados_de_versao_incompleta(self) -> None:
        boa = ddb.publicar(self.csv, self.raiz)["versao"]
        origem = self.raiz / "versoes" / boa
        casos = (
            "sem manifesto",
            "manifesto ilegivel",
            "manifesto sem lista",
            "hash divergente",
            "arquivo nao listado",
            "arquivo listado ausente",
        )
        for caso in casos:
            with self.subTest(caso):
                nome = f"000002-{caso.replace(' ', '-')}"
                ruim = self.raiz / "versoes" / nome
                shutil.copytree(origem, ruim)
                manifesto = ruim / "MANIFESTO.json"
                parquet = next(ruim.rglob("*.parquet"))
                if caso == "sem manifesto":
                    manifesto.unlink()
                elif caso == "manifesto ilegivel":
                    manifesto.write_text("{", encoding="utf-8")
                elif caso == "manifesto sem lista":
                    manifesto.write_text("{}", encoding="utf-8")
                elif caso == "hash divergente":
                    parquet.write_bytes(parquet.read_bytes() + b"x")
                elif caso == "arquivo nao listado":
                    shutil.copyfile(parquet, parquet.with_name("extra.parquet"))
                else:
                    parquet.unlink()
                trocar_atomico(self.raiz / "ATUAL", nome)

                r = self._ler()

                self.assertEqual(r["consultas"], 0)
                self.assertGreater(r["erros"], 0)

    def test_leitor_nao_usa_manifesto_alterado_depois_da_validacao(self) -> None:
        versao = ddb.publicar(self.csv, self.raiz)["versao"]
        pasta = self.raiz / "versoes" / versao
        manifesto = pasta / "MANIFESTO.json"
        original = manifesto.read_text(encoding="utf-8")
        validada = sorted(str(pasta / n) for n in json.loads(original)["arquivos"])
        fora = self.base / "fora.parquet"
        shutil.copyfile(next(pasta.rglob("*.parquet")), fora)
        conectar = ddb.duckdb.connect

        for caso in ("arquivo retirado", "arquivo de fora incluido"):
            with self.subTest(caso):
                manifesto.write_text(original, encoding="utf-8")
                usadas: list[list[str]] = []
                real = conectar()

                class Espia:
                    """Altera o manifesto logo depois da primeira consulta."""

                    def execute(self, sql: str, params: list) -> object:
                        usadas.append(sorted(params[0]))  # noqa: B023
                        cursor = real.execute(sql, params)  # noqa: B023
                        if len(usadas) == 1:  # noqa: B023
                            alterado = json.loads(original)
                            if caso == "arquivo retirado":  # noqa: B023
                                alterado["arquivos"].popitem()
                            else:
                                alterado["arquivos"][str(fora)] = "0" * 64
                            manifesto.write_text(json.dumps(alterado), encoding="utf-8")
                        return cursor

                    def close(self) -> None:
                        real.close()  # noqa: B023

                with mock.patch.object(ddb.duckdb, "connect", return_value=Espia()):
                    r = self._ler()

                self.assertGreater(len(usadas), 0)
                divergentes = [u for u in usadas if u != validada]
                self.assertEqual(len(divergentes), 0, divergentes[:1])
                self.assertGreater(r["erros"], 0)

    def test_checagem_interna_recusa_versao_repetida(self) -> None:
        ddb.exigir_versoes_unicas(["000001-aa", "000002-aa", "000003-bb"])
        with self.assertRaises(FalhaDeInvariante):
            ddb.exigir_versoes_unicas(["000001-aa", "000002-aa", "000002-aa"])
        with self.assertRaises(FalhaDeInvariante):
            ddb.exigir_versoes_unicas(["000002-aa", "000001-aa"])


if __name__ == "__main__":
    unittest.main()
