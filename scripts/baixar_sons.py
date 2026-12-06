"""Monta a biblioteca de sons do catálogo a partir do Freesound (só licença CC0).

Para cada id de data/catalogo_sons.json: busca na API com a chave FREESOUND_API_KEY (variável de
ambiente, nunca no código), escolhe entre os mais relevantes o mais baixado que caiba na duração,
baixa a prévia em MP3 de alta qualidade (pública, não exige OAuth), normaliza o volume e corta.
Saída em <saida>/: ambiente/<id>.mp3, efeito/<id>.mp3 e CREDITOS.json (autor, link e licença de cada som).

Uso: python scripts/baixar_sons.py --saida sons_baixados [--so ambiente/chuva,efeito/trovao]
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

RAIZ = Path(__file__).resolve().parents[1]
API = 'https://freesound.org/apiv2/search/'
SEM = ' -music -song -voice -speech -talking -singing -vocal -loop'

BUSCAS = {
    'ambiente': {
        'noite_mata': 'night forest crickets ambience', 'vento_forte': 'strong wind howling ambience',
        'chuva': 'steady rain ambience', 'tempestade': 'thunderstorm rain ambience',
        'fogo': 'campfire crackling', 'cidade_noite': 'city night ambience distant traffic',
        'estrada': 'night highway ambience', 'interior': 'quiet room clock ticking',
        'multidao': 'crowd murmur walla indoor', 'agua': 'river stream ambience',
        'cemiterio': 'night ambience owl wind',
    },
    'efeito': {
        'fosforo_vela': 'match strike', 'sopro_vela': 'candle blow out', 'trovao': 'thunder clap',
        'tambor_grave': 'deep drum hit', 'porta_rangendo': 'door creak', 'batida_porta': 'door knock',
        'passos_terra': 'footsteps dirt', 'sino': 'church bell distant', 'galo': 'rooster crow',
        'cachorro': 'dog barking distant', 'coruja': 'owl hoot', 'vidro': 'glass break',
        'buzina': 'truck horn', 'motor': 'truck engine start', 'freada': 'tire skid',
        'aplausos': 'applause audience', 'estatica': 'radio static', 'galho': 'branch snap',
        'moedas': 'coins drop', 'corrente': 'chain drag metal',
    },
}
DURACAO = {'ambiente': (20, 300), 'efeito': (0.3, 10)}
CORTE = {'ambiente': 60, 'efeito': 6}
ALVO_LUFS = -23


def buscar(chave, texto, tipo):
    dmin, dmax = DURACAO[tipo]
    params = {'query': texto + SEM, 'filter': f'license:"Creative Commons 0" duration:[{dmin} TO {dmax}]',
              'fields': 'id,name,username,license,duration,num_downloads,avg_rating,previews,url,tags',
              'page_size': 15, 'token': chave}
    with urllib.request.urlopen(API + '?' + urllib.parse.urlencode(params), timeout=60) as r:
        res = json.load(r)['results']
    proibidas = {'music', 'song', 'voice', 'speech', 'vocal', 'singing', 'talking', 'melody'}
    res = [s for s in res if s['license'].endswith('/zero/1.0/') and not proibidas & {t.lower() for t in s.get('tags', [])}]
    return max(res[:10], key=lambda s: s['num_downloads']) if res else None


def preparar(bruto, destino, tipo):
    corte = CORTE[tipo]
    fade = 1.0 if tipo == 'ambiente' else 0.3
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', str(bruto), '-t', str(corte),
                    '-af', f'loudnorm=I={ALVO_LUFS}:TP=-2:LRA=11,afade=t=in:d=0.05,areverse,afade=t=in:d={fade},areverse',
                    '-ar', '48000', '-ac', '2', '-b:a', '160k', str(destino)], check=True)


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--saida', default='sons_baixados')
    a.add_argument('--so', default='')
    args = a.parse_args()
    chave = os.environ.get('FREESOUND_API_KEY')
    if not chave:
        sys.exit('defina FREESOUND_API_KEY (no GitHub: gh secret set FREESOUND_API_KEY)')
    saida = Path(args.saida)
    so = {x for x in args.so.split(',') if x}
    creditos, faltas = {}, []
    for tipo, buscas in BUSCAS.items():
        (saida / tipo).mkdir(parents=True, exist_ok=True)
        for sid, texto in buscas.items():
            if so and f'{tipo}/{sid}' not in so:
                continue
            try:
                s = buscar(chave, texto, tipo)
            except Exception as e:                      # erro de rede ou de API: registra e segue
                faltas.append({'som': f'{tipo}/{sid}', 'motivo': f'busca falhou: {e}'})
                continue
            if not s:
                faltas.append({'som': f'{tipo}/{sid}', 'motivo': f'nenhum resultado CC0 para "{texto}"'})
                continue
            bruto = saida / tipo / f'{sid}.bruto.mp3'
            urllib.request.urlretrieve(s['previews']['preview-hq-mp3'], bruto)
            preparar(bruto, saida / tipo / f'{sid}.mp3', tipo)
            bruto.unlink()
            creditos[f'{tipo}/{sid}'] = {'freesound_id': s['id'], 'nome': s['name'], 'autor': s['username'],
                                         'url': s['url'], 'licenca': s['license'], 'duracao_original_s': s['duration'],
                                         'busca': texto}
            print(f"{tipo}/{sid}: {s['name']} · {s['username']} · {s['duration']:.1f} s", flush=True)
            time.sleep(1.1)                             # respeita o limite da API
    (saida / 'CREDITOS.json').write_text(json.dumps({'sons': creditos, 'faltas': faltas}, ensure_ascii=False, indent=1),
                                         encoding='utf-8')
    print(f'{len(creditos)} sons baixados, {len(faltas)} faltando')
    for f in faltas:
        print('  falta', f)


if __name__ == '__main__':
    main()
