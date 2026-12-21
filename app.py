"""Interface web (Etapa 3) — Flask, HTML/CSS próprios, sem framework pesado.

Uso:
    pip install -r requirements.txt
    python app.py            # http://127.0.0.1:5000

A página mostra as 3 análises fixas, aceita upload de outro CSV no
mesmo formato e tem campo de pergunta livre. Sem chave de LLM no .env,
a pergunta livre roda em modo demonstração rotulado (análises fixas,
sem IA fingida); com LLM_API_KEY configurada, a IA gera o SQL que roda
na caixa trancada de sql_seguro.py — sempre exibido junto da resposta.

Os dados enviados ficam só na memória do processo (cache por sessão),
nada é gravado em disco além do arquivo temporário de validação.
"""
from __future__ import annotations

import secrets
import sys
import tempfile
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

import pandas as pd  # noqa: E402
from flask import Flask, redirect, render_template_string, request, session, url_for  # noqa: E402

from analista.agente import llm_disponivel, responder_pergunta_livre  # noqa: E402
from analista.analises import ANALISES_FIXAS, brl  # noqa: E402
from analista.dados import carregar_financas  # noqa: E402
from analista.resultado import Resultado  # noqa: E402

RAIZ = Path(__file__).parent
CSV_EXEMPLO = RAIZ / "dados" / "exemplo_financas.csv"

app = Flask(__name__)
app.secret_key = secrets.token_hex(16)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # upload até 2 MB

# Cache em memória: id da sessão -> (nome do arquivo, DataFrame).
# Suficiente para demonstração local; não é armazenamento de produção.
_CACHE: dict[str, tuple[str, pd.DataFrame]] = {}


def _dados_da_sessao() -> tuple[str, pd.DataFrame]:
    if "id" not in session:
        session["id"] = uuid.uuid4().hex
    if session["id"] not in _CACHE:
        _CACHE[session["id"]] = ("exemplo_financas.csv (fictício)", carregar_financas(CSV_EXEMPLO))
    return _CACHE[session["id"]]


# ---------------------------------------------------------------------------
# Apresentação de um Resultado (tabela formatada + barras quando faz sentido)
# ---------------------------------------------------------------------------

_COLUNAS_DINHEIRO = ("valor", "total", "media", "gasto", "receita", "soma")


def _celula(coluna: str, valor: object) -> str:
    if isinstance(valor, pd.Timestamp):
        return valor.strftime("%d/%m/%Y")
    if isinstance(valor, float):
        if any(p in coluna.lower() for p in _COLUNAS_DINHEIRO):
            return brl(valor)
        return f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return str(valor)


def _preparar(resultado: Resultado) -> dict:
    tabela = resultado.tabela
    linhas: list[list[str]] = []
    colunas: list[str] = []
    barras: list[dict] = []
    if tabela is not None and not tabela.empty:
        colunas = [str(c) for c in tabela.columns]
        linhas = [
            [_celula(str(c), linha[c]) for c in tabela.columns]
            for _, linha in tabela.iterrows()
        ]
        # Gráfico de barras simples quando há uma coluna numérica de total.
        numericas = [c for c in tabela.columns if tabela[c].dtype.kind in "fi"]
        rotulos = [c for c in tabela.columns if c not in numericas]
        if numericas and rotulos and len(tabela) <= 12:
            coluna_valor = numericas[-1]
            maior = float(tabela[coluna_valor].max()) or 1.0
            barras = [
                {
                    "rotulo": _celula(str(rotulos[0]), linha[rotulos[0]]),
                    "valor": _celula(str(coluna_valor), float(linha[coluna_valor])),
                    "pct": max(2, round(100 * float(linha[coluna_valor]) / maior)),
                }
                for _, linha in tabela.iterrows()
            ]
    selos = {
        "fixa": ("Análise fixa", "fixa"),
        "llm": ("Pergunta livre · IA gera o SQL", "llm"),
        "demo": ("Modo demonstração · sem IA", "demo"),
    }
    selo_texto, selo_classe = selos.get(resultado.origem, selos["fixa"])
    return {
        "pergunta": resultado.pergunta,
        "resposta": resultado.resposta,
        "codigo": resultado.codigo,
        "linguagem": resultado.linguagem.upper(),
        "colunas": colunas,
        "linhas": linhas,
        "barras": barras,
        "selo_texto": selo_texto,
        "selo_classe": selo_classe,
    }


PAGINA = """<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Agente Analista de Dados</title>
<style>
  :root { --fundo:#0f172a; --cartao:#1e293b; --borda:#334155; --texto:#e2e8f0;
          --suave:#94a3b8; --destaque:#38bdf8; --ok:#34d399; --aviso:#fbbf24; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:system-ui,-apple-system,"Segoe UI",sans-serif;
         background:var(--fundo); color:var(--texto); }
  .wrap { max-width:960px; margin:0 auto; padding:32px 20px 64px; }
  header h1 { margin:0 0 6px; font-size:1.9rem; }
  header p { margin:0; color:var(--suave); line-height:1.5; }
  .meta { display:flex; flex-wrap:wrap; gap:8px; margin:18px 0 4px; }
  .chip { border:1px solid var(--borda); border-radius:999px; padding:4px 12px;
          font-size:.85rem; color:var(--suave); }
  .chip strong { color:var(--texto); }
  .chip .dot { display:inline-block; width:8px; height:8px; border-radius:50%;
               margin-right:6px; background:var(--aviso); }
  .chip .dot.on { background:var(--ok); }
  section { margin-top:28px; }
  h2 { font-size:1.05rem; text-transform:uppercase; letter-spacing:.08em;
       color:var(--suave); margin:0 0 12px; }
  .cartao { background:var(--cartao); border:1px solid var(--borda);
            border-radius:14px; padding:20px; margin-bottom:16px; }
  .cartao .pergunta { font-weight:600; font-size:1.05rem; margin:0 0 6px; }
  .cartao .resposta { margin:0 0 14px; line-height:1.55; }
  .selo { float:right; font-size:.72rem; font-weight:700; letter-spacing:.05em;
          text-transform:uppercase; padding:3px 10px; border-radius:999px;
          border:1px solid var(--borda); color:var(--suave); }
  .selo.llm { color:var(--ok); border-color:var(--ok); }
  .selo.demo { color:var(--aviso); border-color:var(--aviso); }
  .tabela-rolavel { overflow-x:auto; -webkit-overflow-scrolling:touch;
                    margin-bottom:14px; }
  table { width:100%; border-collapse:collapse; font-size:.92rem; }
  th, td { text-align:left; padding:7px 10px; border-bottom:1px solid var(--borda);
           white-space:nowrap; }
  th { color:var(--suave); font-weight:600; text-transform:capitalize; }
  @media (max-width:560px) {
    .wrap { padding:24px 14px 48px; }
    header h1 { font-size:1.55rem; }
    .cartao { padding:16px 14px; }
    table { font-size:.84rem; }
    th, td { padding:6px 7px; }
    .barra-linha { grid-template-columns:78px 1fr 92px; gap:8px; font-size:.82rem; }
    .selo { float:none; display:inline-block; margin-bottom:8px; }
  }
  .barra-linha { display:grid; grid-template-columns:90px 1fr 110px; gap:10px;
                 align-items:center; margin:6px 0; font-size:.88rem; }
  .barra-trilho { background:#0b1220; border-radius:6px; height:16px; }
  .barra { background:linear-gradient(90deg,#0284c7,var(--destaque));
           height:16px; border-radius:6px; }
  .barra-valor { text-align:right; color:var(--suave); }
  details { margin-top:6px; }
  summary { cursor:pointer; color:var(--destaque); font-size:.88rem; }
  pre { background:#0b1220; border:1px solid var(--borda); border-radius:10px;
        padding:14px; overflow-x:auto; font-size:.85rem; line-height:1.5; }
  form.linha { display:flex; gap:10px; flex-wrap:wrap; }
  input[type=text] { flex:1 1 320px; padding:12px 14px; border-radius:10px;
    border:1px solid var(--borda); background:#0b1220; color:var(--texto);
    font-size:1rem; }
  input[type=file] { color:var(--suave); }
  button { padding:12px 20px; border:0; border-radius:10px; cursor:pointer;
           background:var(--destaque); color:#082f49; font-weight:700; font-size:.95rem; }
  button.secundario { background:transparent; color:var(--destaque);
                      border:1px solid var(--destaque); }
  .erro { background:#450a0a; border:1px solid #b91c1c; color:#fecaca;
          border-radius:12px; padding:14px 18px; margin-top:18px; }
  .dica { color:var(--suave); font-size:.88rem; margin-top:10px; line-height:1.5; }
  footer { margin-top:40px; color:var(--suave); font-size:.85rem; line-height:1.6; }
  code { background:#0b1220; padding:1px 6px; border-radius:6px; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>Agente Analista de Dados</h1>
    <p>Suba um CSV de lançamentos, faça uma pergunta em português e receba a
       resposta <strong>com a consulta que foi usada</strong> — transparência
       em vez de chute. O SQL gerado pela IA roda numa caixa trancada
       somente-leitura: ela não consegue apagar nem alterar nada.</p>
    <div class="meta">
      <span class="chip">Arquivo: <strong>{{ arquivo }}</strong></span>
      <span class="chip"><strong>{{ total_lancamentos }}</strong> lançamentos</span>
      <span class="chip"><span class="dot {{ 'on' if ia_ativa }}"></span>
        {% if ia_ativa %}Pergunta livre com IA ativa
        {% else %}Modo demonstração (sem chave de LLM){% endif %}</span>
    </div>
  </header>

  {% if erro %}<div class="erro">{{ erro }}</div>{% endif %}

  <section>
    <h2>Pergunta livre</h2>
    <div class="cartao">
      <form class="linha" method="post" action="{{ url_for('perguntar') }}">
        <input type="text" name="pergunta" placeholder="Ex.: qual categoria pesa mais no meu bolso?"
               value="{{ pergunta or '' }}" autocomplete="off">
        <button type="submit">Perguntar</button>
      </form>
      {% if not ia_ativa %}
      <p class="dica">Sem chave configurada, a pergunta livre responde com a
        análise fixa mais próxima, rotulada como demonstração — nenhuma IA é
        fingida. Para ligar a IA, copie <code>.env.example</code> para
        <code>.env</code> e preencha <code>LLM_API_KEY</code>.</p>
      {% endif %}
    </div>
    {% if resultado_livre %}{{ cartao(resultado_livre) }}{% endif %}
  </section>

  <section>
    <h2>Análises fixas</h2>
    {% for r in fixas %}{{ cartao(r) }}{% endfor %}
  </section>

  <section>
    <h2>Seus dados</h2>
    <div class="cartao">
      <form class="linha" method="post" action="{{ url_for('upload') }}"
            enctype="multipart/form-data">
        <input type="file" name="arquivo" accept=".csv">
        <button type="submit">Analisar meu CSV</button>
        <button type="submit" class="secundario" formaction="{{ url_for('exemplo') }}">
          Voltar ao exemplo</button>
      </form>
      <p class="dica">Formato: <code>data,descricao,categoria,tipo,valor</code>
        (data AAAA-MM-DD, tipo receita ou despesa, valor positivo).
        O arquivo fica só na memória desta sessão.</p>
    </div>
  </section>

  <footer>
    Projeto de portfólio — dados de exemplo fictícios. Segurança da pergunta
    livre: um único SELECT, banco somente-leitura, lista de permissões do
    próprio SQLite, timeout de 2s e limite de linhas (12 testes de ataque
    bloqueados). O prompt enviado ao LLM leva só o esquema da tabela,
    nunca o CSV.
  </footer>
</div>
</body>
</html>
"""

CARTAO = """{% macro cartao(r) %}
<div class="cartao">
  <span class="selo {{ r.selo_classe }}">{{ r.selo_texto }}</span>
  <p class="pergunta">{{ r.pergunta }}</p>
  <p class="resposta">{{ r.resposta }}</p>
  {% if r.barras %}
    {% for b in r.barras %}
    <div class="barra-linha"><span>{{ b.rotulo }}</span>
      <div class="barra-trilho"><div class="barra" style="width:{{ b.pct }}%"></div></div>
      <span class="barra-valor">{{ b.valor }}</span></div>
    {% endfor %}
    <div style="height:10px"></div>
  {% endif %}
  {% if r.linhas %}
  <div class="tabela-rolavel">
  <table>
    <tr>{% for c in r.colunas %}<th>{{ c }}</th>{% endfor %}</tr>
    {% for linha in r.linhas %}
    <tr>{% for celula in linha %}<td>{{ celula }}</td>{% endfor %}</tr>
    {% endfor %}
  </table>
  </div>
  {% endif %}
  {% if r.codigo %}
  <details>
    <summary>Ver a consulta usada ({{ r.linguagem }})</summary>
    <pre>{{ r.codigo }}</pre>
  </details>
  {% endif %}
</div>
{% endmacro %}
"""


def _renderizar(erro: str | None = None, resultado_livre: Resultado | None = None,
                pergunta: str = "") -> str:
    nome, df = _dados_da_sessao()
    try:
        fixas = [_preparar(analise(df)) for analise in ANALISES_FIXAS]
    except ValueError as exc:  # ex.: CSV sem nenhuma despesa
        fixas, erro = [], erro or str(exc)
    return render_template_string(
        CARTAO + PAGINA,
        arquivo=nome,
        total_lancamentos=len(df),
        ia_ativa=llm_disponivel(),
        erro=erro,
        fixas=fixas,
        resultado_livre=_preparar(resultado_livre) if resultado_livre else None,
        pergunta=pergunta,
    )


@app.get("/")
def inicio():
    return _renderizar()


@app.post("/perguntar")
def perguntar():
    _nome, df = _dados_da_sessao()
    pergunta = request.form.get("pergunta", "").strip()
    if not pergunta:
        return _renderizar(erro="Escreva uma pergunta antes de enviar.")
    try:
        resultado = responder_pergunta_livre(df, pergunta)
    except ValueError as exc:
        return _renderizar(erro=str(exc), pergunta=pergunta)
    return _renderizar(resultado_livre=resultado, pergunta=pergunta)


@app.post("/upload")
def upload():
    arquivo = request.files.get("arquivo")
    if arquivo is None or not arquivo.filename:
        return _renderizar(erro="Escolha um arquivo CSV para analisar.")
    if not arquivo.filename.lower().endswith(".csv"):
        return _renderizar(erro="O arquivo precisa ser um .csv.")
    # Valida com o mesmo carregador do CLI, via arquivo temporário.
    with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tmp:
        arquivo.save(tmp.name)
        caminho = Path(tmp.name)
    try:
        df = carregar_financas(caminho)
    except (FileNotFoundError, ValueError) as exc:
        return _renderizar(erro=f"CSV inválido: {exc}")
    finally:
        caminho.unlink(missing_ok=True)
    _dados_da_sessao()  # garante o id da sessão
    _CACHE[session["id"]] = (arquivo.filename, df)
    return redirect(url_for("inicio"))


@app.post("/exemplo")
def exemplo():
    _dados_da_sessao()
    _CACHE[session["id"]] = (
        "exemplo_financas.csv (fictício)", carregar_financas(CSV_EXEMPLO)
    )
    return redirect(url_for("inicio"))


if __name__ == "__main__":
    print("Agente Analista de Dados em http://127.0.0.1:5000")
    print("Pergunta livre com IA:", "ativa" if llm_disponivel()
          else "modo demonstração (configure LLM_API_KEY no .env)")
    app.run(host="127.0.0.1", port=5000, debug=False)
