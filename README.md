# Agente Analista de Dados

**▶ Demo ao vivo:** https://agente-analista-dados.onrender.com/
(plano gratuito: o primeiro acesso pode demorar ~50s para acordar)

Projeto de portfólio: um agente que recebe um CSV de lançamentos
financeiros, responde perguntas sobre os dados **e mostra a consulta
que usou para responder** — transparência em vez de chute.

> **Estado atual:** publicado no GitHub e no ar como site. Análises
> fixas com pandas, pergunta livre com LLM gerando SQL executado numa
> caixa trancada somente-leitura, e interface web Flask. Sem chave de
> LLM, a pergunta livre roda em **modo demonstração rotulado**
> (análises fixas, sem fingir IA); com chave, a IA responde de verdade.

## Como rodar

Requer Python 3.10+.

```bash
pip install -r requirements.txt
python app.py        # interface web em http://127.0.0.1:5000
python main.py       # ou as análises fixas no terminal
```

Os dois usam o CSV de demonstração (`dados/exemplo_financas.csv`,
dados fictícios). Na interface dá para enviar outro CSV no mesmo
formato; no terminal: `python main.py caminho/para/seu.csv`.

## Pergunta livre: modo demonstração × com chave

**Sem chave (padrão):** a pergunta livre casa com a análise fixa mais
próxima (total por mês, maior gasto, média mensal) e a resposta vem
rotulada como demonstração. Pergunta fora disso explica como ligar a
IA. Nenhuma IA é fingida.

**Com chave:** copie `.env.example` para `.env` e preencha:

```bash
LLM_API_KEY=sua-chave
LLM_BASE_URL=https://api.openai.com/v1   # ou outro provedor compatível
LLM_MODEL=gpt-4o-mini
```

Qualquer provedor compatível com a API da OpenAI (`chat/completions`)
funciona — inclusive tiers gratuitos como o da Groq
(`LLM_BASE_URL=https://api.groq.com/openai/v1`). O `.env` fica fora do
Git. O prompt enviado ao LLM leva **só o esquema da tabela e exemplos
pergunta→SQL — nunca o CSV nem linhas dele**.

## Formato do CSV

Colunas: `data,descricao,categoria,tipo,valor`

- `data` no formato `AAAA-MM-DD`
- `tipo` é `receita` ou `despesa`
- `valor` sempre positivo (quem diz se entrou ou saiu é o `tipo`)

```csv
data,descricao,categoria,tipo,valor
2026-08-03,Salário,Receita,receita,2100.00
2026-08-05,Aluguel,Moradia,despesa,850.00
```

CSV antigo sem a coluna `tipo` (valor negativo = gasto) também é
aceito e convertido na leitura.

## O que ele responde

Análises fixas (gabarito, sem IA):

1. Qual o total gasto por mês?
2. Qual foi o maior gasto?
3. Qual a média mensal de gastos?

Pergunta livre (com chave): qualquer pergunta sobre os lançamentos —
o LLM traduz para **um único SELECT SQLite** (nunca Python, nada de
`exec`/`eval`), o SQL roda na caixa trancada e é exibido junto da
resposta. Se o SQL falhar ou for bloqueado, o erro volta ao LLM para
corrigir (até 2 retries); se continuar bloqueado, a resposta diz isso
— nenhum número é inventado.

## Segurança do SQL gerado por IA

Travas em camadas (`src/analista/sql_seguro.py`):

1. Só uma instrução, começando com `SELECT` ou `WITH`, sem comentários.
2. `PRAGMA query_only = ON` na conexão.
3. Autorizador do SQLite: só leitura na tabela `lancamentos` (e nas
   CTEs da própria consulta) e funções de uma whitelist — `DELETE`
   disfarçado de `WITH`, `ATTACH`, `PRAGMA`, ler `sqlite_master` e
   `load_extension` são negados pelo próprio banco.
4. Timeout de 2s via progress handler (consulta pesada é abortada).
5. Limite de 100 linhas devolvidas.

## Testes

```bash
python -m unittest discover -s tests -v
```

23 testes: gabarito SQL batendo com o pandas, ataques bloqueados com
dados intactos, agente com LLM falso (SQL válido, SQL perigoso
barrado, retry com erro devolvido, prompt sem o CSV), modo
demonstração sem chave e rotas da interface Flask (página, pergunta,
upload válido e inválido).

## Estrutura

```
agente-analista-dados/
├── app.py                      # interface web Flask (Etapa 3)
├── main.py                     # análises fixas no terminal
├── requirements.txt
├── .env.example                # modelo de configuração do LLM
├── dados/
│   └── exemplo_financas.csv    # dados fictícios de demonstração
├── src/analista/
│   ├── resultado.py            # objeto único de resposta
│   ├── dados.py                # leitura e validação do CSV
│   ├── analises.py             # as 3 perguntas fixas (gabarito)
│   ├── sql_seguro.py           # executor SQL somente-leitura
│   └── agente.py               # pergunta livre: LLM -> SQL -> caixa trancada
└── tests/
    ├── test_sql_seguro.py      # gabarito SQL + ataques bloqueados
    ├── test_agente.py          # LLM falso, retry, modo demonstração
    └── test_app.py             # rotas da interface
```

## Próximos passos

- **Etapa 4 — Publicação:** README final com prints e repo público.
- Gráfico mais rico na interface e histórico de perguntas na sessão.

## Observações

- Os dados de exemplo são fictícios; nenhum dado financeiro real
  entra neste repositório.
- Uploads ficam só na memória da sessão; nada é gravado em disco.
