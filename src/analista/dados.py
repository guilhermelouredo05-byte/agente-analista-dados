"""Leitura e validação do CSV de finanças.

Formato atual: data, descricao, categoria, tipo (receita|despesa) e
valor positivo. Por compatibilidade, um CSV antigo sem a coluna
`tipo` também é aceito: valor negativo vira despesa e positivo,
receita (e o valor é guardado sempre positivo).
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

COLUNAS_BASE = ["data", "descricao", "categoria", "valor"]
TIPOS_VALIDOS = {"receita", "despesa"}


class CSVInvalidoError(ValueError):
    """O arquivo não tem o formato esperado."""


def carregar_financas(
    caminho: str | Path, sep: str = ",", decimal: str = "."
) -> pd.DataFrame:
    """Lê o CSV, valida e devolve um DataFrame pronto para analisar.

    Acrescenta a coluna 'mes' no formato 'AAAA-MM' e ordena por data.
    """
    caminho = Path(caminho)
    if not caminho.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {caminho}")

    # utf-8-sig lê UTF-8 com ou sem BOM (o Excel costuma gravar com BOM)
    df = pd.read_csv(caminho, sep=sep, decimal=decimal, encoding="utf-8-sig")
    df.columns = df.columns.str.strip().str.lower()

    faltando = [c for c in COLUNAS_BASE if c not in df.columns]
    if faltando:
        raise CSVInvalidoError(f"Colunas ausentes no CSV: {', '.join(faltando)}")
    if df.empty:
        raise CSVInvalidoError("O CSV não tem nenhum lançamento.")

    df["data"] = pd.to_datetime(df["data"], format="%Y-%m-%d", errors="coerce")
    df["valor"] = pd.to_numeric(df["valor"], errors="coerce")
    df["descricao"] = df["descricao"].astype(str).str.strip()
    df["categoria"] = df["categoria"].astype(str).str.strip()

    # linha no arquivo = índice + 2 (a linha 1 é o cabeçalho)
    linhas_ruins = (df.index[df["data"].isna() | df["valor"].isna()] + 2).tolist()
    if linhas_ruins:
        raise CSVInvalidoError(
            f"Data (AAAA-MM-DD) ou valor inválido nas linhas: {linhas_ruins}"
        )

    if "tipo" in df.columns:
        df["tipo"] = df["tipo"].astype(str).str.strip().str.lower()
        tipos_ruins = set(df["tipo"]) - TIPOS_VALIDOS
        if tipos_ruins:
            raise CSVInvalidoError(
                f"Tipos inválidos (use receita ou despesa): {sorted(tipos_ruins)}"
            )
        if (df["valor"] < 0).any():
            raise CSVInvalidoError(
                "Há valores negativos: use sempre valor positivo e indique "
                "receita ou despesa na coluna 'tipo'."
            )
    else:
        # Formato antigo: o sinal do valor dizia se era gasto ou receita.
        df["tipo"] = df["valor"].apply(lambda v: "despesa" if v < 0 else "receita")
        df["valor"] = df["valor"].abs()

    df["mes"] = df["data"].dt.to_period("M").astype(str)  # ex.: '2026-08'
    return df.sort_values("data").reset_index(drop=True)
