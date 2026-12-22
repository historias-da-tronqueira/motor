"""Sobe e agenda uma maratona (scripts/maratona.py) no canal. Fica fora do calendário dos episódios de propósito: não
ocupa a vaga das 19h, não gera Short e não entra no podcast.

    publicar_maratona.py MA-0001 2026-12-26T00:00:00Z

Lê do release midia-<MA>: maratona.mp4, metadados.json (titulo, descricao, tags) e thumbnail_1.jpg.
O registro em docs/maratonas.json impede um segundo envio."""
import json
import re
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / 'scripts'))
from tronqueira import youtube  # noqa: E402
from completar_envio import baixar  # noqa: E402
from publicar_longo import ja_no_canal  # noqa: E402

REGISTRO = RAIZ / 'docs' / 'maratonas.json'


def publicar(ma: str, quando: str, registro: Path = REGISTRO, yt=youtube, baixar=baixar, ja=ja_no_canal) -> dict:
    if not re.fullmatch(r'MA-\d{4}', ma) or not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ', quando):
        raise SystemExit('uso: publicar_maratona.py MA-0001 AAAA-MM-DDTHH:MM:SSZ')
    feitas = json.loads(registro.read_text(encoding='utf-8')) if registro.exists() else []
    if any(m['id'] == ma for m in feitas):
        raise SystemExit(f'{ma} já foi enviada')
    tk = yt.token_do_canal()
    with tempfile.TemporaryDirectory() as tmp:
        meta = json.loads(baixar(ma, 'metadados.json', tmp).read_text(encoding='utf-8'))
        vid = ja(tk, meta['titulo'])
        if not vid:
            vid = yt.enviar_video(tk, baixar(ma, 'maratona.mp4', tmp), yt.corpo_do_video(meta, quando))
        item = {'id': ma, 'youtube_video_id': vid, 'publicar_em': quando, 'titulo': meta['titulo'],
                'episodios': meta.get('episodios', [])}
        feitas.append(item)             # gravado antes da miniatura: um erro nela não pode causar segundo envio
        registro.write_text(json.dumps(feitas, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
        yt.enviar_miniatura(tk, vid, baixar(ma, 'thumbnail_1.jpg', tmp))
    print(json.dumps(item, ensure_ascii=False))
    return item


if __name__ == '__main__':
    publicar(sys.argv[1], sys.argv[2])
