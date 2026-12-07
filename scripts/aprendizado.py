"""Monta a tabela de características dos vídeos publicados e imprime o resumo do aprendizado.

Roda no workflow Métricas, depois da coleta, no mesmo banco de estado. Fontes: docs/calendario_lancamento.json
(longos), videos_canal (o que está público no canal), releases midia-EP-* (metadados.json e cortes__cortes.json)
e as tabelas episodes/topics.

    aprendizado.py --banco estado/tronqueira.db [--resumo]
"""
import argparse
import json
import sqlite3
import subprocess
import sys
from collections import Counter
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import aprendizado as A, experimentos as X, shorts  # noqa: E402

from tronqueira.config import repo_dados  # noqa: E402
_cache = {}


def _gh(*args) -> bytes:
    return subprocess.run(['gh', 'api', *args], check=True, capture_output=True).stdout


def asset_json(ep: str, nome: str):
    chave = (ep, nome)
    if chave in _cache:
        return _cache[chave]
    try:
        rel = json.loads(_gh(f'repos/{repo_dados()}/releases/tags/midia-{ep}'))
        aid = next(a['id'] for a in rel.get('assets', []) if a['name'] == nome)
        _cache[chave] = json.loads(_gh('-H', 'Accept: application/octet-stream', f'repos/{repo_dados()}/releases/assets/{aid}'))
    except (subprocess.CalledProcessError, StopIteration, json.JSONDecodeError):
        _cache[chave] = None
    return _cache[chave]


def _norm(t):
    return A._norm((t or '').replace(' #shorts', ''))


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--banco', required=True)
    a.add_argument('--resumo', action='store_true')
    args = a.parse_args()
    con = sqlite3.connect(args.banco)
    con.row_factory = sqlite3.Row
    A.preparar(con)
    X.preparar(con)
    try:
        videos = {r['video_id']: dict(r) for r in con.execute('SELECT * FROM videos_canal')}
    except sqlite3.OperationalError:
        videos = {}
    eps = {r['episode_id']: dict(r) for r in con.execute(
        'SELECT e.*, t.linha, t.protagonista, t.abertura AS t_abertura, t.estrutura AS t_estrutura '
        'FROM episodes e LEFT JOIN topics t USING(pauta_id)')}
    cal = json.loads((RAIZ / 'docs' / 'calendario_lancamento.json').read_text(encoding='utf-8'))
    # Shorts: pela chave gravada como tag no envio; os antigos, sem tag, pelo título só quando ele é único (S11-13/14)
    try:
        chaves = {r['chave']: r['video_id'] for r in con.execute('SELECT video_id, chave FROM shorts_chaves')}
    except sqlite3.OperationalError:
        chaves = {}
    com_chave = set(chaves.values())
    sem_chave = [v for v in videos.values() if v.get('short') and v['video_id'] not in com_chave]
    contagem = Counter(_norm(v['titulo']) for v in sem_chave)
    por_titulo = {_norm(v['titulo']): v for v in sem_chave if contagem[_norm(v['titulo'])] == 1}
    n_l = n_s = 0
    for c in cal:
        ep_id, vid = c['episodio'], c.get('youtube_video_id')
        ep = eps.get(ep_id)
        if not ep or not vid:
            continue
        meta = asset_json(ep_id, 'metadados.json') or {}
        if vid in videos:
            num, _ = X.ultima_troca(con, vid)
            fams = meta.get('thumbnails_familias') or []
            A.salvar(con, A.montar_longo(ep, meta, videos[vid], fams[num - 1] if len(fams) >= num else None))
            n_l += 1
        cortes = asset_json(ep_id, 'cortes__cortes.json') or []
        roteiro = asset_json(ep_id, 'roteiro.json') or {}
        total = len(roteiro.get('blocos') or []) or None
        titulos_do_ep = Counter(_norm(c.get('titulo')) for c in cortes)
        for i, corte in enumerate(cortes, start=1):
            v = videos.get(chaves.get(shorts.chave_short(ep_id, i)))
            if not v and titulos_do_ep[_norm(corte.get('titulo'))] == 1:
                v = por_titulo.get(_norm(corte.get('titulo')))
            if v:
                A.salvar(con, A.montar_short(ep, corte, i, total, v, meta))
                n_s += 1
    con.commit()
    print(f'características: {n_l} longos e {n_s} Shorts atualizados', flush=True)
    if args.resumo:
        from tronqueira.config import registrar
        registrar('\n'.join(A.resumo(con)), 'resumo do aprendizado: só no repositório dos dados')


if __name__ == '__main__':
    main()
