"""Títulos e descrições em espanhol e inglês nos vídeos que ainda não têm (decisão de 28/11/2026)."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tronqueira import db, localizacao, youtube  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--banco', required=True)
ap.add_argument('--maximo', type=int, default=40)
a = ap.parse_args()
con = db.conectar(a.banco)
print(json.dumps(localizacao.rodar(con, youtube.token_do_canal(), a.maximo), ensure_ascii=False, indent=1))
