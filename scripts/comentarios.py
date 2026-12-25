"""Comentários do YouTube pelo próprio canal (escopo youtube.force-ssl). Política: docs/COMENTARIOS.md.

    comentarios.py listar [--dias 14]          → comentarios.json: comentários de terceiros sem resposta do canal
    comentarios.py responder dados.json        → [{"parent_id": ..., "texto": ...}]  (máx. 20, 300 caracteres)
    comentarios.py perguntar dados.json        → [{"video_id": ..., "texto": ...}]   (comentário do canal no vídeo)
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import pausa, resposta_publica, youtube  # noqa: E402

CANAL = 'UCePukwDVZTfDIVCHhbu0Lgg'
MAX_RESPOSTAS = 20
MAX_CHARS = 300


def _req():
    import requests
    return requests


def listar(dias: int = 14) -> list:
    rq = _req()
    tk = youtube.token_do_canal()
    h = {'Authorization': f'Bearer {tk}'}
    desde = datetime.now(timezone.utc) - timedelta(days=dias)
    out, pagina = [], None
    while True:
        p = {'part': 'snippet,replies', 'allThreadsRelatedToChannelId': CANAL, 'maxResults': 100,
             'order': 'time', 'textFormat': 'plainText'}
        if pagina:
            p['pageToken'] = pagina
        r = rq.get(f'{youtube.API}/commentThreads', params=p, headers=h, timeout=60)
        r.raise_for_status()
        j = r.json()
        parar = False
        for t in j.get('items', []):
            top = t['snippet']['topLevelComment']
            s = top['snippet']
            quando = datetime.fromisoformat(s['publishedAt'].replace('Z', '+00:00'))
            if quando < desde:
                parar = True
                break
            autor = (s.get('authorChannelId') or {}).get('value')
            if autor == CANAL:
                continue
            respostas = (t.get('replies') or {}).get('comments', [])
            if any((c['snippet'].get('authorChannelId') or {}).get('value') == CANAL for c in respostas):
                continue
            out.append({'parent_id': top['id'], 'video_id': s.get('videoId'), 'texto': s.get('textDisplay', '')[:1500], 'publicado_em': s['publishedAt'],
                        'curtidas': s.get('likeCount', 0)})
        pagina = j.get('nextPageToken')
        if parar or not pagina:
            break
    return out


def respostas_de_hoje(rq, h, agora=None) -> int:
    """Quantas respostas o canal já deu hoje (dia de Brasília), nas 100 conversas mais recentes: o limite de 20 vale por
    dia, não por execução (S13-08)."""
    hoje = ((agora or datetime.now(timezone.utc)) - timedelta(hours=3)).date()
    r = rq.get(f'{youtube.API}/commentThreads', headers=h, timeout=60, params={
        'part': 'replies', 'allThreadsRelatedToChannelId': CANAL, 'maxResults': 100, 'order': 'time'})
    r.raise_for_status()
    n = 0
    for t in r.json().get('items', []):
        for c in (t.get('replies') or {}).get('comments', []):
            s = c['snippet']
            quando = datetime.fromisoformat(s['publishedAt'].replace('Z', '+00:00')) - timedelta(hours=3)
            n += (s.get('authorChannelId') or {}).get('value') == CANAL and quando.date() == hoje
    return n


def impedimento(rq, h, parent_id: str):
    """Por que não responder: a conversa não é de vídeo do canal (S13-05) ou já tem resposta dele (S13-07)."""
    r = rq.get(f'{youtube.API}/commentThreads', headers=h, timeout=60, params={'part': 'snippet,replies', 'id': parent_id})
    r.raise_for_status()
    itens = r.json().get('items') or []
    if not itens:
        return 'comentário não encontrado'
    if itens[0]['snippet'].get('channelId') != CANAL:
        return 'não é de um vídeo do canal'
    if any((c['snippet'].get('authorChannelId') or {}).get('value') == CANAL
           for c in (itens[0].get('replies') or {}).get('comments', [])):
        return 'o canal já respondeu'
    return None


def responder(itens: list) -> list:
    rq = _req()
    tk = youtube.token_do_canal()
    h = {'Authorization': f'Bearer {tk}'}
    feitos = []
    vagas = max(0, MAX_RESPOSTAS - respostas_de_hoje(rq, h))
    for it in itens[:vagas]:
        texto = (it.get('texto') or '').strip()
        barrado = resposta_publica.checar(texto, MAX_CHARS)          # trava de código antes de publicar (S13-03)
        if not it.get('parent_id') or barrado:
            feitos.append({**it, 'ok': False, 'erro': 'barrado: ' + ('; '.join(barrado) or 'sem parent_id')})
            continue
        porque = impedimento(rq, h, it['parent_id'])
        if porque:
            feitos.append({'parent_id': it['parent_id'], 'ok': True, 'pulado': porque})
            continue
        r = rq.post(f'{youtube.API}/comments', params={'part': 'snippet'}, headers=h, timeout=60,
                    json={'snippet': {'parentId': it['parent_id'], 'textOriginal': texto}})
        feitos.append({'parent_id': it['parent_id'], 'ok': r.ok, 'id': r.json().get('id') if r.ok else None,
                       'erro': None if r.ok else r.text[:300]})
    return feitos


def perguntar(itens: list) -> list:
    rq = _req()
    tk = youtube.token_do_canal()
    h = {'Authorization': f'Bearer {tk}'}
    feitos = []
    for it in itens[:3]:
        texto = (it.get('texto') or '').strip()
        barrado = resposta_publica.checar(texto, resposta_publica.LIMITE_PERGUNTA)
        if not it.get('video_id') or barrado:
            feitos.append({**it, 'ok': False, 'erro': 'barrado: ' + ('; '.join(barrado) or 'sem video_id')})
            continue
        r = rq.post(f'{youtube.API}/commentThreads', params={'part': 'snippet'}, headers=h, timeout=60,
                    json={'snippet': {'videoId': it['video_id'],
                                      'topLevelComment': {'snippet': {'textOriginal': texto}}}})
        feitos.append({'video_id': it['video_id'], 'ok': r.ok, 'id': r.json().get('id') if r.ok else None,
                       'erro': None if r.ok else r.text[:300]})
    return feitos


def main():
    acao = sys.argv[1]
    if acao != 'listar':
        pausa.parar_se_pausado('comentarios')
    if acao == 'listar':
        dias = int(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[2] == '--dias' else 14
        res = listar(dias)
    else:
        itens = json.loads(Path(sys.argv[2]).read_text(encoding='utf-8'))
        res = responder(itens) if acao == 'responder' else perguntar(itens)
    Path('comentarios.json').write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(res, ensure_ascii=False)[:3000])
    if acao != 'listar' and any(not r.get('ok') for r in res):
        raise SystemExit('alguma resposta falhou')


if __name__ == '__main__':
    main()
