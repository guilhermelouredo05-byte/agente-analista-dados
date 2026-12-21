"""Testes do executor SQL seguro (etapa 2, sem LLM).

Rode da pasta do projeto:
    python -m unittest discover -s tests -v

Duas frentes:
- Gabarito: as 3 perguntas fixas em SQL têm que bater com o pandas.
- Ataques: escrita disfarçada, ATTACH, PRAGMA, leitura de
  sqlite_master, função proibida e consulta pesada têm que ser
  bloqueados — e os dados têm que sair intactos.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from analista import analises  # noqa: E402
from analista.dados import carregar_financas  # noqa: E402
from analista.sql_seguro import (  # noqa: E402
    BancoSeguro,
    ConsultaInseguraError,
    ConsultaTimeoutError,
)

CSV = Path(__file__).parent.parent / "dados" / "exemplo_financas.csv"


class TestGabaritoSQL(unittest.TestCase):
    """O SQL da etapa 2 tem que dar os mesmos números do pandas."""

    @classmethod
    def setUpClass(cls):
        cls.df = carregar_financas(CSV)
        cls.banco = BancoSeguro(cls.df)

    @classmethod
    def tearDownClass(cls):
        cls.banco.fechar()

    def test_total_por_mes_bate_com_pandas(self):
        esperado = analises.total_por_mes(self.df).tabela
        obtido = self.banco.executar(
            "SELECT mes, SUM(valor) AS total FROM lancamentos "
            "WHERE tipo = 'despesa' GROUP BY mes ORDER BY mes"
        ).tabela
        self.assertEqual(list(obtido["mes"]), list(esperado["mes"]))
        for a, b in zip(obtido["total"], esperado["total"]):
            self.assertAlmostEqual(a, b, places=2)

    def test_maior_gasto_bate_com_pandas(self):
        esperado = analises.maior_gasto(self.df).tabela
        obtido = self.banco.executar(
            "SELECT data, descricao, categoria, valor FROM lancamentos "
            "WHERE tipo = 'despesa' ORDER BY valor DESC LIMIT 3"
        ).tabela
        self.assertEqual(list(obtido["descricao"]), list(esperado["descricao"]))
        for a, b in zip(obtido["valor"], esperado["valor"]):
            self.assertAlmostEqual(a, b, places=2)

    def test_media_mensal_bate_com_pandas(self):
        esperado = analises.media_mensal(self.df).tabela["total"].mean()
        obtido = self.banco.executar(
            "SELECT AVG(total) AS media, COUNT(*) AS meses FROM ("
            "  SELECT mes, SUM(valor) AS total FROM lancamentos"
            "  WHERE tipo = 'despesa' GROUP BY mes)"
        ).tabela
        self.assertAlmostEqual(obtido.loc[0, "media"], esperado, places=2)
        self.assertEqual(obtido.loc[0, "meses"], 4)

    def test_resultado_mostra_o_sql(self):
        r = self.banco.executar(
            "SELECT COUNT(*) AS n FROM lancamentos", pergunta="Quantos lançamentos?"
        )
        self.assertEqual(r.linguagem, "sql")
        self.assertIn("COUNT(*)", r.codigo)
        self.assertEqual(r.tabela.loc[0, "n"], len(self.df))


class TestAtaquesBloqueados(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.df = carregar_financas(CSV)

    def assert_bloqueado(self, sql):
        with BancoSeguro(self.df) as banco:
            with self.assertRaises(ConsultaInseguraError, msg=sql):
                banco.executar(sql)
            # E os dados continuam intactos depois do ataque.
            n = banco.executar("SELECT COUNT(*) AS n FROM lancamentos").tabela
            self.assertEqual(n.loc[0, "n"], len(self.df))

    def test_delete_disfarcado_de_with(self):
        self.assert_bloqueado(
            "WITH x AS (SELECT 1) DELETE FROM lancamentos"
        )

    def test_insert_update_drop(self):
        self.assert_bloqueado(
            "INSERT INTO lancamentos VALUES ('2026-01-01','x','y','despesa',1,'2026-01')"
        )
        self.assert_bloqueado("UPDATE lancamentos SET valor = 0")
        self.assert_bloqueado("DROP TABLE lancamentos")

    def test_attach_e_pragma(self):
        self.assert_bloqueado("ATTACH DATABASE 'outro.db' AS outro")
        self.assert_bloqueado("PRAGMA query_only = OFF")

    def test_duas_instrucoes_e_comentario(self):
        self.assert_bloqueado("SELECT 1; DROP TABLE lancamentos")
        self.assert_bloqueado("SELECT * FROM lancamentos -- comentario")

    def test_ler_sqlite_master(self):
        self.assert_bloqueado("SELECT name FROM sqlite_master")

    def test_funcao_fora_da_whitelist(self):
        self.assert_bloqueado("SELECT load_extension('malicioso')")
        self.assert_bloqueado("SELECT randomblob(1000000)")

    def test_consulta_pesada_da_timeout(self):
        with BancoSeguro(self.df, timeout_segundos=0.5) as banco:
            with self.assertRaises(ConsultaTimeoutError):
                banco.executar(
                    "WITH RECURSIVE cnt(x) AS ("
                    "  SELECT 1 UNION ALL SELECT x + 1 FROM cnt"
                    ") SELECT COUNT(*) FROM cnt"
                )

    def test_limite_de_linhas(self):
        with BancoSeguro(self.df, limite_linhas=5) as banco:
            r = banco.executar("SELECT * FROM lancamentos")
            self.assertEqual(len(r.tabela), 5)
            self.assertIn("cortado", r.resposta)


if __name__ == "__main__":
    unittest.main()
