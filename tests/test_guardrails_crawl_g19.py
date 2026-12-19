"""Regressões de G19 com conteúdo legítimo e páginas de erro, sem rede."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from raio_x.guardrails_crawl import analisar_conteudo, montar_lead, validar_saida_agente
from raio_x.pipeline import verificar_registro


LOJA = (
    "# 404 Store\n![Erro 404](https://example.com/404.png)\n"
    + "Produto modelo 404 por R$ 404,00. " * 100
)


class G19Test(unittest.TestCase):
    def test_404_em_produtos_precos_e_imagens_nao_bloqueia(self):
        sinais, _ = analisar_conteudo(LOJA)
        self.assertEqual(sinais["sinais_erro"], [])

    def test_titulo_de_erro_bloqueia_mesmo_com_catalogo(self):
        sinais, _ = analisar_conteudo("# Página não encontrada\n" + LOJA)
        self.assertTrue(sinais["sinais_erro"])

    def test_erro_no_topo_de_pagina_curta_bloqueia(self):
        sinais, _ = analisar_conteudo("# Loja\nAccess denied")
        self.assertTrue(sinais["sinais_erro"])

    def test_frase_no_topo_com_conteudo_vira_aviso(self):
        sinais, _ = analisar_conteudo(
            "# Ajuda da loja\nComo resolver erro 404\n" + LOJA
        )
        self.assertEqual(sinais["sinais_erro"], [])
        self.assertTrue(sinais["avisos_erro"])

    def test_status_http_de_erro_bloqueia_conteudo_longo(self):
        sinais, _ = analisar_conteudo(LOJA, status_http=503)
        self.assertEqual(sinais["sinais_erro"], ["status HTTP 503"])

    def test_montar_lead_aplica_status_http(self):
        lead = dict(
            lead_id="1",
            url_bruta="example.com.br",
            url_limpa="https://example.com.br/",
            dominio="example.com.br",
            decisao="APROVADA",
            motivos="",
            ajustes="",
        )
        resultado = montar_lead(lead, "001-loja.md", LOJA, status_http=404)
        self.assertEqual(resultado["decisao_final"], "HITL")
        self.assertNotIn("pacote_agente", resultado)

    def test_pipeline_chama_verificador_so_para_pagina_valida(self):
        with TemporaryDirectory() as pasta:
            caminho = Path(pasta)
            arquivo = caminho / "loja.md"
            registro = dict(
                id="1",
                url_bruta="example.com.br",
                url_limpa="https://example.com.br/",
                status_coleta="ok",
                evidencia={"arquivo": "loja.md"},
            )
            chamadas = []

            def verificar(entrada):
                chamadas.append(entrada)
                return {
                    "dimensoes": {
                        d: {"aprovada": False, "motivo": "pendente"}
                        for d in ("comercial", "cs", "suporte", "risco")
                    }
                }

            arquivo.write_text(LOJA, encoding="utf-8")
            verificar_registro(registro, caminho, verificar)
            self.assertEqual(len(chamadas), 1)
            arquivo.write_text("# Página não encontrada\n" + LOJA, encoding="utf-8")
            resultado = verificar_registro(registro, caminho, verificar)
            self.assertEqual(len(chamadas), 1)
            self.assertTrue(resultado["hil"])
            self.assertFalse(resultado["liberacao"]["chamar_ia"])


class G22SaidaAgenteTest(unittest.TestCase):
    PAGINA = (
        "# Clínica Saúde Plena\n"
        "Agende sua avaliação odontológica e médica sem burocracia.\n"
        "3 unidades em São Paulo e corpo clínico com 18 especialistas.\n"
        "Agendamento online e confirmação pelo WhatsApp (11) 3344-5566.\n"
        "Clínica Saúde Plena Serviços Médicos Ltda — CNPJ 22.333.444/0001-81\n"
    )

    def _saida_valida(self, tipo_negocio="clinica", porte="medio"):
        return {
            "tipo_negocio": tipo_negocio,
            "comercial": {
                "nota_potencial": 8,
                "evidencias": [
                    {
                        "trecho": "Agende sua avaliação odontológica e médica sem burocracia."
                    }
                ],
            },
            "cs": {
                "segmento": "Clínica médica e odontológica",
                "porte": porte,
                "justificativa": "3 unidades em São Paulo com 18 especialistas.",
                "evidencias": [
                    {
                        "trecho": "3 unidades em São Paulo e corpo clínico com 18 especialistas."
                    }
                ],
            },
            "suporte": {
                "pontos_atencao": ["Confirmar SLA de agendamento"],
                "evidencias": [
                    {
                        "trecho": "Agendamento online e confirmação pelo WhatsApp (11) 3344-5566."
                    }
                ],
            },
            "risco": {
                "alertas_com_prova": [],
                "evidencias": [
                    {
                        "trecho": "Clínica Saúde Plena Serviços Médicos Ltda — CNPJ 22.333.444/0001-81"
                    }
                ],
            },
            "decisao_sugerida": "seguir",
        }

    def test_validar_saida_agente_aceita_segmento_porte_e_tipo_negocio(self):
        ok, erros = validar_saida_agente(self._saida_valida(), self.PAGINA)
        self.assertTrue(ok, erros)
        self.assertEqual(erros, [])

    def test_validar_saida_agente_rejeita_tipo_negocio_invalido_ou_porte_invalido(self):
        invalido_tipo = self._saida_valida(tipo_negocio="hospital_fisico")
        ok, erros = validar_saida_agente(invalido_tipo, self.PAGINA)
        self.assertFalse(ok)
        self.assertTrue(any("tipo_negocio" in e for e in erros))

        invalido_porte = self._saida_valida(porte="growth")
        ok, erros = validar_saida_agente(invalido_porte, self.PAGINA)
        self.assertFalse(ok)
        self.assertTrue(any("porte" in e for e in erros))

    def test_validar_saida_agente_rejeita_payload_legado_e_evidencia_ausente_g22(self):
        legado = self._saida_valida()
        legado["cs"] = {
            "squad": "growth",
            "squad_justificado": "texto",
            "evidencias": [
                {
                    "trecho": "3 unidades em São Paulo e corpo clínico com 18 especialistas."
                }
            ],
        }
        ok, erros = validar_saida_agente(legado, self.PAGINA)
        self.assertFalse(ok)
        self.assertTrue(erros)

        sem_evidencia_real = self._saida_valida()
        sem_evidencia_real["suporte"]["evidencias"] = [
            {"trecho": "Frete grátis para todo o Brasil acima de R$ 199"}
        ]
        ok, erros = validar_saida_agente(sem_evidencia_real, self.PAGINA)
        self.assertFalse(ok)
        self.assertTrue(any("suporte" in e and "evidência" in e for e in erros))

    def test_validar_saida_agente_rejeita_tipos_inesperados_sem_attribute_error(self):
        comercial_str = self._saida_valida()
        comercial_str["comercial"] = "invalido"
        ok, erros = validar_saida_agente(comercial_str, self.PAGINA)
        self.assertFalse(ok)
        self.assertTrue(any("comercial" in e for e in erros))

        evid_lista_strings = self._saida_valida()
        evid_lista_strings["suporte"]["evidencias"] = ["string"]
        ok, erros = validar_saida_agente(evid_lista_strings, self.PAGINA)
        self.assertFalse(ok)
        self.assertTrue(any("suporte" in e for e in erros))

        evid_texto = self._saida_valida()
        evid_texto["risco"]["evidencias"] = "texto"
        ok, erros = validar_saida_agente(evid_texto, self.PAGINA)
        self.assertFalse(ok)
        self.assertTrue(any("risco" in e for e in erros))

    def test_validar_saida_agente_unifica_g22_markdown_e_rejeita_curtos(self):
        b2b_md = (
            Path(__file__).parent / "fixtures" / "verificacao" / "b2b_servicos.md"
        ).read_text(encoding="utf-8")
        saida_b2b = {
            "tipo_negocio": "b2b_servicos",
            "comercial": {
                "nota_potencial": 7,
                "evidencias": [
                    {
                        "trecho": "Diagnóstico inicial sem compromisso — Solicitar proposta comercial."
                    }
                ],
            },
            "cs": {
                "segmento": "Engenharia e consultoria industrial B2B",
                "porte": "medio",
                "justificativa": "Mais de 80 indústrias atendidas.",
                "evidencias": [
                    {
                        "trecho": "Mais de 80 indústrias atendidas no Brasil com projetos sob medida"
                    }
                ],
            },
            "suporte": {
                "pontos_atencao": ["SLA em até 4h"],
                "evidencias": [
                    {
                        "trecho": "Atendimento corporativo dedicado e SLA de resposta em até 4 horas úteis"
                    }
                ],
            },
            "risco": {
                "alertas_com_prova": [],
                "evidencias": [
                    {
                        "trecho": "Vértice Engenharia e Consultoria Ltda — CNPJ 33.444.555/0001-81"
                    }
                ],
            },
            "decisao_sugerida": "seguir",
        }
        ok, erros = validar_saida_agente(saida_b2b, b2b_md)
        self.assertTrue(ok, erros)

        pagina_links = (
            self.PAGINA
            + "Pague com [Pix](https://example.com.br/formas-de-pagamento) ![a](https://cdn.example.com.br/banner.png)\n"
        )
        for trecho_curto in (
            "[Pix](https://example.com.br/formas-de-pagamento)",
            "![a](https://cdn.example.com.br/banner.png)",
        ):
            invalida = self._saida_valida()
            invalida["comercial"]["evidencias"] = [{"trecho": trecho_curto}]
            ok, erros = validar_saida_agente(invalida, pagina_links)
            self.assertFalse(ok)
            self.assertTrue(any("comercial" in e for e in erros))
