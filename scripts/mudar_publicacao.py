"""Muda quando um vídeo do canal vai ao ar, preservando o resto da parte status (o videos.update a substitui inteira).

    mudar_publicacao.py <video_id> agora                    # publica já (público)
    mudar_publicacao.py <video_id> 2026-11-28T15:00:00Z     # agenda (privado com publishAt)
"""
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import youtube  # noqa: E402

CAMPOS = ('license', 'embeddable', 'publicStatsViewable', 'selfDeclaredMadeForKids')


def main():
    import requests
    vid, quando = sys.argv[1], sys.argv[2]
    tk = youtube.token_do_canal()
    h = {'Authorization': f'Bearer {tk}'}
    v = requests.get(f'{youtube.API}/videos', params={'part': 'status', 'id': vid}, headers=h, timeout=60).json()
    if not v.get('items'):
        raise SystemExit(f'vídeo {vid} não está neste canal')
    atual = v['items'][0]['status']
    print('antes:', json.dumps(atual))
    st = {k: atual[k] for k in CAMPOS if k in atual}
    st['containsSyntheticMedia'] = True
    st['selfDeclaredMadeForKids'] = False
    if quando == 'agora':
        st['privacyStatus'] = 'public'
    else:
        st['privacyStatus'] = 'private'
        st['publishAt'] = quando
    r = requests.put(f'{youtube.API}/videos', params={'part': 'status'}, headers=h,
                     json={'id': vid, 'status': st}, timeout=60)
    print(r.status_code, r.text[:400])
    r.raise_for_status()
    depois = requests.get(f'{youtube.API}/videos', params={'part': 'status', 'id': vid}, headers=h, timeout=60).json()
    # a leitura logo depois do update pode ainda devolver o estado antigo (visto em 27/11); confira no Studio
    print('depois:', json.dumps(depois['items'][0]['status']))


if __name__ == '__main__':
    main()
