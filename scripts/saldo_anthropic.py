"""Saldo estimado da API da Anthropic: última recarga (docs/registros/saldo_anthropic.json) menos o que o livro-caixa
gastou com modelos claude-* desde então. O livro-caixa arredonda para cima e usa câmbio conservador, então o saldo
real tende a ser um pouco maior que o estimado.

python3 scripts/saldo_anthropic.py --banco estado.db   → JSON {saldo_usd, gasto_usd, situacao: ok|avisar|parar}
"""
import argparse
import json
import os
import sqlite3
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument('--banco', required=True)
ap.add_argument('--registro', default=str(Path(__file__).resolve().parent.parent / 'docs/registros/saldo_anthropic.json'))
a = ap.parse_args()
reg = json.loads(Path(a.registro).read_text(encoding='utf-8'))
ultima = max(reg['recargas'], key=lambda r: r['quando'])
cambio = float(os.environ.get('CAMBIO_USD_BRL', '5.60'))
con = sqlite3.connect(a.banco)
centavos = con.execute("""SELECT COALESCE(SUM(CASE WHEN status='ok' THEN cost_cents
                                                  WHEN status IN ('pending','unknown') THEN estimate_cents ELSE 0 END), 0)
                          FROM operations WHERE provider LIKE 'claude-%' AND created_at >= ?""",
                       (ultima['quando'],)).fetchone()[0]
gasto = centavos / 100 / cambio
saldo = round(ultima['usd'] - gasto, 2)
situacao = 'parar' if saldo < reg['parar_usd'] else 'avisar' if saldo < reg['aviso_usd'] else 'ok'
print(json.dumps({'recarga': ultima, 'gasto_usd': round(gasto, 2), 'saldo_usd': saldo, 'situacao': situacao,
                  'episodios_restantes': round(saldo / 0.65, 1)}, ensure_ascii=False))
