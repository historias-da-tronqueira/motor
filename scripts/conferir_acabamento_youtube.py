"""Lê os vídeos do calendário e suas legendas sem alterar o canal."""
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import youtube

CANAL = 'UCePukwDVZTfDIVCHhbu0Lgg'


def conferir():
    tk = youtube.token()
    if youtube.meu_canal(tk).get('id') != CANAL:
        raise SystemExit('Canal autenticado divergente')
    agenda = json.loads((RAIZ / 'docs/calendario_lancamento.json').read_text())
    for item in agenda:
        vid = item.get('youtube_video_id')
        if not vid:
            continue
        try:
            videos = youtube.get(f'{youtube.API}/videos', {'part': 'snippet,status,contentDetails', 'id': vid}, tk)['items']
            if len(videos) != 1 or videos[0]['snippet']['channelId'] != CANAL:
                print(vid, 'vídeo sem identidade confirmada')
                continue
            v = videos[0]
            status = v['status']
            print(vid, 'visibilidade', status.get('privacyStatus'), 'publishAt', status.get('publishAt'),
                  'sintético', status.get('containsSyntheticMedia', 'não retornado'),
                  'miniatura personalizada', v['contentDetails'].get('hasCustomThumbnail', 'não retornado'))
            faixas = youtube.get(f'{youtube.API}/captions', {'part': 'snippet', 'videoId': vid}, tk)['items']
            print(vid, 'legendas', [(c['snippet'].get('language'), c['snippet'].get('trackKind'),
                                     c['snippet'].get('status')) for c in faixas])
        except Exception as erro:
            print(vid, 'consulta incompleta', type(erro).__name__, getattr(erro, 'code', ''))


if __name__ == '__main__':
    conferir()
