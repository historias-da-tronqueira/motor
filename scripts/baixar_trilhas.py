"""Candidatas a trilha (Freesound, só CC0) e a prova de escuta com a voz do canal por cima.

Para cada clima, busca as 3 faixas CC0 mais baixadas entre as relevantes (1 a 10 min, sem voz cantada), baixa a
prévia, normaliza e corta 3 minutos com fade. A prova de escuta de cada candidata tem 35 s: a narração do piloto
por cima da trilha, já com a trilha abaixando sob a voz como no vídeo, para julgar do jeito que vai soar.

Uso: python scripts/baixar_trilhas.py --saida trilhas --voz piloto2/voz/ato2.wav
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

API = 'https://freesound.org/apiv2/search/'
CLIMAS = {
    'suspense': 'dark ambient drone',
    'misterio': 'mysterious ambient pad atmosphere',
    'tensao': 'dark cinematic tension underscore',
    'melancolia': 'sad ambient piano pad',
}
PROIBIDAS = {'voice', 'vocal', 'vocals', 'singing', 'song', 'speech', 'talking', 'lyrics', 'choir'}
ALVO_LUFS = -24


def buscar(chave, texto):
    params = {'query': texto, 'filter': 'license:"Creative Commons 0" duration:[60 TO 600]',
              'fields': 'id,name,username,license,duration,num_downloads,avg_rating,previews,url,tags',
              'sort': 'downloads_desc', 'page_size': 30, 'token': chave}
    with urllib.request.urlopen(API + '?' + urllib.parse.urlencode(params), timeout=60) as r:
        res = json.load(r)['results']
    return [s for s in res if s['license'].endswith('/zero/1.0/') and not PROIBIDAS & {t.lower() for t in s.get('tags', [])}][:3]


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--saida', default='trilhas')
    a.add_argument('--voz', required=True)
    args = a.parse_args()
    chave = os.environ.get('FREESOUND_API_KEY') or sys.exit('defina FREESOUND_API_KEY')
    saida = Path(args.saida)
    (saida / 'faixas').mkdir(parents=True, exist_ok=True)
    (saida / 'provas').mkdir(parents=True, exist_ok=True)
    creditos = {}
    for clima, texto in CLIMAS.items():
        for n, s in enumerate(buscar(chave, texto), 1):
            nome = f'{clima}_{n}'
            bruto = saida / f'{nome}.bruto.mp3'
            urllib.request.urlretrieve(s['previews']['preview-hq-mp3'], bruto)
            faixa = saida / 'faixas' / f'{nome}.mp3'
            subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', str(bruto), '-t', '180', '-af',
                            f'loudnorm=I={ALVO_LUFS}:TP=-2:LRA=11,afade=t=in:d=2,areverse,afade=t=in:d=3,areverse',
                            '-ar', '48000', '-ac', '2', '-b:a', '160k', str(faixa)], check=True)
            bruto.unlink()
            # prova: 35 s de voz sobre a trilha, com a mesma mistura do render (trilha a 0,25 e abaixando sob a voz)
            subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', args.voz, '-stream_loop', '-1', '-i', str(faixa),
                            '-filter_complex',
                            '[0:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:35,asplit=2[v1][v2];'
                            '[1:a]volume=0.25[m];[m][v1]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400[md];'
                            '[v2][md]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5[a]',
                            '-map', '[a]', '-b:a', '128k', str(saida / 'provas' / f'{nome}.mp3')], check=True)
            creditos[nome] = {'freesound_id': s['id'], 'nome': s['name'], 'autor': s['username'], 'url': s['url'],
                              'licenca': s['license'], 'duracao_original_s': s['duration'], 'downloads': s['num_downloads'],
                              'busca': texto}
            print(f"{nome}: {s['name']} · {s['username']} · {s['duration']:.0f} s · {s['num_downloads']} downloads", flush=True)
            time.sleep(1.1)
    (saida / 'CREDITOS.json').write_text(json.dumps(creditos, ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
