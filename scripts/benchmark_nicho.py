"""Inspeção dos canais de referência pela YouTube Data API (o agente do ChatGPT não conseguiu abrir o YouTube).
Grava benchmark/nicho.json e, por canal, um painel com avatar, banner e as miniaturas dos 12 últimos vídeos longos."""
import io
import json
import statistics
import sys
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tronqueira import youtube  # noqa: E402
from tronqueira.metricas import _segundos  # noqa: E402

CANAIS = [  # (nº, grupo, id ou @handle) — lista da PESQUISA_IDENTIDADE.md, seção 4
    (1, 1, 'UC19TlfObEff4Qea3BUGQTcQ'), (2, 1, 'UC4cFI1WzyhEB0sQSjSuyQQg'), (3, 1, 'UCDmD_ZufszaPxlPPKf-5u6g'),
    (4, 1, 'UCG568P7oxLPt4Npunh8RDfQ'), (5, 1, 'UC7JnnUQxXECcCnEgH80ekIA'), (6, 1, 'UCrgrVXYR0jc4m3rJ0n31t3w'),
    (7, 1, 'UCWS3zYgt5HsuUuV0fZ1fPMg'), (8, 1, 'UCaB6egBOL5vrLSOSTTK2pVw'), (9, 1, 'UC_yKAIoCJ2i5yfyFaWD4yxA'),
    (10, 2, 'UCTVabUL_9mRJkz6Mkdjmclg'), (11, 2, 'UCw-oDrTDQ0JV6-87PUkcTDA'), (12, 2, 'UCSZOJM7WA4p_RsoweVv2VnQ'),
    (13, 2, 'UCYP2sVnRr-F1SwY5_b_tvqg'), (14, 3, '@seeuinhistory'), (15, 3, '@overlysarcasticproductions')]
SAIDA = Path('benchmark')


def baixar(url):
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return Image.open(io.BytesIO(r.read())).convert('RGB')
    except Exception:   # noqa: BLE001
        return None


def canal(tk, ref):
    p = {'part': 'snippet,statistics,brandingSettings,contentDetails'}
    p['forHandle' if ref.startswith('@') else 'id'] = ref
    r = youtube.get(f'{youtube.API}/channels', p, tk).get('items') or []
    return r[0] if r else None


def ultimos_longos(tk, uploads, n=12):
    ids, pagina, longos = [], None, []
    for _ in range(6):                       # até 300 envios
        q = {'part': 'contentDetails', 'playlistId': uploads, 'maxResults': 50}
        if pagina:
            q['pageToken'] = pagina
        r = youtube.get(f'{youtube.API}/playlistItems', q, tk)
        ids = [i['contentDetails']['videoId'] for i in r.get('items', [])]
        if ids:
            v = youtube.get(f'{youtube.API}/videos', {'part': 'snippet,contentDetails,statistics', 'id': ','.join(ids)}, tk)
            for x in v.get('items', []):
                d = _segundos(x['contentDetails'].get('duration'))
                if d > 180:
                    longos.append({'id': x['id'], 'titulo': x['snippet']['title'], 'publicado': x['snippet']['publishedAt'][:10],
                                   'duracao_s': d, 'views': int(x['statistics'].get('viewCount', 0)),
                                   'miniatura': (x['snippet']['thumbnails'].get('medium') or {}).get('url')})
        pagina = r.get('nextPageToken')
        if len(longos) >= n or not pagina:
            break
    longos.sort(key=lambda x: x['publicado'], reverse=True)
    return longos[:n]


def painel(nome, c, longos, destino):
    W = 4 * 330 + 50
    img = Image.new('RGB', (W, 260 + 3 * 200 + 40), (18, 18, 18))
    d = ImageDraw.Draw(img)
    av = baixar(c['snippet']['thumbnails'].get('high', {}).get('url', ''))
    if av:
        img.paste(av.resize((160, 160)), (10, 10)); img.paste(av.resize((48, 48)), (180, 120)); img.paste(av.resize((32, 32)), (240, 136))
    ban = (c.get('brandingSettings', {}).get('image') or {}).get('bannerExternalUrl')
    b = baixar(ban + '=w1060') if ban else None
    if b:
        img.paste(b.resize((1060, int(1060 * b.height / b.width)) if b.width else b).crop((0, 0, 1060, 175)), (300, 10))
    d.text((10, 200), f"{nome} — {c['statistics'].get('subscriberCount', '?')} inscritos", fill=(255, 255, 255))
    for k, v in enumerate(longos):
        t = baixar(v['miniatura']) if v.get('miniatura') else None
        x, y = 10 + (k % 4) * 330, 230 + (k // 4) * 200
        if t:
            img.paste(t.resize((320, 180)), (x, y))
        d.text((x, y + 182), f"{v['views']:,} views · {v['publicado']}".replace(',', '.'), fill=(220, 220, 220))
    img.save(destino, quality=88)


def main():
    SAIDA.mkdir(exist_ok=True)
    tk = youtube.token()
    out = []
    for n, g, ref in CANAIS:
        c = canal(tk, ref)
        if not c:
            out.append({'n': n, 'grupo': g, 'ref': ref, 'erro': 'canal não encontrado'}); continue
        longos = ultimos_longos(tk, c['contentDetails']['relatedPlaylists']['uploads'])
        views = [v['views'] for v in longos]
        item = {'n': n, 'grupo': g, 'ref': ref, 'nome': c['snippet']['title'], 'handle': c['snippet'].get('customUrl'),
                'inscritos': c['statistics'].get('subscriberCount'), 'videos': c['statistics'].get('videoCount'),
                'banner': bool((c.get('brandingSettings', {}).get('image') or {}).get('bannerExternalUrl')),
                'longo_mais_recente': longos[0]['publicado'] if longos else None,
                'mediana_12_longos': statistics.median(views) if views else None, 'n_longos': len(longos),
                'duracao_mediana_min': round(statistics.median([v['duracao_s'] for v in longos]) / 60, 1) if longos else None,
                'longos': longos}
        out.append(item)
        painel(item['nome'], c, longos, SAIDA / f'painel_{n:02d}.jpg')
        print(n, item['nome'], item['inscritos'], item['mediana_12_longos'], item['longo_mais_recente'], flush=True)
    (SAIDA / 'nicho.json').write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
