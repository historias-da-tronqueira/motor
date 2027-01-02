"""Sobe e agenda uma maratona (scripts/maratona.py) no canal. Fica fora do calendário dos episódios de propósito: não
ocupa a vaga das 19h, não gera Short e não entra no podcast.

    publicar_maratona.py MA-0001 2026-12-26T00:00:00Z

O motor monta o vídeo na hora, a partir dos releases dos episódios. Título, descrição (com {capitulos}), tags, lista de
episódios e capa ficam em data/maratonas/<MA>/ (metadados.json e thumbnail_1.jpg).
O registro em docs/maratonas.json impede um segundo envio."""
import json
import re
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / 'scripts'))
from tronqueira import pausa, youtube  # noqa: E402
import coletanea  # noqa: E402
from maratona import montar  # noqa: E402
from publicar_longo import ja_no_canal  # noqa: E402

REGISTRO = RAIZ / 'docs' / 'maratonas.json'
DADOS = RAIZ / 'data' / 'maratonas'


def publicar(ma: str, quando: str, registro: Path = REGISTRO, yt=youtube, montar=montar, ja=ja_no_canal,
             dados: Path = DADOS, montar_cenas=coletanea.montar) -> dict:
    if not re.fullmatch(r'MA-\d{4}', ma) or not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ', quando):
        raise SystemExit('uso: publicar_maratona.py MA-0001 AAAA-MM-DDTHH:MM:SSZ')
    feitas = json.loads(registro.read_text(encoding='utf-8')) if registro.exists() else []
    if any(m['id'] == ma for m in feitas):
        raise SystemExit(f'{ma} já foi enviada')
    meta = json.loads((dados / ma / 'metadados.json').read_text(encoding='utf-8'))
    capa = dados / ma / 'thumbnail_1.jpg'
    if not capa.exists():
        raise SystemExit(f'{ma} sem capa')
    vid = ja(yt.token_do_canal(), meta['titulo'])
    with tempfile.TemporaryDirectory() as tmp:
        if not vid:
            if meta.get('historias'):       # coletânea com as cenas; sem o campo, maratona de tela escura
                montar_cenas(meta['historias'], Path(tmp), Path(tmp) / 'baixados')
            else:
                montar(meta['episodios'], Path(tmp), Path(tmp) / 'baixados')
            meta['descricao'] = meta['descricao'].replace(
                '{capitulos}', (Path(tmp) / 'capitulos.txt').read_text(encoding='utf-8').strip())
            tk = yt.token_do_canal()        # a montagem leva uns 30 min; o token é renovado antes do envio
            vid = yt.enviar_video(tk, Path(tmp) / 'maratona.mp4', yt.corpo_do_video(meta, quando))
        item = {'id': ma, 'youtube_video_id': vid, 'publicar_em': quando, 'titulo': meta['titulo'],
                'episodios': meta['episodios']}
        feitas.append(item)             # gravado antes da miniatura: um erro nela não pode causar segundo envio
        registro.write_text(json.dumps(feitas, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
        yt.enviar_miniatura(yt.token_do_canal(), vid, capa)
    print(json.dumps(item, ensure_ascii=False))
    return item


if __name__ == '__main__':
    pausa.parar_se_pausado('publicar_maratona')
    publicar(sys.argv[1], sys.argv[2])
