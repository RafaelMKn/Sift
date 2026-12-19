"""`sift backup` e `sift restaurar` para `saida/` (EF.15): ida e volta idêntica."""

import hashlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile

import pytest
from test_pipeline import VerificadorFalso, coletar_um

from raio_x import cli, db
from raio_x.lotes import HistoricoLotes
from raio_x.pipeline import verificar_pasta
from raio_x.portfolio import Portfolio
from raio_x.provedores_ia import ConfigIA
from raio_x.web.dados import ler_resultado, montar_fila, montar_loja


def _arvore(raiz):
    """{caminho relativo: sha256 do conteúdo, ou None para diretório}."""
    out = {}
    for pasta, dirs, arquivos in os.walk(raiz):
        for d in dirs:
            out[os.path.relpath(os.path.join(pasta, d), raiz) + "/"] = None
        for a in arquivos:
            p = os.path.join(pasta, a)
            with open(p, "rb") as f:
                out[os.path.relpath(p, raiz)] = hashlib.sha256(f.read()).hexdigest()
    return out


@pytest.fixture
def saida(tmp_path):
    saida = coletar_um(tmp_path, id_=7)
    verificar_pasta(saida, VerificadorFalso())
    ConfigIA(saida).atualizar(provedor_ativo="openai")
    Portfolio(saida).criar("Oferta própria", "Descrição ç", "critério 3", "critério 7")
    historico = HistoricoLotes(saida)
    historico.registrar("leads.csv", 2, 0, "url")
    (saida / "lotes" / "vazio").mkdir()
    (saida / "binario.bin").write_bytes(bytes(range(256)) * 10)
    return saida


def _arquivo_gerado(destino):
    gerados = list(destino.glob("*.tar.gz"))
    assert len(gerados) == 1, gerados
    return gerados[0]


def test_backup_apagar_restaurar_preserva_leituras_e_hashes(saida, tmp_path, capsys):
    antes = _arvore(saida)
    fila_antes = montar_fila(ler_resultado(saida))
    config_antes = ConfigIA(saida).ler()
    ofertas_antes = Portfolio(saida).listar()
    lotes_antes = HistoricoLotes(saida).listar()
    destino = tmp_path / "backups"

    assert cli.main(["backup", str(saida), str(destino)]) == 0
    arquivo = _arquivo_gerado(destino)
    assert str(arquivo) in capsys.readouterr().out
    assert _arvore(saida) == antes  # backup não altera a origem

    import shutil

    shutil.rmtree(saida)
    assert not saida.exists()
    assert cli.main(["restaurar", str(arquivo), str(saida)]) == 0

    assert _arvore(saida) == antes
    assert montar_fila(ler_resultado(saida)) == fila_antes
    assert montar_loja(ler_resultado(saida)[0], saida)["id"] == "7"
    assert ConfigIA(saida).ler() == config_antes
    assert Portfolio(saida).listar() == ofertas_antes
    assert HistoricoLotes(saida).listar() == lotes_antes
    assert (saida / "lotes" / "vazio").is_dir()
    # #5: os arquivos restaurados mantêm o envelope de versão de esquema.
    for rel, versao in (
        ("resultado.json", 2),
        ("workspace/config_ia.json", 2),
        ("workspace/portfolio.json", 1),
    ):
        restaurado = json.loads((saida / rel).read_text(encoding="utf-8"))
        assert restaurado["versao_esquema"] == versao, rel


def test_destino_com_sufixo_tar_gz_e_o_proprio_arquivo(saida, tmp_path):
    arquivo = tmp_path / "meu-backup.tar.gz"

    assert cli.main(["backup", str(saida), str(arquivo)]) == 0

    assert tarfile.is_tarfile(arquivo)


def test_restaurar_sobre_saida_nao_vazia_exige_substituir_e_guarda_a_anterior(
    saida, tmp_path, capsys
):
    destino = tmp_path / "b"
    cli.main(["backup", str(saida), str(destino)])
    arquivo = _arquivo_gerado(destino)
    original = _arvore(saida)
    (saida / "novo.txt").write_text("posterior ao backup", encoding="utf-8")
    capsys.readouterr()

    assert cli.main(["restaurar", str(arquivo), str(saida)]) == 1
    assert "--substituir" in capsys.readouterr().err
    assert (saida / "novo.txt").exists()  # nada foi tocado

    assert cli.main(["restaurar", str(arquivo), str(saida), "--substituir"]) == 0
    assert _arvore(saida) == original
    guardadas = list(saida.parent.glob(f"{saida.name}.anterior-*"))
    assert len(guardadas) == 1
    assert (guardadas[0] / "novo.txt").read_text(
        encoding="utf-8"
    ) == "posterior ao backup"


def _reempacotar(origem, destino, alterar):
    """Copia o tar aplicando `alterar(nome, dados) -> dados | None` a cada membro."""
    with tarfile.open(origem) as entrada, tarfile.open(destino, "w:gz") as saida:
        for membro in entrada.getmembers():
            dados = entrada.extractfile(membro).read() if membro.isfile() else None
            if membro.isfile():
                dados = alterar(membro.name, dados)
                if dados is None:
                    continue
                membro.size = len(dados)
                saida.addfile(membro, io.BytesIO(dados))
            else:
                saida.addfile(membro)


def test_arquivo_adulterado_e_recusado_sem_tocar_o_destino(saida, tmp_path, capsys):
    cli.main(["backup", str(saida), str(tmp_path / "b")])
    arquivo = _arquivo_gerado(tmp_path / "b")
    adulterado = tmp_path / "adulterado.tar.gz"
    _reempacotar(
        arquivo,
        adulterado,
        lambda nome, dados: dados + b"x" if nome.endswith("resultado.json") else dados,
    )
    alvo = tmp_path / "restaurada"
    capsys.readouterr()

    assert cli.main(["restaurar", str(adulterado), str(alvo)]) == 1

    assert "resultado.json" in capsys.readouterr().err
    assert not alvo.exists()
    assert not [
        p for p in tmp_path.iterdir() if "restaurad" in p.name
    ]  # sem preparo sobrando


def test_arquivo_sem_manifesto_ou_que_nao_e_tar_e_recusado(tmp_path, capsys):
    lixo = tmp_path / "lixo.tar.gz"
    lixo.write_bytes(b"nao e um tar")
    assert cli.main(["restaurar", str(lixo), str(tmp_path / "x")]) == 1

    sem_manifesto = tmp_path / "sem.tar.gz"
    with tarfile.open(sem_manifesto, "w:gz") as t:
        info = tarfile.TarInfo("dados/a.txt")
        info.size = 1
        t.addfile(info, io.BytesIO(b"a"))
    assert cli.main(["restaurar", str(sem_manifesto), str(tmp_path / "x")]) == 1
    assert not (tmp_path / "x").exists()
    assert "MANIFESTO" in capsys.readouterr().err


def test_membro_fora_da_pasta_e_recusado(saida, tmp_path):
    cli.main(["backup", str(saida), str(tmp_path / "b")])
    arquivo = _arquivo_gerado(tmp_path / "b")
    malicioso = tmp_path / "malicioso.tar.gz"
    with tarfile.open(arquivo) as entrada, tarfile.open(malicioso, "w:gz") as saida_tar:
        for membro in entrada.getmembers():
            saida_tar.addfile(
                membro, entrada.extractfile(membro) if membro.isfile() else None
            )
        fuga = tarfile.TarInfo("dados/../../fuga.txt")
        fuga.size = 1
        saida_tar.addfile(fuga, io.BytesIO(b"x"))

    assert cli.main(["restaurar", str(malicioso), str(tmp_path / "alvo")]) == 1

    assert not (tmp_path / "fuga.txt").exists()
    assert not (tmp_path / "alvo").exists()


def test_backup_recusa_destino_dentro_da_saida_e_saida_inexistente(saida, tmp_path):
    assert cli.main(["backup", str(saida), str(saida / "backups")]) == 1
    assert cli.main(["backup", str(tmp_path / "nao-existe"), str(tmp_path / "b")]) == 1
    assert not (saida / "backups").exists()


def test_backup_recusa_link_simbolico(saida, tmp_path, capsys):
    (saida / "atalho").symlink_to(saida / "resultado.json")

    assert cli.main(["backup", str(saida), str(tmp_path / "b")]) == 1

    assert "atalho" in capsys.readouterr().err
    assert list((tmp_path / "b").glob("*")) == []  # nada parcial fica no destino


def test_backup_ignora_temporarios_da_escrita_atomica(saida, tmp_path):
    (saida / "workspace").mkdir(exist_ok=True)
    (
        saida / "workspace" / ".config_ia.json.0123456789abcdef0123456789abcdef.tmp"
    ).write_text("meio", encoding="utf-8")
    cli.main(["backup", str(saida), str(tmp_path / "b")])
    arquivo = _arquivo_gerado(tmp_path / "b")

    with tarfile.open(arquivo) as t:
        assert not [n for n in t.getnames() if n.endswith(".tmp")]
        manifesto = json.load(t.extractfile("MANIFESTO.json"))
    assert manifesto["versao_backup"] == 1
    assert "resultado.json" in manifesto["arquivos"]


@pytest.mark.skipif(os.name == "nt", reason="modo POSIX")
def test_backup_e_restore_preservam_permissoes_com_umask_022(tmp_path):
    origem = tmp_path / "origem"
    destino = tmp_path / "restaurada"
    arquivo = tmp_path / "backup.tar.gz"
    modos = {
        ".": 0o700,
        "privada": 0o700,
        "privada/dados.txt": 0o600,
        "leitura.txt": 0o400,
    }
    (origem / "privada").mkdir(parents=True)
    (origem / "privada/dados.txt").write_text("dados", encoding="utf-8")
    (origem / "leitura.txt").write_text("registro", encoding="utf-8")
    for nome, modo in modos.items():
        (origem / nome).chmod(modo)

    anterior = os.umask(0o022)
    try:
        assert cli.main(["backup", str(origem), str(arquivo)]) == 0
        assert cli.main(["restaurar", str(arquivo), str(destino)]) == 0
    finally:
        os.umask(anterior)
    assert {
        nome: stat.S_IMODE((destino / nome).stat().st_mode) for nome in modos
    } == modos


@pytest.mark.skipif(os.name == "nt", reason="modo POSIX")
def test_issue_61_backup_e_restore_descartam_bits_especiais_por_seguranca(tmp_path):
    """O tar não pode restaurar setuid/setgid; só as permissões ordinárias voltam."""
    origem = tmp_path / "origem"
    destino = tmp_path / "restaurada"
    arquivo = tmp_path / "backup.tar.gz"
    modos = {"pasta": 0o2750, "pasta/dados.txt": 0o4750, "compartilhada": 0o1750}
    (origem / "pasta").mkdir(parents=True)
    (origem / "pasta/dados.txt").write_text("dados", encoding="utf-8")
    (origem / "compartilhada").mkdir()
    for nome, modo in modos.items():
        (origem / nome).chmod(modo)
        assert stat.S_IMODE((origem / nome).stat().st_mode) == modo

    assert cli.main(["backup", str(origem), str(arquivo)]) == 0
    assert cli.main(["restaurar", str(arquivo), str(destino)]) == 0

    for nome in modos:
        assert stat.S_IMODE((destino / nome).stat().st_mode) == 0o750, nome


def test_backup_interrompido_nao_altera_destino_anterior(tmp_path, monkeypatch, capsys):
    origem = tmp_path / "origem"
    origem.mkdir()
    (origem / "dados.txt").write_text("dados", encoding="utf-8")
    backup = tmp_path / "backup.tar.gz"
    assert cli.main(["backup", str(origem), str(backup)]) == 0
    antes = backup.read_bytes()

    def falhar(_origem, _destino):
        raise OSError("canário de interrupção")

    monkeypatch.setattr(os, "replace", falhar)
    assert cli.main(["backup", str(origem), str(backup)]) == 1
    assert "o destino não foi alterado" in capsys.readouterr().err
    assert backup.read_bytes() == antes
    assert not list(tmp_path.glob("*.parcial"))


def test_restore_recusa_arquivo_ausente_ou_destino_que_nao_e_diretorio(
    tmp_path, capsys
):
    origem = tmp_path / "origem"
    origem.mkdir()
    destino = tmp_path / "destino"
    arquivo = tmp_path / "backup.tar.gz"
    assert cli.main(["restaurar", str(arquivo), str(destino)]) == 1
    assert "Arquivo de backup inexistente" in capsys.readouterr().err
    assert not destino.exists()
    assert cli.main(["backup", str(origem), str(arquivo)]) == 0
    destino.write_text("preservar", encoding="utf-8")
    assert cli.main(["restaurar", str(arquivo), str(destino)]) == 1
    assert "O destino existe e não é uma pasta" in capsys.readouterr().err
    assert destino.read_text(encoding="utf-8") == "preservar"


# ---------------------------------------------------------------- issue #106
# O tar para no marcador de fim de arquivo e nunca lê o rodapé do gzip (CRC32 e tamanho,
# 8 bytes). Sem uma leitura completa antes da extração, um backup truncado ou corrompido
# no rodapé voltava como restauração bem-sucedida, ao contrário de `gzip -t`.


def _backup_sintetico(tmp_path):
    origem = tmp_path / "origem"
    (origem / "lotes" / "vazio").mkdir(parents=True)
    (origem / "resultado.json").write_text('{"dados": []}', encoding="utf-8")
    (origem / "binario.bin").write_bytes(bytes(range(256)) * 40)
    arquivo = tmp_path / "bom.tar.gz"
    assert cli.main(["backup", str(origem), str(arquivo)]) == 0
    return arquivo


def _trocar_bytes(dados, inicio, fim):
    meio = bytes(b ^ 0xFF for b in dados[inicio:fim])
    return dados[:inicio] + meio + dados[fim:]


_ALTERACOES_GZIP = {
    "sem_o_ultimo_byte": lambda d: d[:-1],
    "sem_2_bytes": lambda d: d[:-2],
    "sem_o_tamanho_so_o_crc_no_rodape": lambda d: d[:-4],
    "sem_5_bytes_crc_pela_metade": lambda d: d[:-5],
    "sem_o_rodape_inteiro": lambda d: d[:-8],
    "sem_o_rodape_e_1_byte_dos_dados": lambda d: d[:-9],
    "cortado_no_meio_do_fluxo": lambda d: d[: len(d) // 2],
    "so_o_cabecalho_gzip": lambda d: d[:10],
    "crc_alterado": lambda d: _trocar_bytes(d, -8, -4),
    "tamanho_do_rodape_alterado": lambda d: _trocar_bytes(d, -4, len(d)),
}
_NAO_GZIP = {
    "arquivo_vazio": b"",
    "um_byte": b"\x1f",
    "texto_nao_gzip": b"isto nao e um backup",
}


def _instantaneo(raiz):
    return sorted(
        (str(p.relative_to(raiz)), p.read_bytes() if p.is_file() else None)
        for p in raiz.rglob("*")
    )


def _destino_populado(tmp_path):
    destino = tmp_path / "destino" / "saida"
    (destino / "pasta").mkdir(parents=True)
    (destino / "pasta" / "a.txt").write_text("conteudo atual", encoding="utf-8")
    (destino / "b.txt").write_text("outro", encoding="utf-8")
    return destino


def test_issue_106_backup_integro_continua_restaurando(tmp_path):
    arquivo = _backup_sintetico(tmp_path)
    destino = tmp_path / "restaurada"

    assert cli.main(["restaurar", str(arquivo), str(destino)]) == 0

    assert (destino / "binario.bin").read_bytes() == bytes(range(256)) * 40
    assert (destino / "lotes" / "vazio").is_dir()


@pytest.mark.parametrize("nome", sorted(_ALTERACOES_GZIP))
def test_issue_106_rodape_gzip_invalido_e_recusado_sem_tocar_o_destino(
    nome, tmp_path, capsys
):
    bom = _backup_sintetico(tmp_path).read_bytes()
    ruim = tmp_path / "ruim.tar.gz"
    ruim.write_bytes(_ALTERACOES_GZIP[nome](bom))
    destino = _destino_populado(tmp_path)
    antes = _instantaneo(tmp_path / "destino")
    capsys.readouterr()

    assert cli.main(["restaurar", str(ruim), str(destino), "--substituir"]) == 1

    erro = capsys.readouterr().err
    assert "Restauração recusada: Backup ilegível ou corrompido" in erro
    assert _instantaneo(tmp_path / "destino") == antes  # nenhuma pasta nova ao lado


@pytest.mark.parametrize("nome", sorted(_NAO_GZIP))
def test_issue_106_entrada_que_nao_e_gzip_e_recusada_sem_tocar_o_destino(
    nome, tmp_path, capsys
):
    ruim = tmp_path / "ruim.tar.gz"
    ruim.write_bytes(_NAO_GZIP[nome])
    destino = _destino_populado(tmp_path)
    antes = _instantaneo(tmp_path / "destino")
    capsys.readouterr()

    assert cli.main(["restaurar", str(ruim), str(destino), "--substituir"]) == 1

    assert "Restauração recusada: Backup ilegível" in capsys.readouterr().err
    assert _instantaneo(tmp_path / "destino") == antes


def test_issue_106_recusa_chega_antes_de_criar_qualquer_pasta(tmp_path):
    bom = _backup_sintetico(tmp_path).read_bytes()
    ruim = tmp_path / "ruim.tar.gz"
    ruim.write_bytes(bom[:-8])
    destino = tmp_path / "novo" / "ainda" / "saida"

    with pytest.raises(db.ErroBackup, match="gzip"):
        db.restaurar_backup(ruim, destino)

    assert not (tmp_path / "novo").exists()  # nem a pasta-mãe do destino


def test_issue_106_cli_real_recusa_rodape_truncado_com_o_motivo(tmp_path):
    bom = _backup_sintetico(tmp_path).read_bytes()
    ruim = tmp_path / "ruim.tar.gz"
    ruim.write_bytes(bom[:-8])
    destino = tmp_path / "restaurada"

    res = subprocess.run(  # noqa: S603 — interpretador do próprio teste, sem shell.
        [sys.executable, "-m", "raio_x", "restaurar", str(ruim), str(destino)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert res.returncode == 1
    assert "Restauração recusada: Backup ilegível ou corrompido" in res.stderr
    assert "gzip" in res.stderr
    assert not destino.exists()


def _backup_de(tmp_path, nome, texto):
    origem = tmp_path / f"origem-{nome}"
    origem.mkdir()
    (origem / "resultado.json").write_text(texto, encoding="utf-8")
    arquivo = tmp_path / f"{nome}.tar.gz"
    assert cli.main(["backup", str(origem), str(arquivo)]) == 0
    return arquivo


@pytest.mark.parametrize("truncar", [False, True], ids=["outro_backup", "truncado"])
def test_issue_106_backup_trocado_depois_da_validacao_restaura_o_validado(
    truncar, tmp_path, monkeypatch
):
    """A mesma abertura valida e extrai: trocar o nome depois não muda o que chega."""
    alvo = tmp_path / "alvo.tar.gz"
    shutil.copy(_backup_de(tmp_path, "validado", "versao validada"), alvo)
    troca = _backup_de(tmp_path, "troca", "versao trocada").read_bytes()
    reserva = tmp_path / "reserva.tar.gz"
    conteudo_da_troca = troca[:-8] if truncar else troca
    reserva.write_bytes(conteudo_da_troca)
    validar = db._conferir_gzip
    chamadas = []

    def validar_e_trocar(fonte):
        validar(fonte)
        chamadas.append(fonte)
        os.replace(reserva, alvo)  # publicação atômica sobre o mesmo nome

    monkeypatch.setattr(db, "_conferir_gzip", validar_e_trocar)
    destino = tmp_path / "restaurada"

    assert db.restaurar_backup(alvo, destino) == destino

    assert len(chamadas) == 1
    assert alvo.read_bytes() == conteudo_da_troca  # a troca aconteceu
    texto = (destino / "resultado.json").read_text(encoding="utf-8")
    assert texto == "versao validada"


def test_issue_106_backup_que_nao_abre_e_recusado_sem_criar_pastas(
    tmp_path, monkeypatch, capsys
):
    arquivo = _backup_de(tmp_path, "sem-leitura", "x")
    abrir = type(arquivo).open

    def negar(self, *args, **kwargs):
        if self == arquivo:
            raise PermissionError(13, "Permission denied")
        return abrir(self, *args, **kwargs)

    monkeypatch.setattr(type(arquivo), "open", negar)
    destino = tmp_path / "novo" / "saida"
    capsys.readouterr()

    assert cli.main(["restaurar", str(arquivo), str(destino)]) == 1

    assert "Restauração recusada: Backup ilegível ou corrompido" in (
        capsys.readouterr().err
    )
    assert not (tmp_path / "novo").exists()
