"""`saida/` sintética do Beta para os testes da migração (#104). Sem rede e sem dado real.

Domínios reservados (RFC 2606), ids e textos inventados. A saída cobre as quatro origens do
plano de migração (lote, consulta avulsa, raiz da coleta pelo pipeline e raiz da coleta direta),
os dois layouts de markdown (`md/<id>.md` e `NNN.md` direto), registros sem rodada, sem
markdown, com markdown ausente ou fora da pasta, dois Leads do mesmo domínio e o mesmo `id` em
origens diferentes.

Contagens previstas (`CONTAGENS_PREVISTAS`), conferidas à mão, lead a lead:

| origem | id | domínio | markdown | rodada | evidências válidas | contatos com Snapshot |
| --- | --- | --- | --- | --- | --- | --- |
| lote A | 1 | loja-a | md/001.md | A | 2 (de 4 no registro) | 2 (registro) |
| lote A | 2 | loja-b | nenhum (sem fonte) | A | 0 | 0 |
| lote A | 3 | loja-a (www) | md/003.md | A | 1 | 2 (extraídos do markdown) |
| lote B | 1 | loja-c | md/001.md | B | 1 | 0 |
| lote B | 2 | loja-g | md/002.md ausente do disco | B | 0 (1 sem Snapshot) | 0 (1 sem Snapshot) |
| consulta | C... | loja-d | md/C....md | B | 0 | 0 |
| raiz | 1 | loja-a | md/001.md | B | 1 | 0 |
| raiz | 2 | loja-e | md/002.md | B | 0 | 1 |
| raiz | 3 | loja-e | 003.md (direto) | sem | 0 | 1 (extraído) |
| raiz | 4 (inteiro) | loja-f | ../fora.md (fora da pasta) | sem | 0 | 0 |
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from publicsuffixlist import PublicSuffixList

from raio_x.arquivos import gravar_json_resultado
from raio_x.lotes import HistoricoLotes
from raio_x.portfolio import Portfolio

RODADA_A = {
    "rodada_id": "rodada-aaaa",
    "iniciada_em": "2026-12-01T10:00:00+00:00",
    "versao_codigo": "0.1.0",
}
RODADA_B = {
    "rodada_id": "rodada-bbbb",
    "iniciada_em": "2026-12-02T10:00:00+00:00",
    "versao_codigo": "0.1.0",
}
COLETADO_EM = "2026-12-01T10:05:00+00:00"
ID_CONSULTA = "C20261201110000ab12"

CONTAGENS_PREVISTAS = {
    "lotes": 2,
    "ofertas": 4,
    "leads": 10,
    "execucoes": 10,
    "registros_legado": 10,
    "recursos": 6,
    "ocorrencias": 9,
    "snapshots": 7,
    "evidencias": 5,
    "observacoes": 6,
}
NAO_MIGRA_PREVISTO = {
    "sem_ocorrencia_sem_fonte": 1,
    "sem_snapshot_markdown_ausente": 1,
    "sem_snapshot_markdown_fora_da_pasta": 1,
    "evidencia_sem_snapshot": 1,
    "evidencia_tipo_invalido": 1,
    "evidencia_fora_do_markdown": 1,
    "contato_sem_snapshot": 1,
}

MD_A1 = (
    "# Loja A\nCamiseta Exemplo por R$ 59,90 com frete grátis.\n"
    "Fale: (11) 91234-5678 ou contato@loja-a.example.com\n"
)
MD_A3 = "# Promoção\nCamiseta Exemplo em promoção.\nLigue (21) 3456-7890 ou escreva loja@loja.example\n"
MD_B1 = "# Loja C\nGarantia de 30 dias em todos os produtos.\n"
MD_CONSULTA = "# Loja D\nCatálogo de produtos de exemplo.\n"
MD_R1 = "# Loja A raiz\nOfertas da semana na loja de exemplo.\n"
MD_R2 = "# Loja E\nAtendimento de segunda a sexta.\n"
MD_R3 = "# Loja E direto\nAtendimento: (41) 3222-1111\n"
MD_FORA = "conteudo fora da pasta que nunca pode ser lido\n"


def evidencia(tipo: str, trecho: str) -> dict[str, str]:
    return {"trecho": trecho, "tipo": tipo}


def _coleta(
    id_: Any, url: str, arquivo: str | None, *, status: str = "ok", rodada=None
) -> dict[str, Any]:
    coleta: dict[str, Any] = {
        "id": id_,
        "url_bruta": url,
        "url_limpa": url,
        "decisao_guardrail": "LIBERADA",
        "guardrail_motivos": "",
        "status_coleta": status,
        "evidencia": {"fonte": url, "arquivo": arquivo} if arquivo else None,
        "tentativas": [{"url": url, "status": 200}],
        "pendencia": ""
        if status == "ok"
        else "Bloqueada pelos guardrails: nunca acessada",
        "coletado_em": COLETADO_EM,
    }
    if rodada is not None:
        coleta["rodada"] = rodada
    return coleta


def registro_verificado(
    id_: str,
    url: str,
    arquivo: str | None,
    *,
    rodada: dict[str, Any] | None,
    evidencias: tuple[dict[str, str], ...] = (),
    contatos: dict[str, Any] | None = None,
    status: str = "ok",
) -> dict[str, Any]:
    """Registro como `pipeline.verificar_registro` o grava: coleta aninhada, verificação e liberação."""
    dimensoes = {
        "comercial": {
            "aprovada": bool(evidencias),
            "motivo": "",
            "evidencias": list(evidencias),
        },
        "cs": {
            "aprovada": bool(evidencias),
            "motivo": "",
            "evidencias": list(evidencias[:1]),
        },
    }
    return {
        "id": id_,
        "url_bruta": url,
        "rodada": {**(rodada or {}), "modelo_verificacao": "modelo-falso"},
        "coleta": _coleta(id_, url, arquivo, status=status),
        "guardrails_crawl": {
            "sinais_erro": [],
            "injecao_detectada": [],
            "cnpjs_invalidos": [],
        },
        "contatos": contatos,
        "verificacao": {
            "tipo_negocio": "ecommerce",
            "identidade": {"e_loja_do_lead": True, "motivo": "", "trechos": []},
            "dimensoes": dimensoes,
        },
        "liberacao": {
            "liberadas": ["comercial"] if evidencias else [],
            "dimensoes": dimensoes,
        },
        "pendencias": []
        if evidencias
        else [{"dimensao": "comercial", "motivo": "sem evidência"}],
        "hil": False,
        "analise": {"tipo_negocio": "ecommerce", "potencial": None},
        "fit": [{"produto": "Oferta Exemplo", "estado": "pontuado", "nota": 7}],
    }


def registro_direto(id_: Any, url: str, arquivo: str) -> dict[str, Any]:
    """Registro da coleta direta (`raio_x.coleta` como programa): plano, sem `rodada`."""
    return {
        "id": id_,
        "url_bruta": url,
        "url_limpa": url,
        "decisao_guardrail": "LIBERADA",
        "guardrail_motivos": "",
        "status_coleta": "ok",
        "evidencia": {"fonte": url, "arquivo": arquivo},
        "tentativas": [{"url": url, "status": 200}],
        "pendencia": "",
        "coletado_em": COLETADO_EM,
    }


def telefones(*numeros: str) -> dict[str, Any]:
    return {
        "telefones": [
            {
                "numero": n,
                "e164": "55" + "".join(c for c in n if c.isdigit()),
                "whatsapp": None,
                "celular": False,
            }
            for n in numeros
        ],
        "emails": [],
    }


def _escrever(pasta: Path, nome: str, texto: str) -> None:
    arquivo = pasta / nome
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    arquivo.write_text(texto, encoding="utf-8")


@dataclass(frozen=True)
class SaidaSintetica:
    pasta: Path
    lote_a: str | None
    lote_b: str | None
    id_consulta: str


def _lote(
    saida: Path, historico: HistoricoLotes, registros: list[dict[str, Any]]
) -> str:
    lote = historico.registrar("planilha.csv", len(registros), 0, "url")
    pasta = saida / lote["pasta"]
    gravar_json_resultado(pasta / "resultado.json", registros)
    (pasta / "entrada.csv").write_bytes(b"id;url\r\n1;https://loja-a.example.com/\r\n")
    return str(lote["lote_id"])


def construir_saida(raiz: Path, *, com_lotes: bool = True) -> SaidaSintetica:
    """Cria `raiz/saida` e devolve o que os testes precisam. `com_lotes=False` omite o histórico."""
    saida = raiz / "saida"
    saida.mkdir()
    _escrever(raiz, "fora.md", MD_FORA)  # existe, mas fica fora da pasta da saída
    Portfolio(saida)  # grava o portfólio-semente (4 ofertas)

    lote_a = lote_b = None
    if com_lotes:
        historico = HistoricoLotes(saida)
        lote_b = _lote(
            saida,
            historico,
            [
                registro_verificado(
                    "1",
                    "https://loja-c.example.com/",
                    "md/001.md",
                    rodada=RODADA_B,
                    evidencias=(evidencia("observado", "Garantia de 30 dias"),),
                    contatos={"telefones": [], "emails": []},
                ),
                registro_verificado(
                    "2",
                    "https://loja-g.example.com/",
                    "md/002.md",
                    rodada=RODADA_B,
                    evidencias=(evidencia("observado", "Entrega em todo o Brasil"),),
                    contatos=telefones("(31) 98888-7777"),
                ),
            ],
        )
        _escrever(saida / f"lotes/{lote_b}", "md/001.md", MD_B1)  # o 002.md não existe
        lote_a = _lote(
            saida,
            historico,
            [
                registro_verificado(
                    "1",
                    "https://loja-a.example.com/",
                    "md/001.md",
                    rodada=RODADA_A,
                    evidencias=(
                        evidencia("observado", "R$ 59,90"),
                        evidencia("estimado", "frete grátis"),
                        evidencia("observado", "texto que nao existe na pagina"),
                        evidencia("inferido", "frete rapido demais"),
                    ),
                    contatos={
                        "telefones": telefones("(11) 91234-5678")["telefones"],
                        "emails": [
                            {
                                "email": "contato@loja-a.example.com",
                                "mailto": "mailto:contato@loja-a.example.com",
                            }
                        ],
                    },
                ),
                registro_verificado(
                    "2",
                    "https://loja-b.example.com/",
                    None,
                    rodada=RODADA_A,
                    status="nao_acessada",
                ),
                registro_verificado(
                    "3",
                    "https://www.loja-a.example.com/promo",
                    "md/003.md",
                    rodada=RODADA_A,
                    evidencias=(evidencia("observado", "Camiseta Exemplo"),),
                ),
            ],
        )
        _escrever(saida / f"lotes/{lote_a}", "md/001.md", MD_A1)
        _escrever(saida / f"lotes/{lote_a}", "md/003.md", MD_A3)
        historico.concluir(lote_b)
        historico.concluir(lote_a)  # o ativo é o A

    pasta_consulta = saida / "consultas" / ID_CONSULTA
    gravar_json_resultado(
        pasta_consulta / "resultado.json",
        [
            registro_verificado(
                ID_CONSULTA,
                "https://loja-d.example.com/",
                f"md/{ID_CONSULTA}.md",
                rodada=RODADA_B,
            )
        ],
    )
    _escrever(pasta_consulta, f"md/{ID_CONSULTA}.md", MD_CONSULTA)

    gravar_json_resultado(
        saida / "resultado.json",
        [
            registro_verificado(
                "1",
                "https://loja-a.example.com/",
                "md/001.md",
                rodada=RODADA_B,
                evidencias=(evidencia("observado", "Ofertas da semana"),),
            ),
            registro_verificado(
                "2",
                "https://loja-e.example.com/",
                "md/002.md",
                rodada=RODADA_B,
                contatos={
                    "telefones": [],
                    "emails": [
                        {
                            "email": "vendas@loja-e.example.com",
                            "mailto": "mailto:vendas@loja-e.example.com",
                        }
                    ],
                },
            ),
            registro_direto("3", "https://loja-e.example.com/", "003.md"),
            registro_direto(4, "https://loja-f.example.com/", "../fora.md"),
        ],
    )
    _escrever(saida, "md/001.md", MD_R1)
    _escrever(saida, "md/002.md", MD_R2)
    _escrever(saida, "003.md", MD_R3)
    return SaidaSintetica(saida, lote_a, lote_b, ID_CONSULTA)


def sufixos_da_saida_sintetica() -> PublicSuffixList:
    """Lista de sufixos públicos só dos testes: `example.com` entra como sufixo privado.

    A regra de domínio da ADR 0010 usa o domínio registrável; sem isto, `loja-a.example.com` e
    `loja-b.example.com` seriam o mesmo recurso (`example.com`). Como numa hospedagem
    compartilhada, cada loja da saída sintética é um cliente distinto do mesmo sufixo.
    """
    return PublicSuffixList(
        [
            "// ===BEGIN ICANN DOMAINS===",
            "com",
            "org",
            "// ===END ICANN DOMAINS===",
            "// ===BEGIN PRIVATE DOMAINS===",
            "example.com",
            "// ===END PRIVATE DOMAINS===",
        ],
        accept_unknown=False,
    )


def escrever_json(caminho: Path, dados: Any) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
