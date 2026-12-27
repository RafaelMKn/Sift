import pytest


def test_filtra_status_com_a_semantica_da_fila():
    from raio_x.exportar import FILTROS, filtrar_lojas
    from raio_x.web.dados import montar_loja

    lojas = [
        montar_loja(
            {"id": "9", "status_coleta": "duplicada", "pendencia": "URL repetida"}
        ),
        montar_loja({"id": "5", "liberacao": {"liberadas": ["cs"]}, "hil": True}),
        montar_loja({"id": "1", "liberacao": {"liberadas": ["cs"]}}),
        montar_loja({"id": "4", "status_coleta": "nao_acessada"}),
        montar_loja({"id": "2", "status_coleta": "aguardando_revisao"}),
        montar_loja({"id": "3", "status_coleta": "ok"}),
    ]
    esperados = {
        "todas": ["9", "5", "1", "4", "2", "3"],
        "liberadas": ["5", "1"],
        "aguardando_verificacao": ["3"],
        "revisao_humana": ["2"],
        "falhou": ["4"],
        "duplicada": ["9"],
        "com_alerta": ["9"],
    }
    assert tuple(esperados) == FILTROS
    for filtro, ids in esperados.items():
        assert [loja["id"] for loja in filtrar_lojas(lojas, filtro)] == ids


def test_combina_status_busca_segmento_e_porte_sem_reordenar():
    from raio_x.exportar import PORTES, filtrar_lojas
    from raio_x.web.dados import montar_loja

    def lead(
        id_,
        *,
        bruta=None,
        final=None,
        segmento: str | None = "  STRAẞE  ",
        porte="medio",
        liberada=True,
    ):
        return montar_loja(
            {
                "id": id_,
                "url_bruta": bruta,
                "tentativas": [{"url_final": final}],
                "analise": {"segmento_porte": {"segmento": segmento, "porte": porte}},
                "liberacao": {"liberadas": ["cs"]} if liberada else None,
            }
        )

    lojas = [
        lead("alvo-9"),
        lead("8", bruta="https://exemplo.test/alvo"),
        lead("7", final="https://alvo.test"),
        lead("alvo-6", segmento=None),
        lead("alvo-5", segmento="Outra área"),
        lead("alvo-4", porte="pequeno"),
        lead("alvo-3", liberada=False),
        lead("2"),
    ]
    assert PORTES == ("micro", "pequeno", "medio", "grande")
    encontrados = filtrar_lojas(lojas, "liberadas", "  ALVO  ", " strasse ", " medio ")
    assert [loja["id"] for loja in encontrados] == ["alvo-9", "8", "7"]
    assert filtrar_lojas(lojas, q="  ", segmento="  ", porte="  ") == lojas
    assert filtrar_lojas(lojas, q="strasse") == []
    assert filtrar_lojas(lojas, q="none") == []

    # A UI também procura no domínio, mesmo quando ele não aparece nas duas URLs exportadas.
    loja = montar_loja({"id": "1", "url_limpa": "https://www.dominio.test"})
    assert filtrar_lojas([loja], q=" DOMINIO ") == [loja]
    assert filtrar_lojas([lead("straße")], q="strasse") == []


def test_rejeita_filtros_invalidos_mesmo_com_fila_vazia():
    from raio_x.exportar import FiltroInvalido, filtrar_lojas

    assert issubclass(FiltroInvalido, ValueError)
    for parametros in (
        {"filtro": "liberada"},
        {"filtro": "Todas"},
        {"filtro": ""},
        {"porte": "Médio"},
        {"porte": "MEDIO"},
    ):
        with pytest.raises(FiltroInvalido):
            filtrar_lojas([], **parametros)


@pytest.mark.parametrize("sinal", ["=", "+", "-", "@"])
@pytest.mark.parametrize("antes", ["", " ", "\n", "\r\n", "  \n ", "\t"])
def test_sanitiza_sinal_mesmo_depois_de_espaco_ou_quebra_de_linha(antes, sinal):
    from raio_x.exportar import sanitizar

    valor = f"{antes}{sinal}texto"
    assert sanitizar(valor) == "'" + valor


def test_sanitiza_apenas_os_prefixos_previstos():
    from raio_x.exportar import sanitizar

    for valor in ("\ttexto", "\rtexto", "+5511912345678"):
        assert sanitizar(valor) == "'" + valor
    for valor in ("", "0", "São Paulo", "a=b", " texto", "'=texto", "\ntexto"):
        assert sanitizar(valor) == valor


def test_linha_mapeia_as_16_colunas_sanitiza_e_mantem_empates_de_fit():
    from raio_x.exportar import COLUNAS, linha_csv
    from raio_x.web.dados import montar_loja

    loja = montar_loja(
        {
            "id": "@lead-7",
            "coleta": {
                "url_bruta": "https://origem.test",
                "evidencia": {"fonte": "https://www.exemplo.test/contato"},
            },
            "hil": True,
            "liberacao": {"liberadas": ["risco", "comercial"]},
            "verificacao": {
                "dimensoes": {
                    "risco": {"aprovada": True},
                    "cs": {"aprovada": False},
                    "comercial": {"aprovada": True},
                }
            },
            "analise": {
                "tipo_negocio": "clinica",
                "potencial": {"nota": 0},
                "segmento_porte": {"segmento": "=Saúde", "porte": "pequeno"},
            },
            "contatos": {
                "telefones": [
                    {
                        "numero": "+5511912345678",
                        "e164": "5511912345678",
                        "whatsapp": "https://wa.me/5511912345678",
                        "celular": True,
                    },
                    {
                        "numero": "0800 123 4567",
                        "e164": "08001234567",
                        "whatsapp": None,
                        "celular": False,
                    },
                ],
                "emails": [
                    {"email": "sac@exemplo.test", "mailto": "mailto:sac@exemplo.test"},
                    {"email": "oi@exemplo.test", "mailto": "mailto:oi@exemplo.test"},
                ],
            },
            "fit": [
                {"produto": "Excluído", "estado": "revisao", "nota": 10},
                {"produto": "-Zeta", "estado": "pontuado", "nota": 7},
                {"produto": "Menor", "estado": "pontuado", "nota": 3},
                {"produto": "Alfa", "estado": "pontuado", "nota": 7},
                {"produto": "Sem dados", "estado": "sem_dados", "nota": None},
            ],
            "pendencias": [
                {"dimensao": "suporte", "motivo": "Sem canal"},
                {"dimensao": "cs", "motivo": "Sem evidência"},
            ],
        }
    )
    esperada = {
        "id": "'@lead-7",
        "dominio": "exemplo.test",
        "url_bruta": "https://origem.test",
        "url_final": "https://www.exemplo.test/contato",
        "status": "parcial",
        "tipo_negocio": "clinica",
        "potencial": "0",
        "segmento": "'=Saúde",
        "porte": "pequeno",
        "dimensoes_liberadas": "comercial | risco",
        "telefones": "'+5511912345678 | 0800 123 4567",
        "whatsapps": "5511912345678",
        "emails": "sac@exemplo.test | oi@exemplo.test",
        "top_fit": "'-Zeta (7) | Alfa (7)",
        "pendencias": "suporte: Sem canal | cs: Sem evidência",
        "motivo_status": "2 de 4 dimensões liberadas",
    }
    assert tuple(esperada) == COLUNAS
    assert linha_csv(loja) == esperada


def test_serializa_csv_da_fila_com_bom_ponto_e_virgula_e_escape():
    import csv
    import io

    from raio_x.exportar import filtrar_lojas, gerar_csv
    from raio_x.web.dados import montar_fila

    pendencia = 'Revisão; "sem contato"\nConferir amanhã'
    fila = montar_fila(
        [
            {
                "id": "1",
                "status_coleta": "nao_acessada",
                "pendencia": pendencia,
                "fit": [{"produto": "Nota zero", "estado": "pontuado", "nota": 0}],
            },
            {
                "id": "9",
                "liberacao": {"liberadas": ["comercial"]},
                "pendencia": "Atenção",
            },
            {"id": "2", "status_coleta": "ok"},
        ]
    )
    cabecalho = (
        "\ufeffid;dominio;url_bruta;url_final;status;tipo_negocio;potencial;segmento;porte;"
        "dimensoes_liberadas;telefones;whatsapps;emails;top_fit;pendencias;motivo_status\r\n"
    )
    assert gerar_csv([]) == cabecalho

    texto = gerar_csv(filtrar_lojas(fila, filtro="com_alerta"))
    assert texto.startswith(cabecalho)
    assert texto.endswith('"Revisão; ""sem contato""\nConferir amanhã"\r\n')
    assert texto.count("\r\n") == 3
    linhas = list(
        csv.DictReader(
            io.StringIO(texto.removeprefix("\ufeff"), newline=""), delimiter=";"
        )
    )
    assert [linha["id"] for linha in linhas] == ["9", "1"]
    assert linhas[1]["motivo_status"] == pendencia
    for coluna in (
        "dominio",
        "url_bruta",
        "url_final",
        "tipo_negocio",
        "potencial",
        "segmento",
        "porte",
        "dimensoes_liberadas",
        "telefones",
        "whatsapps",
        "emails",
        "top_fit",
        "pendencias",
    ):
        assert linhas[1][coluna] == ""
    assert linhas[0]["top_fit"] == ""
