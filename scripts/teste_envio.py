"""Teste real do envio (P8): sobe um vídeo de 10 s com miniatura e legenda, confere e apaga.
Antes da auditoria o YouTube trava o vídeo como privado; por isso ele é apagado no fim."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tronqueira import youtube  # noqa: E402

p = Path(tempfile.mkdtemp())
subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=0x1d1a17:s=1920x1080:d=10',
                '-f', 'lavfi', '-i', 'sine=frequency=220:duration=10', '-vf',
                "drawtext=text='Teste do Tronqueira Publicador':fontcolor=white:fontsize=64:x=(w-tw)/2:y=(h-th)/2",
                '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(p / 'video_1080p.mp4')], check=True)
subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=0x8c1c13:s=1280x720', '-frames:v', '1',
                str(p / 'thumbnail_1.jpg')], check=True)
(p / 'legendas.srt').write_text('1\n00:00:00,500 --> 00:00:04,000\nTeste do Tronqueira Publicador.\n', encoding='utf-8')
(p / 'metadados.json').write_text(json.dumps({'titulo': 'Teste técnico (será apagado)', 'descricao': 'Teste do envio pela API.',
                                              'tags': ['teste'], 'thumbnails': ['thumbnail_1.jpg'], 'legenda': 'legendas.srt'}))
youtube.ENVIO_LIBERADO = True  # só neste teste
tk = youtube.token()
r = youtube.publicar_episodio(p, tk=tk)
print('ENVIADO', r, flush=True)
v = youtube.get(f'{youtube.API}/videos', {'part': 'status,snippet', 'id': r['video_id']}, tk)['items'][0]
print('STATUS', json.dumps(v['status'], ensure_ascii=False))
caps = youtube.get(f'{youtube.API}/captions', {'part': 'snippet', 'videoId': r['video_id']}, tk)
print('LEGENDAS', [c['snippet']['language'] for c in caps.get('items', [])])
d = requests.delete(f'{youtube.API}/videos', params={'id': r['video_id']}, headers={'Authorization': f'Bearer {tk}'}, timeout=60)
print('APAGADO', d.status_code)
