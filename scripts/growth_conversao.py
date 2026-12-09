"""GROWTH-01.4: planejar e avaliar offline, somente arquivos locais novos."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tronqueira import growth_conversao as G  # noqa: E402


def ler(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def gravar(p, obj):
    with Path(p).open("x", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    s = p.add_subparsers(dest="acao", required=True)
    q = s.add_parser("planejar")
    q.add_argument("--entrada", required=True)
    q.add_argument("--saida", required=True)
    q = s.add_parser("previa")
    for k in ("plano", "publication-id", "titulo-corte", "titulo-longo", "saida"):
        q.add_argument("--" + k, required=True)
    q.add_argument("--video-pai")
    q = s.add_parser("avaliar")
    for k in ("plano", "recibos", "snapshots", "coortes", "saida"):
        q.add_argument("--" + k, required=True)
    a = p.parse_args()
    if a.acao == "planejar":
        gravar(a.saida, G.planejar(ler(a.entrada)))
    elif a.acao == "previa":
        gravar(a.saida, G.preparar_publicacao(ler(a.plano), a.publication_id,
                                            a.titulo_corte, a.titulo_longo, a.video_pai))
    else:
        plano = ler(a.plano)
        gravar(a.saida, {"kind": plano["kind"], "plan_sha256": plano["plan_sha256"],
                       "social": G.avaliar_social(plano, ler(a.recibos), ler(a.snapshots)),
                       "economia": G.avaliar_economia(plano, ler(a.coortes)),
                       "autoriza_publicacao": False})


if __name__ == "__main__":
    main()
