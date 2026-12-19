"""Formata o resultado do spike de armazenamento (#10) em Markdown (só números medidos)."""

from __future__ import annotations

from typing import Any

SEM_MEDIDA = "não medido"


def _ms(r: dict[str, Any] | None) -> str:
    if not r:
        return SEM_MEDIDA
    return f"{r['p50_ms']:,.1f} / {r['p95_ms']:,.1f} (n={r['n']})".replace(",", " ")


def _mb(n: int | None) -> str:
    return SEM_MEDIDA if n is None else f"{n / 1_048_576:,.1f} MiB".replace(",", " ")


def _n(valor: int) -> str:
    return f"{valor:,}".replace(",", ".")


def _ram(texto: str) -> str:
    partes = texto.split()
    if len(partes) == 2 and partes[1] == "kB" and partes[0].isdigit():
        return f"{int(partes[0]) / 1_048_576:.1f} GiB"
    return texto


def _linha(*celulas: str) -> str:
    return "| " + " | ".join(celulas) + " |"


def markdown(r: dict[str, Any]) -> str:
    partes = [
        "# Resultados do spike de armazenamento (#10)",
        "",
        "Gerado por `experiments/armazenamento/spike.py`. Tempos em milissegundos, "
        "`p50 / p95 (n=repetições)`, percentil nearest-rank. Nenhum número é estimado.",
        "",
        f"Comando: `{r['comando']}`",
        "",
        *_ambiente(r),
        *_principal(r),
        *_concorrencia(r),
        *_snapshots(r["snapshots"]),
        f"Duração total do spike: {r['duracao_total_s']} s.",
        "",
    ]
    return "\n".join(partes)


def _ambiente(r: dict[str, Any]) -> list[str]:
    a, d = r["ambiente"], r["dados"]
    return [
        "## Ambiente e dados",
        "",
        f"- Máquina: {a['cpu']}, {a['cpus_logicas']} CPUs lógicas, {_ram(a['memoria_total'])} de RAM, "
        f"sistema de arquivos `{a['sistema_de_arquivos']}`; {a['sistema']}.",
        f"- Versões: Python {a['python']}, SQLite {a['sqlite']}, DuckDB {a['duckdb']} "
        f"(threads={a['duckdb_threads']}).",
        f"- Dados sintéticos: {_n(d['estabelecimentos'])} estabelecimentos de {_n(d['empresas'])} empresas, "
        f"semente {d['semente']}; CSV de staging com {_mb(d['bytes_csv'])}; "
        f"SHA-256 `{d['sha256_csv']}`, idêntico em duas gerações.",
        "- As três opções devolveram as mesmas linhas para todas as consultas e o mesmo checksum do conteúdo.",
        f"- Carga do host (load average 1/5/15 min) no início e no fim: {_carga(r, 'inicio')} → {_carga(r, 'fim')}. "
        "O load average inclui os processos do próprio spike (até 5 no ensaio de concorrência).",
        f"- CPU usada por outros processos durante as medições: {_externa(r)}. "
        "É a CPU ocupada do host (`/proc/stat`, com `steal`) menos a do spike e de seus filhos.",
        "",
    ]


def _externa(r: dict[str, Any]) -> str:
    c = r["cpu_externa"]
    total = c["total"]
    blocos = ", ".join(
        f"{rotulo} {c[chave]['fracao_externa']:.1%}"
        for chave, rotulo in (
            ("apos_sqlite", "SQLite"),
            ("apos_duckdb", "DuckDB"),
            ("apos_parquet", "Parquet"),
            ("fim", "snapshots"),
        )
    )
    return (
        f"{total['cpu_externa_s']} s em {total['parede_s']} s de parede, "
        f"{total['fracao_externa']:.1%} da capacidade; por bloco: {blocos}"
    )


def _carga(r: dict[str, Any], momento: str) -> str:
    return " / ".join(f"{x:.2f}" for x in r["carga_do_host"][momento])


def _principal(r: dict[str, Any]) -> list[str]:
    s, d, p = r["sqlite"], r["duckdb"], r["parquet"]
    linhas = [
        "## Catálogo e transacional",
        "",
        _linha(
            "Medida",
            "SQLite (WAL)",
            "DuckDB (arquivo)",
            "Parquet por UF + DuckDB em memória",
        ),
        _linha("---", "---", "---", "---"),
        _linha(
            f"Escrita do catálogo ({_n(r['dados']['estabelecimentos'])} estabelecimentos), ms",
            _ms(s["escrita_catalogo"]) + " — empresa + estabelecimento + 2 índices",
            _ms(d["escrita_catalogo"]) + " — CSV → tabela",
            _ms(p["escrita_catalogo"])
            + " — CSV → Parquet zstd + validação + manifesto",
        ),
        _linha(
            f"Escrita transacional (+{_n(s['contagens']['observacao_campo'])} observações), ms",
            _ms(s["escrita_transacional"]),
            SEM_MEDIDA,
            SEM_MEDIDA,
        ),
    ]
    for nome, rotulo in (
        ("uf_cnae_ativas", "Consulta UF + CNAE + ativas (até 200 linhas)"),
        ("municipio_cnae", "Consulta município + CNAE (contagem)"),
        ("uf_agrupado_cnae", "Consulta UF agrupada por CNAE"),
    ):
        linhas.append(
            _linha(
                rotulo + ", ms",
                _ms(s["consultas"][nome]),
                _ms(d["consultas"][nome]),
                _ms(p["consultas"][nome]),
            )
        )
    linhas += [
        _linha(
            "Consulta UF + CNAE + ativas sem `ANALYZE`, ms",
            _ms(s["consultas_sem_analyze"]["uf_cnae_ativas"])
            + f" — `ANALYZE` levou {s['analyze_ms']:.1f} ms",
            "não se aplica",
            "não se aplica",
        ),
        _linha(
            "Reimportação da mesma entrada, ms",
            _ms(s["reimportacao"]["tempos_ms"])
            + f" — upsert; linhas alteradas: {_unicos(s['reimportacao']['linhas_alteradas'])}",
            _ms(d["reimportacao"]["tempos_ms"])
            + " — CREATE OR REPLACE; conteúdo igual",
            _ms(p["reimportacao"]["tempos_ms"])
            + " — hash da entrada; nenhum arquivo regravado",
        ),
        _linha(
            "Disco",
            f"{_mb(s['disco_catalogo_bytes'])} só catálogo; {_mb(s['disco_bytes'])} com observações",
            f"{_mb(d['disco_bytes'])}; após {len_n(d)} reimportações: {_mb(d['reimportacao']['tamanho_depois_bytes'])}",
            f"{_mb(p['disco_bytes'])} em {p['arquivos_parquet']} arquivos (1 versão)",
        ),
        _linha(
            "Backup, ms",
            _ms(s["backup_restore"]["backup_online_ms"])
            + " — API online; `VACUUM INTO`: "
            + _ms(s["backup_restore"]["vacuum_into_ms"]),
            _ms(d["backup_restore"]["backup_ms"])
            + " — CHECKPOINT + cópia (sem escritor)",
            _ms(p["backup_restore"]["backup_ms"]) + " — cópia da versão imutável",
        ),
        _linha(
            "Restore verificado (cópia + verificação), ms",
            _ms(s["backup_restore"]["restore_verificado_ms"])
            + " — integrity_check + contagens + checksum",
            _ms(d["backup_restore"]["restore_verificado_ms"])
            + " — contagem + checksum",
            _ms(p["backup_restore"]["restore_verificado_ms"])
            + " — manifesto SHA-256 + contagem + checksum",
        ),
        _linha(
            "Restore: só a cópia / só a verificação (p50), ms",
            _divisao(s["backup_restore"]),
            _divisao(d["backup_restore"]),
            _divisao(p["backup_restore"]),
        ),
        _linha(
            "Publicação inválida (CNPJ duplicado)",
            "não medido (o CSV duplicado só foi entregue a C); "
            "o upsert da importação aceita a linha e sobrescreve o registro",
            SEM_MEDIDA,
            "recusada; `ATUAL` preservado; staging limpo: "
            + ("sim" if p["falha_e_rollback"]["staging_limpo"] else "não")
            + f"; rollback por ponteiro {p['falha_e_rollback']['rollback_ponteiro_ms']:.2f} ms",
        ),
        "",
        "Restore verificado: o mesmo escopo de cronômetro nas três opções, a cópia do backup "
        "para o destino mais a verificação completa (todas as linhas contadas e com checksum; "
        "integridade estrutural quando o formato oferece). O checksum é a mesma função nas três.",
        "",
    ]
    return linhas


def _divisao(b: dict[str, Any]) -> str:
    return (
        f"{b['restore_copia_ms']['p50_ms']:,.1f} / "
        f"{b['restore_verificacao_ms']['p50_ms']:,.1f}".replace(",", " ")
    )


def len_n(d: dict[str, Any]) -> int:
    return int(d["reimportacao"]["tempos_ms"]["n"])


def _unicos(valores: list[int]) -> str:
    return ", ".join(str(v) for v in sorted(set(valores)))


def _concorrencia(r: dict[str, Any]) -> list[str]:
    linhas = [
        "## Concorrência: 1 escritor e N leitores (processos separados)",
        "",
        f"Cada ensaio dura {r['sqlite']['concorrencia'][next(iter(r['sqlite']['concorrencia']))]['duracao_s']} s. "
        "Leitores repetem a consulta UF + CNAE + ativas.",
        "",
        _linha(
            "Opção",
            "N",
            "Leitura p50 / p95 ms",
            "Consultas/s",
            "Erros de leitura",
            "Escritor",
        ),
        _linha("---", "---", "---", "---", "---", "---"),
    ]
    for opcao, rotulo, escritor in (
        ("sqlite", "SQLite WAL", "lotes de 100 observações"),
        (
            "duckdb",
            "DuckDB arquivo (somente leitura)",
            "sem escritor: o arquivo trava entre processos",
        ),
        ("parquet", "Parquet versionado", "cada publicação grava uma versão nova"),
    ):
        for n, c in r[opcao]["concorrencia"].items():
            linhas.append(
                _linha(
                    rotulo,
                    str(n),
                    _ms(c["latencia_leitura"]),
                    str(c["consultas_por_s"]),
                    str(c["erros_leitura"]),
                    _escritor(c, escritor),
                )
            )
    trava = r["duckdb"]["trava_entre_processos"]
    p = r["parquet"]
    lidas = ", ".join(
        f"N={n}: {c['versoes_distintas_lidas']} versões distintas lidas, "
        f"{c['leituras_de_versao_incompleta']} leituras de versão incompleta"
        for n, c in p["concorrencia"].items()
    )
    linhas += [
        "",
        f"Parquet: {p['versoes_publicadas']} versões publicadas no bloco, todas novas, sem repetição "
        f"e em sequência crescente (checagem interna); {lidas}.",
        "",
        f"DuckDB com um processo escritor aberto: leitor somente leitura em outro processo → "
        f"`{trava['leitor_com_escritor_aberto']}` ({trava['mensagem']}).",
        "",
    ]
    return linhas


def _escritor(c: dict[str, Any], descricao: str) -> str:
    e = c.get("escritor")
    if not e:
        return descricao
    if "latencia_gravacao" in e:
        return (
            f"{descricao}: {e['commits']} publicações ({e['commits_por_s']}/s), "
            f"total p50/p95 {_ms(e['latencia_commit'])}; gravação nova {_ms(e['latencia_gravacao'])}; "
            f"troca de ponteiro {_ms(e['latencia_ponteiro'])}; falhas {e['ocupado']}"
        )
    return (
        f"{descricao}: {e['commits']} commits ({e['commits_por_s']}/s), "
        f"commit p50/p95 {_ms(e['latencia_commit'])}, ocupado/falhas {e['ocupado']}"
    )


def _snapshots(s: dict[str, Any]) -> list[str]:
    b, a = s["blob_sqlite"], s["arquivos_versionados"]
    return [
        "## Snapshots de páginas",
        "",
        f"{_n(s['documentos'])} documentos Markdown sintéticos, {_n(s['conteudos_unicos'])} conteúdos únicos, "
        f"{_mb(s['bytes_texto_total'])} de texto.",
        "",
        _linha(
            "Medida",
            "BLOB zlib no SQLite",
            "Arquivos .md.gz por SHA-256 + referência no SQLite",
        ),
        _linha("---", "---", "---"),
        _linha("Escrita, ms", _ms(b["escrita_ms"]), _ms(a["escrita_ms"])),
        _linha(
            "Reimportação (0 conteúdos novos), ms",
            _ms(b["reimportacao_ms"]),
            _ms(a["reimportacao_ms"]),
        ),
        _linha(
            "Disco",
            _mb(b["disco_bytes"]),
            f"{_mb(a['disco_bytes'])} em {a['arquivos']} arquivos",
        ),
        _linha("Backup, ms", _ms(b["backup_ms"]), _ms(a["backup_ms"])),
        _linha(
            "Restore verificado (cópia + verificação), ms",
            _ms(b["restore_verificado_ms"]),
            _ms(a["restore_verificado_ms"]),
        ),
        _linha(
            "Restore: só a cópia / só a verificação (p50), ms", _divisao(b), _divisao(a)
        ),
        "",
        "Verificação do restore de snapshots: contagem e conjunto de SHA-256 iguais aos do original, "
        "rehash de cada conteúdo, referências com a mesma contagem e checksum, nenhuma referência "
        "sem conteúdo e, nos arquivos, cada referência apontando para o conteúdo do próprio SHA-256.",
        "",
    ]
