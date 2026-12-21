"""Formato único de resposta do analista.

Quem devolve um Resultado hoje: as análises fixas (analises.py) e o
executor SQL seguro (sql_seguro.py). Na etapa 2, o agente com LLM vai
devolver exatamente o mesmo objeto, então o main.py (e depois o Flask)
não precisam mudar.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass
class Resultado:
    pergunta: str                       # a pergunta respondida
    resposta: str                       # texto final, em português
    codigo: str                         # código mostrado ao usuário
    linguagem: str = "python"           # "python", "sql" ou "demo"
    tabela: pd.DataFrame | None = None  # dados que sustentam a resposta
    origem: str = "fixa"                # "fixa", "llm" ou "demo" (sem IA)
