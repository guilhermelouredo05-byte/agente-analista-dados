"""Executor SQL somente-leitura para a etapa 2 (pergunta livre).

Desenho: o LLM gera SQL (nunca Python — nada de exec/eval), e o SQL
roda num SQLite em memória com travas em camadas:

1. Só uma instrução, começando com SELECT ou WITH.
2. `PRAGMA query_only = ON` na conexão.
3. Autorizador do SQLite: só SELECT/READ na tabela `lancamentos`,
   CTE recursiva e funções de uma whitelist. Todo o resto (INSERT,
   UPDATE, DELETE, DROP, ATTACH, PRAGMA, ler sqlite_master,
   load_extension...) é negado pelo próprio banco, mesmo disfarçado
   atrás de um WITH.
4. Timeout via progress handler (consulta pesada é abortada).
5. Limite de linhas devolvidas.

Este módulo não chama LLM nenhum: ele é a metade segura da etapa 2,
testável sem chave de API. Quem plugar o LLM só precisa gerar o SQL
e passar para `executar_consulta_segura`.
"""
from __future__ import annotations

import re
import sqlite3
import time

import pandas as pd

from analista.resultado import Resultado

TABELA = "lancamentos"
COLUNAS = ["data", "descricao", "categoria", "tipo", "valor", "mes"]

# Funções SQL liberadas para o LLM usar. Fora da lista de propósito:
# load_extension, random/randomblob/zeroblob (memória/aleatório),
# readfile/writefile (não existem no build padrão, mas ficam fora).
FUNCOES_PERMITIDAS = {
    "abs", "avg", "coalesce", "count", "date", "ifnull", "instr",
    "julianday", "length", "lower", "max", "min", "nullif", "printf",
    "round", "strftime", "substr", "sum", "total", "trim", "typeof",
    "upper",
}

_ACOES_PERMITIDAS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_RECURSIVE,  # CTE recursiva (o timeout segura abuso)
}


class ConsultaInseguraError(ValueError):
    """A consulta foi bloqueada pelas travas de segurança."""


class ConsultaTimeoutError(TimeoutError):
    """A consulta passou do tempo limite e foi abortada."""


def _validar_forma(sql: str) -> str:
    """Camada 1: uma instrução só, começando com SELECT ou WITH."""
    texto = sql.strip()
    if texto.endswith(";"):
        texto = texto[:-1].rstrip()
    if not texto:
        raise ConsultaInseguraError("Consulta vazia.")
    if ";" in texto:
        raise ConsultaInseguraError("Só uma instrução SQL por consulta.")
    if "--" in texto or "/*" in texto:
        raise ConsultaInseguraError("Comentários SQL não são permitidos.")
    primeira = re.match(r"[A-Za-z]+", texto)
    if not primeira or primeira.group(0).upper() not in {"SELECT", "WITH"}:
        raise ConsultaInseguraError(
            "Só consultas SELECT (ou WITH ... SELECT) são permitidas."
        )
    return texto


def _nomes_cte(consulta: str) -> set[str]:
    """Nomes de CTE declarados no WITH (ex.: WITH RECURSIVE cnt(x) AS ...)."""
    return {
        m.group(1).lower()
        for m in re.finditer(
            r"(?:WITH\s+(?:RECURSIVE\s+)?|,\s*)([A-Za-z_]\w*)\s*(?:\([^)]*\))?\s+AS\s*\(",
            consulta,
            flags=re.IGNORECASE,
        )
    }


def _autorizador(ctes: set[str]):
    """Camada 3: o próprio SQLite nega tudo fora da whitelist."""

    def autorizar(acao, arg1, arg2, _banco, _gatilho):
        if acao in _ACOES_PERMITIDAS:
            return sqlite3.SQLITE_OK
        if acao == sqlite3.SQLITE_READ:
            # Só lançamentos e as CTEs da própria consulta; sqlite_master
            # e qualquer outra tabela caem aqui como negadas.
            permitido = arg1 == TABELA or (arg1 or "").lower() in ctes
            return sqlite3.SQLITE_OK if permitido else sqlite3.SQLITE_DENY
        if acao == sqlite3.SQLITE_FUNCTION:
            nome = (arg2 or "").lower()
            ok = nome in FUNCOES_PERMITIDAS
            return sqlite3.SQLITE_OK if ok else sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_DENY

    return autorizar


class BancoSeguro:
    """SQLite em memória com os lançamentos, pronto para SQL do LLM."""

    def __init__(
        self,
        df: pd.DataFrame,
        timeout_segundos: float = 2.0,
        limite_linhas: int = 100,
    ) -> None:
        self.timeout_segundos = timeout_segundos
        self.limite_linhas = limite_linhas
        self._prazo: float | None = None

        self._conn = sqlite3.connect(":memory:")
        self._conn.execute(
            f"CREATE TABLE {TABELA} ("
            "data TEXT, descricao TEXT, categoria TEXT, "
            "tipo TEXT, valor REAL, mes TEXT)"
        )
        linhas = [
            (
                pd.Timestamp(linha.data).strftime("%Y-%m-%d"),
                linha.descricao,
                linha.categoria,
                linha.tipo,
                float(linha.valor),
                linha.mes,
            )
            for linha in df.itertuples()
        ]
        self._conn.executemany(
            f"INSERT INTO {TABELA} VALUES (?, ?, ?, ?, ?, ?)", linhas
        )
        self._conn.commit()
        # Camada 2: a partir daqui a conexão é somente-leitura.
        self._conn.execute("PRAGMA query_only = ON")
                # Camada 4: o SQLite chama isto a cada N operações da VM.
        self._conn.set_progress_handler(self._checar_prazo, 1000)

    def _checar_prazo(self) -> int:
        if self._prazo is not None and time.monotonic() > self._prazo:
            return 1  # aborta a consulta
        return 0

    def executar(self, sql: str, pergunta: str = "") -> Resultado:
        """Roda um SELECT com todas as travas e devolve um Resultado."""
        consulta = _validar_forma(sql)
        self._conn.set_authorizer(_autorizador(_nomes_cte(consulta)))
        self._prazo = time.monotonic() + self.timeout_segundos
        try:
            cursor = self._conn.execute(consulta)
            # Camada 5: busca no máximo limite+1 para saber se cortou.
            registros = cursor.fetchmany(self.limite_linhas + 1)
            colunas = [d[0] for d in cursor.description or []]
        except sqlite3.DatabaseError as erro:
            if self._prazo is not None and time.monotonic() > self._prazo:
                raise ConsultaTimeoutError(
                    f"Consulta abortada: passou de {self.timeout_segundos:g}s."
                ) from erro
            raise ConsultaInseguraError(f"Consulta bloqueada: {erro}") from erro
        finally:
            self._prazo = None

        cortou = len(registros) > self.limite_linhas
        tabela = pd.DataFrame(registros[: self.limite_linhas], columns=colunas)
        resposta = f"Consulta executada: {len(tabela)} linha(s) retornada(s)."
        if cortou:
            resposta += f" Resultado cortado em {self.limite_linhas} linhas."
        return Resultado(
            pergunta=pergunta,
            resposta=resposta,
            codigo=consulta,
            linguagem="sql",
            tabela=tabela,
        )

    def fechar(self) -> None:
        self._conn.close()

    def __enter__(self) -> "BancoSeguro":
        return self

    def __exit__(self, *_exc) -> None:
        self.fechar()


def executar_consulta_segura(
    df: pd.DataFrame,
    sql: str,
    pergunta: str = "",
    timeout_segundos: float = 2.0,
    limite_linhas: int = 100,
) -> Resultado:
    """Atalho de uma consulta só: monta o banco, executa e fecha."""
    with BancoSeguro(df, timeout_segundos, limite_linhas) as banco:
        return banco.executar(sql, pergunta=pergunta)
