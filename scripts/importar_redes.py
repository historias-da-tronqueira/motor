"""Grava no banco de estado as fotografias das outras redes trazidas pela tarefa agendada de coleta.

    importar_redes.py --banco estado/tronqueira.db --dia AAAA-MM-DD --arquivo dados.json
O JSON é uma lista de registros (tronqueira/aprendizado.importar descreve os campos).
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import aprendizado as A  # noqa: E402


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--banco', required=True)
    a.add_argument('--dia', required=True)
    a.add_argument('--arquivo', required=True)
    args = a.parse_args()
    dados = json.loads(Path(args.arquivo).read_text(encoding='utf-8'))
    if not isinstance(dados, list):
        raise SystemExit('o JSON precisa ser uma lista de registros')
    con = sqlite3.connect(args.banco)
    n = A.importar(con, dados, args.dia)
    por = {}
    for r in dados:
        por[r.get('plataforma')] = por.get(r.get('plataforma'), 0) + 1
    print(f'{n} fotografias gravadas em {args.dia}: {por}')


if __name__ == '__main__':
    main()
