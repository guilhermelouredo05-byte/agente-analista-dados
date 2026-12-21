"""Etapa 1: as 3 perguntas fixas.

Cada análise é uma função DataFrame -> Resultado e não imprime nada:
quem mostra o resultado (terminal hoje, Flask depois) é outra camada.
"Gasto" significa linhas com tipo == 'despesa'. Estas funções são
também o gabarito de teste da etapa 2: o SQL gerado pelo LLM tem que
bater com estes números.
"""
from __future__ import annotations

import pandas as pd

from analista.resultado import Resultado


def brl(valor: float) -> str:
    """Formata 1234.5 como 'R$ 1.234,50' (padrão brasileiro)."""
    texto = f"{valor:,.2f}"  # '1,234.50'
    return "R$ " + texto.replace(",", "X").replace(".", ",").replace("X", ".")


def _despesas(df: pd.DataFrame) -> pd.DataFrame:
    despesas = df[df["tipo"] == "despesa"]
    if despesas.empty:
        raise ValueError("O arquivo não tem nenhuma despesa para analisar.")
    return despesas


def total_por_mes(df: pd.DataFrame) -> Resultado:
    despesas = _despesas(df)
    totais = despesas.groupby("mes")["valor"].sum()
    mes_top = totais.idxmax()

    return Resultado(
        pergunta="Qual o total gasto por mês?",
        resposta=f"O mês que mais gastou foi {mes_top}, com {brl(totais[mes_top])}.",
        codigo=(
            "despesas = df[df['tipo'] == 'despesa']\n"
            "totais = despesas.groupby('mes')['valor'].sum()"
        ),
        tabela=totais.reset_index(name="total"),
    )


def maior_gasto(df: pd.DataFrame) -> Resultado:
    despesas = _despesas(df)
    top3 = despesas.nlargest(3, "valor")  # a 1ª linha é o maior gasto
    maior = top3.iloc[0]

    return Resultado(
        pergunta="Qual foi o maior gasto?",
        resposta=(
            f"O maior gasto foi '{maior['descricao']}' ({maior['categoria']}): "
            f"{brl(maior['valor'])}, em {maior['data']:%d/%m/%Y}."
        ),
        codigo=(
            "despesas = df[df['tipo'] == 'despesa']\n"
            "top3 = despesas.nlargest(3, 'valor')"
        ),
        tabela=top3[["data", "descricao", "categoria", "valor"]].reset_index(drop=True),
    )


def media_mensal(df: pd.DataFrame) -> Resultado:
    despesas = _despesas(df)
    totais = despesas.groupby("mes")["valor"].sum()
    media = totais.mean()  # meses sem nenhuma despesa não entram na média

    return Resultado(
        pergunta="Qual a média mensal de gastos?",
        resposta=(
            f"A média mensal de gastos é {brl(media)} "
            f"({len(totais)} meses com despesas)."
        ),
        codigo=(
            "despesas = df[df['tipo'] == 'despesa']\n"
            "media = despesas.groupby('mes')['valor'].sum().mean()"
        ),
        tabela=totais.reset_index(name="total"),
    )


# Lista usada pelo main.py. Para criar uma pergunta nova:
# escreva a função acima e inclua o nome dela aqui.
ANALISES_FIXAS = [total_por_mes, maior_gasto, media_mensal]
