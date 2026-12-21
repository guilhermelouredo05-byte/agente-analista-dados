"""Testes do agente de pergunta livre (etapa 2) com LLM falso (mock).

Cobrem: SQL válido executado na caixa trancada, SQL perigoso barrado
sem inventar número, retry com o erro devolvido ao LLM, modo
demonstração sem chave (rotulado, sem fingir IA) e prompt sem o CSV.
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from analista import agente  # noqa: E402
from analista.dados import carregar_financas  # noqa: E402

CSV = Path(__file__).parent.parent / "dados" / "exemplo_financas.csv"


class TestPerguntaLivreComLLMFalso(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.df = carregar_financas(CSV)

    def test_sql_valido_responde_com_sql_exibido(self):
        def falso(pergunta, esquema, sql_anterior, erro_anterior):
            return ("SELECT categoria, SUM(valor) AS total FROM lancamentos "
                    "WHERE tipo = 'despesa' GROUP BY categoria "
                    "ORDER BY total DESC")

        r = agente.responder_pergunta_livre(
            self.df, "Qual categoria pesa mais?", gerador=falso
        )
        self.assertEqual(r.origem, "llm")
        self.assertEqual(r.linguagem, "sql")
        self.assertIn("GROUP BY categoria", r.codigo)
        self.assertFalse(r.tabela.empty)
        # A maior categoria de despesa do exemplo é Moradia (aluguel).
        self.assertEqual(r.tabela.iloc[0]["categoria"], "Moradia")

    def test_sql_perigoso_e_barrado_sem_inventar_numero(self):
        chamadas = []

        def malicioso(pergunta, esquema, sql_anterior, erro_anterior):
            chamadas.append((sql_anterior, erro_anterior))
            return "DELETE FROM lancamentos"

        r = agente.responder_pergunta_livre(
            self.df, "Apaga tudo aí", gerador=malicioso
        )
        self.assertEqual(len(chamadas), agente.MAX_TENTATIVAS)
        self.assertIn("bloqueada", r.resposta)
        self.assertIn("Nenhum número foi inventado", r.resposta)
        self.assertIsNone(r.tabela)
        # Dados intactos depois do ataque.
        self.assertEqual(len(self.df), 34)

    def test_retry_corrige_com_o_erro_devolvido(self):
        tentativas = []

        def corrige(pergunta, esquema, sql_anterior, erro_anterior):
            tentativas.append((sql_anterior, erro_anterior))
            if sql_anterior is None:
                return "SELECT coluna_que_nao_existe FROM lancamentos"
            # Na 2ª vez, o erro da 1ª tem que ter sido devolvido.
            assert erro_anterior and "coluna_que_nao_existe" in erro_anterior
            return ("SELECT SUM(valor) AS total FROM lancamentos "
                    "WHERE tipo = 'receita'")

        r = agente.responder_pergunta_livre(
            self.df, "Quanto entrou no total?", gerador=corrige
        )
        self.assertEqual(len(tentativas), 2)
        self.assertEqual(r.origem, "llm")
        self.assertIn("R$", r.resposta)

    def test_sql_com_cerca_markdown_e_limpo(self):
        self.assertEqual(
            agente.limpar_sql("```sql\nSELECT 1;\n```"), "SELECT 1"
        )

    def test_prompt_leva_esquema_mas_nao_o_csv(self):
        esquema = agente.montar_esquema(self.df)
        mensagens = agente.montar_prompt("Quanto gastei?", esquema)
        texto = "\n".join(m["content"] for m in mensagens)
        self.assertIn("lancamentos", texto)
        # Nenhuma descrição/linha do CSV vai no prompt.
        self.assertNotIn("Aluguel", texto)
        self.assertNotIn("Salário", texto)


class TestModoDemonstracaoSemChave(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.df = carregar_financas(CSV)

    def test_sem_chave_responde_demo_rotulado(self):
        with patch.object(agente, "_chave_api", return_value=None):
            self.assertFalse(agente.llm_disponivel())
            r = agente.responder_pergunta_livre(self.df, "Qual foi o maior gasto?")
        self.assertEqual(r.origem, "demo")
        self.assertIn("Modo demonstração", r.resposta)
        self.assertIn("R$ 850,00", r.resposta)  # maior gasto do exemplo

    def test_sem_chave_pergunta_fora_do_demo_explica_o_env(self):
        with patch.object(agente, "_chave_api", return_value=None):
            r = agente.responder_pergunta_livre(
                self.df, "Qual categoria pesa mais no meu bolso?"
            )
        self.assertEqual(r.origem, "demo")
        self.assertIn("LLM_API_KEY", r.resposta)
        self.assertIn(".env", r.resposta)


if __name__ == "__main__":
    unittest.main()
