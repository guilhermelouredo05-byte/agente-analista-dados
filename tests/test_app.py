"""Testes da interface Flask (etapa 3) com o cliente de teste."""
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import app as modulo_app  # noqa: E402
from analista import agente  # noqa: E402


class TestInterfaceFlask(unittest.TestCase):
    def setUp(self):
        modulo_app.app.config["TESTING"] = True
        self.cliente = modulo_app.app.test_client()

    def test_pagina_inicial_mostra_analises_e_demo(self):
        with patch.object(agente, "_chave_api", return_value=None):
            resposta = self.cliente.get("/")
        self.assertEqual(resposta.status_code, 200)
        html = resposta.get_data(as_text=True)
        self.assertIn("Agente Analista de Dados", html)
        self.assertIn("Qual o total gasto por mês?", html)
        self.assertIn("R$ 1.879,40", html)          # setembro, mês mais pesado
        self.assertIn("Modo demonstração", html)    # sem chave, rotulado
        self.assertIn("Ver a consulta usada", html)

    def test_pergunta_livre_demo_responde_rotulada(self):
        with patch.object(agente, "_chave_api", return_value=None):
            resposta = self.cliente.post(
                "/perguntar", data={"pergunta": "Qual a média mensal de gastos?"}
            )
        html = resposta.get_data(as_text=True)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Modo demonstração", html)
        self.assertIn("R$ 1.794,92", html)

    def test_upload_csv_valido_troca_os_dados(self):
        csv = (
            "data,descricao,categoria,tipo,valor\n"
            "2026-01-05,Salário,Receita,receita,3000.00\n"
            "2026-01-10,Aluguel,Moradia,despesa,1000.00\n"
            "2026-02-10,Aluguel,Moradia,despesa,1000.00\n"
        )
        resposta = self.cliente.post(
            "/upload",
            data={"arquivo": (io.BytesIO(csv.encode()), "meus_dados.csv")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        html = resposta.get_data(as_text=True)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("meus_dados.csv", html)
        self.assertIn("R$ 1.000,00", html)

    def test_upload_invalido_mostra_erro_sem_quebrar(self):
        resposta = self.cliente.post(
            "/upload",
            data={"arquivo": (io.BytesIO(b"isto nao e um csv valido"), "x.csv")},
            content_type="multipart/form-data",
        )
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("CSV inválido", resposta.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
