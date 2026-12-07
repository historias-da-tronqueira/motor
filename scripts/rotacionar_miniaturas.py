"""T1: rotação diária das miniaturas dos longos (docs/experimentos.json, tronqueira/experimentos.py).

Roda depois da coleta de métricas, no mesmo banco de estado. Para cada longo do calendário com vídeo no YouTube:
calcula a miniatura do dia; se for diferente da última aplicada, sobe pelo thumbnails.set (50 unidades de cota)
e registra a troca. Ao fechar uma janela, grava as impressões e o CTR dela.

    rotacionar_miniaturas.py --banco estado/tronqueira.db [--simular]
"""
import argparse
import json
import sqlite3
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import experimentos as X, youtube  # noqa: E402

from tronqueira.alcance_miniaturas import AlcanceMiniaturas  # noqa: E402

from tronqueira.config import registrar, repo_dados  # noqa: E402


def _gh(*args) -> bytes:
    return subprocess.run(['gh', 'api', *args], check=True, capture_output=True).stdout


def assets(ep: str) -> dict:
    try:
        rel = json.loads(_gh(f'repos/{repo_dados()}/releases/tags/midia-{ep}'))
    except subprocess.CalledProcessError:
        return {}
    return {a['name']: a['id'] for a in rel.get('assets', [])}


def baixar(asset_id: int, destino: Path) -> Path:
    destino.write_bytes(_gh('-H', 'Accept: application/octet-stream', f'repos/{repo_dados()}/releases/assets/{asset_id}'))
    return destino


def gravar_janela(con, alcance, vid, var, numero, familia, estreia, hoje, simular=False):
    ini, fim = X.janela(estreia, var)
    if hoje < fim + timedelta(days=2):          # atraso do Analytics
        return
    if con.execute('SELECT 1 FROM miniaturas_janelas WHERE video_id=? AND variante=?', (vid, var)).fetchone():
        return
    medidas = alcance.janela(vid, ini, fim)
    if medidas is None:
        print(f'JANELA {vid} {var}: aguardando relatório de alcance completo', flush=True)
        return
    if simular:                                  # simulação só lê (auditoria S09-20/S12-16)
        registrar(f'JANELA {vid} {var} miniatura {numero}: {medidas} (simulação, não gravada)',
                  f'JANELA {vid} {var} miniatura {numero}: medida lida (simulação, não gravada)')
        return
    con.execute('INSERT INTO miniaturas_janelas VALUES (?,?,?,?,?,?,?,?)',
                (vid, var, numero, familia, ini.isoformat(), fim.isoformat(),
                 *medidas))
    registrar(f'JANELA {vid} {var} miniatura {numero}: impressões e CTR {medidas}',
              f'JANELA {vid} {var} miniatura {numero}: impressões e CTR gravados no banco')


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--banco', required=True)
    a.add_argument('--simular', action='store_true')
    args = a.parse_args()
    con = sqlite3.connect(args.banco)
    X.preparar(con)
    hoje = datetime.now(ZoneInfo('America/Sao_Paulo')).date()
    cal = sorted((c for c in json.loads((RAIZ / 'docs' / 'calendario_lancamento.json').read_text(encoding='utf-8'))
                  if c.get('youtube_video_id')), key=lambda c: c['data'])
    tk = youtube.token_do_canal()
    alcance = AlcanceMiniaturas(tk)
    for pos, c in enumerate(cal):
        ep, vid, estreia = c['episodio'], c['youtube_video_id'], date.fromisoformat(c['data'])
        if (hoje - estreia).days > X.DIA_DECISAO + 30:
            continue
        nomes = assets(ep)
        numeros = sorted(int(n[10:-4]) for n in nomes if n.startswith('thumbnail_') and n.endswith('.jpg'))
        familias = {}
        if 'metadados.json' in nomes:
            with tempfile.TemporaryDirectory() as t:
                meta = json.loads(baixar(nomes['metadados.json'], Path(t) / 'm.json').read_text(encoding='utf-8'))
            familias = {i + 1: f for i, f in enumerate(meta.get('thumbnails_familias') or [])}
        if len(numeros) >= 2 and numeros[:2] == [1, 2]:
            o = X.ordem(pos)
            for var in ('A', 'B'):
                gravar_janela(con, alcance, vid, var, o[var], familias.get(o[var]), estreia, hoje, args.simular)
        janelas = {var: {'numero': n, 'impressoes': i, 'ctr': r} for var, n, i, r in con.execute(
            'SELECT variante, numero, impressoes, ctr FROM miniaturas_janelas WHERE video_id=?', (vid,))}
        n_validas = len(numeros) if numeros[:2] == [1, 2] else 1
        p = X.plano(pos, estreia, hoje, n_validas, janelas)
        atual, _ = X.ultima_troca(con, vid)
        print(f'{ep} {vid} estreia {estreia} dia {(hoje - estreia).days}: miniaturas {numeros}, '
              f'fase {p["fase"]}, mostra {atual} → deve mostrar {p["numero"]}', flush=True)
        if p['numero'] == atual:
            continue
        if args.simular:
            continue
        with tempfile.TemporaryDirectory() as t:
            arq = baixar(nomes[f"thumbnail_{p['numero']}.jpg"], Path(t) / 'm.jpg')
            youtube.enviar_miniatura(tk, vid, arq)
        con.execute('INSERT INTO miniaturas_trocas VALUES (?,?,?,?,?)',
                    (vid, ep, p['numero'], p['fase'], datetime.now(ZoneInfo('UTC')).isoformat()))
        con.commit()
        print(f'TROCADA {ep} {vid} → miniatura {p["numero"]} ({p["fase"]})', flush=True)
    con.commit()


if __name__ == '__main__':
    main()
