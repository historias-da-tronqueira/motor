"""Homologação local: lote descritivo e portões; não acessa rede nem banco real."""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tronqueira import homologacao_growth as H  # noqa: E402


def ler(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--candidate-sha", required=True)
    p.add_argument("--evidencias", required=True)
    p.add_argument("--lote")
    p.add_argument("--saida", required=True)
    a = p.parse_args()
    r = H.conferir(a.candidate_sha, ler(a.evidencias))
    if a.lote:
        with sqlite3.connect(":memory:") as con:
            r["historico"] = H.conferir_historico(ler(a.lote), con)
    with Path(a.saida).open("x", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")


if __name__ == "__main__":
    main()
