"""Importacao offline de evidencias GROWTH-01.1. Simulacao por padrao."""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tronqueira import growth as G  # noqa: E402


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--arquivo", required=True)
    p.add_argument("--banco", help="banco local de quarentena (somente com --aplicar)")
    p.add_argument("--aplicar", action="store_true")
    a = p.parse_args()
    if a.aplicar != bool(a.banco):
        p.error("--aplicar e --banco devem ser usados juntos")
    lote = json.loads(Path(a.arquivo).read_text(encoding="utf-8"))
    r = G.resumo(lote)
    if a.aplicar:
        with sqlite3.connect(a.banco) as con:
            r["novos_registros"] = G.importar(con, lote)
    else:
        r["modo"] = "simulacao"
    print(json.dumps(r, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
