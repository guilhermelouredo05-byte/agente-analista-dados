"""Etapa 2: pergunta livre em português -> LLM gera SQL -> executa seguro.

Fluxo:
1. Monta o prompt só com o esquema da tabela `lancamentos` e exemplos
   de pergunta->SQL — nunca o CSV inteiro (nem linhas dele).
2. Pede ao LLM um único SELECT SQLite (nunca Python, nada de exec/eval).
3. Executa com sql_seguro.executar_consulta_segura (travas em camadas).
4. Se o SQL falhar ou for bloqueado, devolve o erro ao LLM e tenta de
   novo (até 2 retries). Se continuar falhando, responde com honestidade
   que a consulta foi bloqueada — sem inventar número.
5. Devolve o mesmo objeto Resultado das análises fixas, com o SQL exibido.

Provedor: qualquer API compatível com OpenAI (chat/completions), isolado
na função `gerar_sql`. Configuração por variáveis de ambiente ou arquivo
`.env` na raiz do projeto (fora do Git; veja `.env.example`):

    LLM_API_KEY=...        # chave do provedor (obrigatória p/ pergunta livre)
    LLM_BASE_URL=...       # opcional; padrão https://api.openai.com/v1
    LLM_MODEL=...          # opcional; padrão gpt-4o-mini

Sem chave configurada, `responder_pergunta_livre` funciona em **modo
demonstração honesto**: se a pergunta casar com uma das análises fixas,
responde com ela deixando claro que é demonstração (sem IA); senão,
explica que é preciso configurar a chave no `.env`. Nunca finge que
uma IA respondeu.
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

import pandas as pd

from analista import analises
from analista.analises import brl
from analista.resultado import Resultado
from analista.sql_seguro import (
    ConsultaInseguraError,
    ConsultaTimeoutError,
    executar_consulta_segura,
)

RAIZ_PROJETO = Path(__file__).resolve().parents[2]
BASE_URL_PADRAO = "https://api.openai.com/v1"
MODELO_PADRAO = "gpt-4o-mini"
MAX_TENTATIVAS = 3  # 1 tentativa + 2 retries com o erro devolvido ao LLM

# Assinatura do gerador de SQL (injetável nos testes com um LLM falso):
# (pergunta, esquema, sql_anterior, erro_anterior) -> SQL
GeradorSQL = Callable[[str, str, str | None, str | None], str]


class LLMError(RuntimeError):
    """Falha ao falar com o provedor de LLM (rede, chave, resposta)."""


# ---------------------------------------------------------------------------
# Configuração (.env simples, sem dependência extra)
# ---------------------------------------------------------------------------

def _ler_dotenv(caminho: Path) -> dict[str, str]:
    valores: dict[str, str] = {}
    if not caminho.exists():
        return valores
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, _, valor = linha.partition("=")
        valores[chave.strip()] = valor.strip().strip("\"'")
    return valores


def _config(nome: str, padrao: str | None = None) -> str | None:
    """Variável de ambiente tem prioridade; senão, o .env da raiz."""
    if os.environ.get(nome):
        return os.environ[nome]
    return _ler_dotenv(RAIZ_PROJETO / ".env").get(nome) or padrao


def _chave_api() -> str | None:
    return _config("LLM_API_KEY")


def llm_disponivel() -> bool:
    """True se há chave configurada para a pergunta livre com IA."""
    return bool(_chave_api())


# ---------------------------------------------------------------------------
# Prompt: só esquema + exemplos pergunta->SQL (nunca o CSV)
# ---------------------------------------------------------------------------

def montar_esquema(df: pd.DataFrame) -> str:
    categorias = ", ".join(sorted(df["categoria"].unique()))
    return (
        "Tabela SQLite: lancamentos\n"
        "Colunas:\n"
        "  data TEXT      -- 'AAAA-MM-DD'\n"
        "  descricao TEXT\n"
        "  categoria TEXT\n"
        "  tipo TEXT      -- 'receita' ou 'despesa'\n"
        "  valor REAL     -- sempre positivo; o tipo diz se entrou ou saiu\n"
        "  mes TEXT       -- 'AAAA-MM' derivado da data\n"
        f"Categorias presentes: {categorias}\n"
        f"Período dos dados: {df['data'].min():%Y-%m-%d} a "
        f"{df['data'].max():%Y-%m-%d} ({len(df)} lançamentos)"
    )


_EXEMPLOS = """\
Pergunta: Quanto gastei por mês?
SQL: SELECT mes, SUM(valor) AS total FROM lancamentos WHERE tipo = 'despesa' GROUP BY mes ORDER BY mes

Pergunta: Qual categoria pesa mais no meu bolso?
SQL: SELECT categoria, SUM(valor) AS total FROM lancamentos WHERE tipo = 'despesa' GROUP BY categoria ORDER BY total DESC

Pergunta: Quanto entrou de receita no total?
SQL: SELECT SUM(valor) AS total_receitas FROM lancamentos WHERE tipo = 'receita'"""


def montar_prompt(
    pergunta: str,
    esquema: str,
    sql_anterior: str | None = None,
    erro_anterior: str | None = None,
) -> list[dict[str, str]]:
    sistema = (
        "Você traduz perguntas em português sobre finanças pessoais para "
        "UM único SELECT SQLite válido sobre a tabela lancamentos. "
        "Responda SOMENTE com o SQL, sem explicação, sem markdown. "
        "Nunca gere INSERT, UPDATE, DELETE, DROP, PRAGMA ou ATTACH: "
        "só leitura. Use apenas as colunas do esquema. Para gastos, "
        "filtre tipo = 'despesa'; para entradas, tipo = 'receita'."
    )
    usuario = f"{esquema}\n\nExemplos:\n{_EXEMPLOS}\n\nPergunta: {pergunta}\nSQL:"
    if sql_anterior and erro_anterior:
        usuario += (
            f"\n\nSua tentativa anterior foi:\n{sql_anterior}\n"
            f"Ela falhou com o erro: {erro_anterior}\n"
            "Corrija e responda somente com o novo SELECT."
        )
    return [
        {"role": "system", "content": sistema},
        {"role": "user", "content": usuario},
    ]


def limpar_sql(texto: str) -> str:
    """Remove cercas de markdown e espaços da resposta do LLM."""
    texto = texto.strip()
    cerca = re.match(r"```(?:sql)?\s*(.*?)\s*```", texto, flags=re.DOTALL | re.IGNORECASE)
    if cerca:
        texto = cerca.group(1).strip()
    return texto.rstrip(";").strip()


# ---------------------------------------------------------------------------
# Provedor isolado: única função que fala com a API do LLM
# ---------------------------------------------------------------------------

def gerar_sql(
    pergunta: str,
    esquema: str,
    sql_anterior: str | None = None,
    erro_anterior: str | None = None,
) -> str:
    """Pede um SELECT ao LLM via API compatível com OpenAI."""
    chave = _chave_api()
    if not chave:
        raise LLMError("LLM_API_KEY não configurada (veja .env.example).")
    base_url = (_config("LLM_BASE_URL", BASE_URL_PADRAO) or BASE_URL_PADRAO).rstrip("/")
    modelo = _config("LLM_MODEL", MODELO_PADRAO)

    corpo = json.dumps(
        {
            "model": modelo,
            "messages": montar_prompt(pergunta, esquema, sql_anterior, erro_anterior),
            "temperature": 0,
        }
    ).encode("utf-8")
    requisicao = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=corpo,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {chave}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(requisicao, timeout=30) as resposta:
            dados = json.loads(resposta.read().decode("utf-8"))
    except urllib.error.HTTPError as erro:
        raise LLMError(f"O provedor de LLM respondeu HTTP {erro.code}.") from erro
    except (urllib.error.URLError, TimeoutError) as erro:
        raise LLMError(f"Não consegui falar com o provedor de LLM: {erro}") from erro

    try:
        texto = dados["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as erro:
        raise LLMError("Resposta inesperada do provedor de LLM.") from erro
    return limpar_sql(texto)


# ---------------------------------------------------------------------------
# Resposta em português a partir da tabela (template, sem 2ª chamada)
# ---------------------------------------------------------------------------

_COLUNAS_DINHEIRO = ("valor", "total", "media", "gasto", "receita", "soma")


def _formatar_valor(coluna: str, valor: object) -> str:
    if isinstance(valor, float) and any(p in coluna.lower() for p in _COLUNAS_DINHEIRO):
        return brl(valor)
    if isinstance(valor, float):
        return f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return str(valor)


def _resumir_tabela(tabela: pd.DataFrame) -> str:
    if tabela.empty:
        return "A consulta rodou, mas não retornou nenhuma linha."
    if len(tabela) == 1:
        partes = [
            f"{coluna}: {_formatar_valor(coluna, tabela.iloc[0][coluna])}"
            for coluna in tabela.columns
        ]
        return "Resultado — " + "; ".join(partes) + "."
    return (
        f"A consulta retornou {len(tabela)} linha(s); "
        "os detalhes estão na tabela abaixo."
    )


# ---------------------------------------------------------------------------
# Modo demonstração (sem chave): análises fixas, rotuladas como demo
# ---------------------------------------------------------------------------

def _normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in sem_acento if not unicodedata.combining(c))


# Palavras-chave -> análise fixa mais próxima. É casamento simples e
# transparente, NÃO é IA — e a resposta diz isso.
_DEMO_REGRAS: list[tuple[tuple[str, ...], Callable[[pd.DataFrame], Resultado]]] = [
    (("media",), analises.media_mensal),
    (("maior", "mais caro", "mais alto"), analises.maior_gasto),
    (("por mes", "cada mes", "mensal", "mes que"), analises.total_por_mes),
]


def _responder_demo(df: pd.DataFrame, pergunta: str) -> Resultado:
    texto = _normalizar(pergunta)
    for palavras, analise in _DEMO_REGRAS:
        if any(p in texto for p in palavras):
            resultado = analise(df)
            resultado.pergunta = pergunta
            resultado.origem = "demo"
            resultado.resposta = (
                "[Modo demonstração — sem chave de LLM, isto é a análise "
                f"fixa mais próxima da sua pergunta] {resultado.resposta}"
            )
            return resultado
    return Resultado(
        pergunta=pergunta,
        resposta=(
            "Modo demonstração: sem chave de LLM configurada, só respondo "
            "perguntas próximas das análises fixas (total por mês, maior "
            "gasto, média mensal). Para pergunta livre de verdade, "
            "configure LLM_API_KEY no arquivo .env (veja .env.example)."
        ),
        codigo="",
        linguagem="demo",
        origem="demo",
    )


# ---------------------------------------------------------------------------
# Ponto de entrada
# ---------------------------------------------------------------------------

def responder_pergunta_livre(
    df: pd.DataFrame,
    pergunta: str,
    gerador: GeradorSQL | None = None,
    max_tentativas: int = MAX_TENTATIVAS,
) -> Resultado:
    """Responde uma pergunta livre; sem chave, cai no modo demonstração.

    `gerador` permite injetar um LLM falso nos testes. Sem gerador e sem
    chave configurada, nenhuma IA é chamada — e a resposta deixa isso claro.
    """
    pergunta = pergunta.strip()
    if not pergunta:
        return Resultado(
            pergunta=pergunta,
            resposta="Escreva uma pergunta sobre os dados para eu analisar.",
            codigo="",
            linguagem="demo",
            origem="demo",
        )

    if gerador is None:
        if not llm_disponivel():
            return _responder_demo(df, pergunta)
        gerador = gerar_sql

    esquema = montar_esquema(df)
    sql_anterior: str | None = None
    erro_anterior: str | None = None
    ultimo_sql = ""
    ultimo_erro = ""

    for _tentativa in range(max_tentativas):
        try:
            sql = limpar_sql(gerador(pergunta, esquema, sql_anterior, erro_anterior))
        except LLMError as erro:
            return Resultado(
                pergunta=pergunta,
                resposta=f"Não consegui consultar o LLM agora: {erro}",
                codigo="",
                linguagem="sql",
                origem="llm",
            )
        ultimo_sql = sql
        try:
            resultado = executar_consulta_segura(df, sql, pergunta=pergunta)
        except (ConsultaInseguraError, ConsultaTimeoutError) as erro:
            # Devolve o erro ao LLM para ele corrigir na próxima tentativa.
            sql_anterior, erro_anterior = sql, str(erro)
            ultimo_erro = str(erro)
            continue
        resultado.origem = "llm"
        resultado.resposta = _resumir_tabela(resultado.tabela)
        return resultado

    return Resultado(
        pergunta=pergunta,
        resposta=(
            "A consulta gerada pela IA foi bloqueada pelas travas de "
            f"segurança mesmo após {max_tentativas} tentativa(s) "
            f"({ultimo_erro}). Nenhum número foi inventado: tente "
            "reformular a pergunta."
        ),
        codigo=ultimo_sql,
        linguagem="sql",
        origem="llm",
    )
