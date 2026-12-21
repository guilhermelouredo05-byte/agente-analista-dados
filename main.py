"""Agente Analista de Dados — ponto de entrada (Etapa 1).

Uso:
    python main.py                # usa dados/exemplo_financas.csv
    python main.py outro.csv      # usa o CSV informado
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from analista.analises import ANALISES_FIXAS  # noqa: E402
from analista.dados import carregar_financas  # noqa: E402
from analista.resultado import Resultado  # noqa: E402

CSV_PADRAO = Path(__file__).parent / "dados" / "exemplo_financas.csv"


def mostrar(r: Resultado) -> None:
    print("=" * 60)
    print(f"PERGUNTA: {r.pergunta}\n")
    print(r.resposta)
    if r.tabela is not None:
        print()
        print(r.tabela.to_string(index=False, float_format=lambda v: f"{v:.2f}"))
    print(f"\nCÓDIGO ({r.linguagem}):")
    print(r.codigo)
    print()


def main() -> int:
    caminho = Path(sys.argv[1]) if len(sys.argv) > 1 else CSV_PADRAO

    try:
        df = carregar_financas(caminho)
        resultados = [analise(df) for analise in ANALISES_FIXAS]
    except (FileNotFoundError, ValueError) as erro:
        print(f"Erro: {erro}")
        return 1

    print("AGENTE ANALISTA DE DADOS — Etapa 1 (sem IA, perguntas fixas)")
    print(f"Arquivo: {caminho.name} | {len(df)} lançamentos\n")
    for r in resultados:
        mostrar(r)

    print("=" * 60)
    print("Pergunta livre e interface web: python app.py")
    print("(sem chave de LLM, roda em modo demonstração rotulado)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
