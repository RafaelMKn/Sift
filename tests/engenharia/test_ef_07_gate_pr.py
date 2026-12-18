import json
import os
import re
import shutil
import subprocess  # noqa: S404 — executa a CLI versionada com um gh falso.
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures" / "ef_07"
SCRIPT = ROOT / "scripts" / "checar-pr.py"


@pytest.fixture
def checar(tmp_path):
    gh = tmp_path / "gh"
    shutil.copyfile(FIXTURES / "gh", gh)
    gh.chmod(0o700)
    entrada = tmp_path / "pr.json"

    def executar(*, body=None, branch=None, author=None, estado="OPEN", via_gh=False):
        pr = json.loads((FIXTURES / "pr-ok.json").read_text(encoding="utf-8"))
        if body is not None:
            pr["body"] = body
        if branch is not None:
            pr["headRefName"] = branch
        if author is not None:
            pr["author"] = author
        entrada.write_text(json.dumps(pr), encoding="utf-8")
        return subprocess.run(  # noqa: S603 — executáveis controlados pelo teste.
            [
                sys.executable,
                str(SCRIPT),
                *(["9"] if via_gh else ["--json", str(entrada)]),
            ],
            cwd=ROOT,
            env={
                **os.environ,
                "GH": str(gh),
                "ESTADO_ISSUE": estado,
                "PR_FIXTURE": str(entrada),
            },
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )

    return executar


@pytest.fixture
def corpo_ok():
    return json.loads((FIXTURES / "pr-ok.json").read_text(encoding="utf-8"))["body"]


def test_aceita_pr_com_issue_aberta(checar):
    resultado = checar()
    assert resultado.returncode == 0, resultado.stderr
    assert "#53" in resultado.stdout


@pytest.mark.parametrize(
    "fechamento",
    ["", "Refs #53", "Closes #", "<!--\nCloses #53\n-->", "```md\nCloses #53\n```"],
)
def test_exige_fechamento_local_no_corpo(checar, corpo_ok, fechamento):
    resultado = checar(body=corpo_ok.replace("Closes #53", fechamento))
    assert resultado.returncode == 1
    assert "Closes #N" in resultado.stderr


@pytest.mark.parametrize(
    ("estado", "mensagem"),
    [("CLOSED", "precisa estar aberta"), ("erro", "consultar gh issue")],
)
def test_rejeita_issue_fechada_ou_nao_confirmada(checar, estado, mensagem):
    resultado = checar(estado=estado)
    assert resultado.returncode == 1
    assert mensagem in resultado.stderr


@pytest.mark.parametrize(
    "branch", ["doit/sift-issue-53", "doit/sift-issue-53-gate", "docs/53-atualiza-gate"]
)
def test_aceita_branch_da_issue(checar, branch):
    resultado = checar(branch=branch)
    assert resultado.returncode == 0, resultado.stderr


@pytest.mark.parametrize(
    "branch",
    ["doit/sift-p0-ef-task-07", "feat/53-", "feat/54-gate", "doit/sift-issue-530"],
)
def test_rejeita_branch_fora_do_padrao_ou_de_outra_issue(checar, branch):
    resultado = checar(branch=branch)
    assert resultado.returncode == 1
    assert "branch" in resultado.stderr


@pytest.mark.parametrize(
    "secao",
    [
        "",
        "## Evidência\n\n<!-- Comando: pytest; Resultado: 12 passed -->\n\n",
        "## Evidência\n\nComando: pytest\nResultado:  \n\n",
        "## Evidência\n\nComando: \nResultado: 12 passed\n\n",
        "## Evidência\n\nComando: pytest\n\n## Riscos\nResultado: 12 passed\n\n",
    ],
)
def test_exige_comando_e_resultado_na_secao_de_evidencia(checar, corpo_ok, secao):
    body = re.sub(r"## Evidência\n.*?(?=## Revisão)", secao, corpo_ok, flags=re.DOTALL)
    resultado = checar(body=body)
    assert resultado.returncode == 1
    assert "Evidência" in resultado.stderr


@pytest.mark.parametrize(
    ("revisao", "mensagem"),
    [
        ("", "Revisão independente:"),
        ("Revisão independente: Modelo B — ", "Revisão independente:"),
        ("Revisão independente: Modelo A — aprovado", "diferente"),
        ("Revisão independente: modelo   a — aprovado", "diferente"),
        ("Revisão independente: @Autor-exemplo — aprovado", "diferente"),
    ],
)
def test_exige_revisor_distinto_e_veredito(checar, corpo_ok, revisao, mensagem):
    resultado = checar(
        body=corpo_ok.replace("Revisão independente: Modelo B — aprovado", revisao)
    )
    assert resultado.returncode == 1
    assert mensagem in resultado.stderr


REVISAO_OK = "Revisão independente: Modelo B — aprovado"
ZWSP = chr(0x200B)  # espaço de largura zero: invisível no texto do PR


@pytest.mark.parametrize(
    "revisao",
    [
        # Formato usado nos pareceres do QA: veredito do laudo.
        "Revisão independente: QA (modelo-b) — APROVADO PARA MERGE",
        "Revisão independente: QA — BLOQUEADO (2 achados médios a corrigir)",
        "Revisão independente: QA — REPROVADO",
        # Marcador só aparece no meio do veredito: não é pendência.
        "Revisão independente: Modelo B — aprovado, sem pendências",
        "Revisão independente: Modelo B — aprovado; nada aguardando",
        "Revisão independente: Todorov — aprovado",
        "Revisão independente: Modelo B — aprovado após TODO resolvido",
    ],
)
def test_aceita_revisao_com_revisor_e_veredito_reais(checar, corpo_ok, revisao):
    resultado = checar(body=corpo_ok.replace(REVISAO_OK, revisao))
    assert resultado.returncode == 0, resultado.stderr


@pytest.mark.parametrize(
    "revisao",
    [
        # Caso do defeito: o PR aberto pelo autor com a linha pendente.
        "Revisão independente: pendente — aguardando QA",
        # Maiúsculas, acentos, espaços e caracteres invisíveis.
        "Revisão independente: Pendente — aguardando QA",
        "Revisão independente: PENDENTE — AGUARDANDO QA",
        "Revisão independente:    pendente    —    aguardando QA   ",
        f"Revisão independente: pen{ZWSP}dente — aguardando QA",
        "Revisão independente: ＰＥＮＤＥＮＴＥ — aguardando QA",
        "Revisão independente: Pendência — aguardando QA",
        "Revisão independente: pendente (QA) — aguardando QA",
        "Revisão independente: pendente: QA — aguardando laudo",
        "Revisão independente: *pendente* — aguardando QA",
        # Revisor real, veredito de pendência.
        "Revisão independente: QA — pendente",
        "Revisão independente: QA — Pendente de laudo",
        "Revisão independente: QA — aguardando QA",
        "Revisão independente: QA — Aguardando parecer",
        "Revisão independente: QA — AGUARDANDO",
        "Revisão independente: QA — pendência: laudo",
        "Revisão independente: QA — pending",
        "Revisão independente: QA — awaiting review",
        "Revisão independente: QA — TODO",
        "Revisão independente: QA — todo: revisar",
        "Revisão independente: QA — TBD",
        "Revisão independente: QA — a definir",
        "Revisão independente: QA — A Preencher",
        "Revisão independente: QA — n/a",
        "Revisão independente: QA — ...",
        "Revisão independente: QA — -",
        # Placeholders do template.
        "Revisão independente: <modelo/pessoa> — <veredito>",
        "Revisão independente: Modelo B — <veredito>",
        "Revisão independente: <modelo/pessoa> — aprovado",
        # Nome é marcador.
        "Revisão independente: TODO — aprovado",
        "Revisão independente: TBD — aprovado",
        "Revisão independente: aguardando — aprovado",
        "Revisão independente: a definir — aprovado",
    ],
)
def test_rejeita_revisao_pendente_ou_placeholder(checar, corpo_ok, revisao):
    resultado = checar(body=corpo_ok.replace(REVISAO_OK, revisao))
    assert resultado.returncode == 1, resultado.stdout
    assert "pendente" in resultado.stderr
    assert "Revisão independente:" in resultado.stderr


@pytest.mark.parametrize(
    "revisao",
    [
        "Revisão independente: pendente - aguardando QA",
        "Revisão independente: pendente—aguardando QA",
        "Revisão independente: pendente — ",
        "Revisão independente:  — ",
        "Revisão independente: pendente",
    ],
)
def test_rejeita_variantes_sem_separador_ou_vazias(checar, corpo_ok, revisao):
    resultado = checar(body=corpo_ok.replace(REVISAO_OK, revisao))
    assert resultado.returncode == 1, resultado.stdout
    assert "Revisão independente:" in resultado.stderr


def test_revisao_pendente_so_dentro_de_comentario_ou_bloco_nao_conta(checar, corpo_ok):
    oculto = (
        "<!-- Revisão independente: Modelo B — aprovado -->\n"
        "```\nRevisão independente: Modelo B — aprovado\n```\n"
    )
    body = corpo_ok.replace(
        REVISAO_OK, oculto + "Revisão independente: pendente — aguardando QA"
    )
    resultado = checar(body=body)
    assert resultado.returncode == 1
    assert "pendente" in resultado.stderr


@pytest.mark.parametrize(
    "revisao",
    [
        # Caso de regressão: pendência declarada no meio da frase.
        "Revisão independente: QA — Revisão pendente",
        "Revisão independente: QA — QA ainda pendente",
        "Revisão independente: QA — laudo aguardando QA",
        "Revisão independente: QA — em revisão",
        "Revisão independente: QA — em análise",
        "Revisão independente: QA — laudo ainda não emitido",
        "Revisão independente: QA — revisado",
        "Revisão independente: QA — OK",
        "Revisão independente: QA — ainda não aprovado",
        "Revisão independente: QA — revisão pendente; aprovado depois",
        # Nome que declara a ausência de revisão.
        "Revisão independente: sem revisão (canário) — NÃO MESCLAR",
        "Revisão independente: QA ainda pendente — APROVADO PARA MERGE",
    ],
)
def test_rejeita_veredito_sem_decisao_ou_com_pendencia_antes_dela(
    checar, corpo_ok, revisao
):
    resultado = checar(body=corpo_ok.replace(REVISAO_OK, revisao))
    assert resultado.returncode == 1, resultado.stdout
    assert "pendente" in resultado.stderr


@pytest.mark.parametrize(
    "veredito",
    [
        # Caso de regressão: ausência de parecer antes de decisão antiga.
        "sem parecer nesta rodada; na rodada 1 foi APROVADO",
        "ainda sem parecer — APROVADO na rodada anterior",
        "aguardando; rodada 1: APROVADO PARA MERGE",
        "em revisão; na rodada 1 foi APROVADO PARA MERGE",
        "em análise, aprovado na rodada anterior",
        "sem revisão nesta rodada, BLOQUEADO antes",
        "sem laudo novo; aprovado no head anterior",
        "Pendente de nova rodada (rodada 1: REPROVADO)",
        # Caso de regressão: qualificador entre "sem" e "parecer".
        "sem novo parecer nesta rodada; na rodada 1 foi APROVADO",
        "sem nenhum parecer, aprovado na rodada anterior",
        "sem qualquer laudo; APROVADO PARA MERGE na rodada 1",
        "ainda sem o parecer do QA (rodada 1: APROVADO)",
        # Caso de regressão: negação longe da decisão.
        "não foi aprovado",
        "não está aprovado, falta o laudo",
        "ainda não foi aprovado pelo QA",
        "nunca foi aprovado nesta rodada",
        "not yet approved",
    ],
)
def test_rejeita_pendencia_antes_de_decisao_de_rodada_anterior(
    checar, corpo_ok, veredito
):
    revisao = f"Revisão independente: QA — {veredito}"
    resultado = checar(body=corpo_ok.replace(REVISAO_OK, revisao))
    assert resultado.returncode == 1, resultado.stdout
    assert "pendente" in resultado.stderr


@pytest.mark.parametrize(
    "nome",
    [
        # Caso de regressão: nome que declara ausência, com decisão válida.
        "sem revisão",
        "n/a",
        "N/A",
        "sem parecer",
        "sem laudo",
        "sem veredito",
        "sem decisão",
        "a definir",
        "a preencher",
        "em revisão",
        "em análise",
        "em andamento",
        "SEM REVISÃO (canário)",
        "n/a (QA)",
        "pendente",
        "aguardando QA",
    ],
)
def test_rejeita_nome_de_revisor_ausente_mesmo_com_decisao_valida(
    checar, corpo_ok, nome
):
    for decisao in ("APROVADO", "APROVADO PARA MERGE", "BLOQUEADO", "REPROVADO"):
        revisao = f"Revisão independente: {nome} — {decisao}"
        resultado = checar(body=corpo_ok.replace(REVISAO_OK, revisao))
        assert resultado.returncode == 1, (revisao, resultado.stdout)
        assert "pendente" in resultado.stderr


@pytest.mark.parametrize(
    "veredito",
    [
        # A primeira decisão vale, mesmo citando outra rodada depois.
        "BLOQUEADO; aprovado na rodada anterior",
        "APROVADO PARA MERGE; rodada 1 estava em revisão e sem parecer",
        "REPROVADO (rodada 1 aprovada, regressão nesta rodada)",
    ],
)
def test_aceita_decisao_atual_antes_de_citar_rodada_anterior(
    checar, corpo_ok, veredito
):
    revisao = f"Revisão independente: QA — {veredito}"
    resultado = checar(body=corpo_ok.replace(REVISAO_OK, revisao))
    assert resultado.returncode == 0, resultado.stderr


@pytest.mark.parametrize(
    "veredito",
    [
        # A decisão é o primeiro elemento; o que vem depois é contexto livre.
        "APROVADO PARA MERGE — contexto livre com sem parecer",
        "APROVADO PARA MERGE — não foi aprovado antes; pendente de nada",
        "aprovado: rodada 1 sem parecer",
        "BLOQUEADO. Antes estava aprovado.",
        "Reprovado (não aprovado na rodada 1)",
        "REPROVADO — aguardando correções",
        "  aprovado   com pendências menores",
        "Bloqueada: rodada 1 foi aprovada",
        "rejected; aprovado antes",
        "blocked — approved before",
    ],
)
def test_aceita_decisao_primeiro_com_contexto_livre(checar, corpo_ok, veredito):
    revisao = f"Revisão independente: QA — {veredito}"
    resultado = checar(body=corpo_ok.replace(REVISAO_OK, revisao))
    assert resultado.returncode == 0, resultado.stderr


@pytest.mark.parametrize(
    "veredito",
    [
        # Qualquer texto, símbolo ou formatação antes da decisão reprova.
        "Revisor: APROVADO",
        "(APROVADO)",
        "**APROVADO**",
        "- aprovado",
        "... aprovado",
        "re-aprovado",
        "aprovadoss",
        "desaprovado",
        "Resultado: BLOQUEADO",
        "decisão: aprovado",
        "parecer aprovado",
        "sim, aprovado",
    ],
)
def test_rejeita_veredito_que_nao_comeca_pela_decisao(checar, corpo_ok, veredito):
    revisao = f"Revisão independente: QA — {veredito}"
    resultado = checar(body=corpo_ok.replace(REVISAO_OK, revisao))
    assert resultado.returncode == 1, resultado.stdout
    assert "pendente" in resultado.stderr


@pytest.mark.parametrize("veredito", ["OK", "LGTM", "NÃO MESCLAR", "ok."])
def test_rejeita_veredito_isolado_sem_decisao(checar, corpo_ok, veredito):
    revisao = f"Revisão independente: QA — {veredito}"
    resultado = checar(body=corpo_ok.replace(REVISAO_OK, revisao))
    assert resultado.returncode == 1, resultado.stdout
    assert "pendente" in resultado.stderr


@pytest.mark.parametrize(
    "revisao",
    [
        # Vereditos no formato esperado.
        "Revisão independente: QA (modelo-b) — APROVADO PARA MERGE "
        "no head da entrega. Laudo: https://example.com/laudo",
        "Revisão independente: QA — BLOQUEADO (2 achados médios; pendências listadas)",
        "Revisão independente: modelo-c — reprovado na rodada 1 com 21 achados, "
        "todos corrigidos",
        "Revisão independente: modelo-d — aprovado: diff lido, nada pendente",
        "Revisão independente: Modelo B — Aprovada com pendências menores registradas",
        "Revisão independente: Modelo B — approved",
        "Revisão independente: Modelo B — REJEITADO",
    ],
)
def test_aceita_decisao_antes_de_citar_pendencias(checar, corpo_ok, revisao):
    resultado = checar(body=corpo_ok.replace(REVISAO_OK, revisao))
    assert resultado.returncode == 0, resultado.stderr


@pytest.mark.parametrize(
    "revisao",
    [
        # Caso de regressão: nomes sem letras latinas.
        "Revisão independente: 李雷 — APROVADO PARA MERGE",
        "Revisão independente: Ольга — BLOQUEADO",
        "Revisão independente: محمد — REPROVADO",
        "Revisão independente: Zoë Ñúñez — aprovado",
        "Revisão independente: 김민준 (QA) — aprovado",
    ],
)
def test_aceita_revisor_com_nome_unicode(checar, corpo_ok, revisao):
    resultado = checar(body=corpo_ok.replace(REVISAO_OK, revisao))
    assert resultado.returncode == 0, resultado.stderr


@pytest.mark.parametrize(
    "nome",
    ["★★★", "✅", "…", "#@!", ZWSP, f"{ZWSP}{ZWSP}", "<李雷>"],
)
def test_rejeita_revisor_so_com_simbolos_invisiveis_ou_placeholder(
    checar, corpo_ok, nome
):
    revisao = f"Revisão independente: {nome} — APROVADO PARA MERGE"
    resultado = checar(body=corpo_ok.replace(REVISAO_OK, revisao))
    assert resultado.returncode == 1, resultado.stdout
    assert "Revisão independente:" in resultado.stderr


def test_exige_autor_declarado(checar, corpo_ok):
    resultado = checar(body=corpo_ok.replace("Autor: Modelo A", "Autor: "))
    assert resultado.returncode == 1
    assert "Autor:" in resultado.stderr


def test_consulta_pr_por_numero(checar):
    resultado = checar(via_gh=True)
    assert resultado.returncode == 0, resultado.stderr
    assert "#53" in resultado.stdout


DEPENDABOT = {"is_bot": True, "login": "app/dependabot"}
CORPO_DEPENDABOT = "Bumps x from 1 to 2."


def test_aceita_pr_do_dependabot_sem_issue_nem_evidencia(checar):
    resultado = checar(
        body=CORPO_DEPENDABOT,
        branch="dependabot/uv/python-bca8d070f5",
        author=DEPENDABOT,
    )
    assert resultado.returncode == 0, resultado.stderr
    assert "isento de issue, evidência e revisão" in resultado.stdout


@pytest.mark.parametrize(
    ("author", "branch"),
    [
        ({"login": "app/dependabot"}, "dependabot/uv/python-bca8d070f5"),
        ({"is_bot": True, "login": "app/renovate"}, "dependabot/uv/python-bca8d070f5"),
        (
            {"is_bot": "true", "login": "app/dependabot"},
            "dependabot/uv/python-bca8d070f5",
        ),
        ({"login": "autor-exemplo"}, "dependabot/uv/python-bca8d070f5"),
        (DEPENDABOT, "feat/sem-issue"),
    ],
)
def test_nao_isenta_pr_fora_da_excecao_dependabot(checar, author, branch):
    resultado = checar(body=CORPO_DEPENDABOT, branch=branch, author=author)
    assert resultado.returncode == 1
    assert "Closes #N" in resultado.stderr


def test_agents_e_um_indice_curto_com_links_locais_validos():
    agents = ROOT / "AGENTS.md"
    texto = agents.read_text(encoding="utf-8")
    assert len(texto.splitlines()) < 120, "AGENTS.md deve ter menos de 120 linhas"

    links_locais = set()
    for destino in re.findall(r"!?\[[^\]\n]+\]\(([^)\s]+)\)", texto):
        link = urlsplit(destino)
        if link.scheme or link.netloc:
            continue
        caminho = unquote(link.path)
        assert not Path(caminho).is_absolute(), f"link deve ser relativo: {destino}"
        assert (agents.parent / caminho).exists(), f"link sem destino: {destino}"
        links_locais.add(caminho)

    engenharia = ROOT / "docs" / "engenharia"
    obrigatorios = [
        "pr.md",
        "runbooks/worktrees.md",
        "testes.md",
        "governanca.md",
        "ci.md",
        "lint.md",
    ]
    obrigatorios.extend(
        nome for nome in ("tipos.md", "contratos.md") if (engenharia / nome).is_file()
    )
    assert {f"docs/engenharia/{nome}" for nome in obrigatorios} <= links_locais
