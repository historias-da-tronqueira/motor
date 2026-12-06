"""Amostras de voz para o narrador do canal (Gemini 3.8 Flash TTS), com o mesmo trecho do roteiro do Xangô (I05).

Uso: python scripts/teste_voz.py --vozes Charon,Algenib --saida saida_voz
Cada amostra sai em MP3, com o tempo e os tokens no resumo.json. Teto: US$ 0,30.
"""
import argparse
import base64
import json
import os
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

MODELO = os.environ.get('MODELO_VOZ', 'gemini-3.8-flash-tts')
PRECO_SAIDA_USD_M = {'gemini-3.8-flash-tts': 9.0, 'gemini-3.8-flash-lite-tts': 6.0}
TETO_USD = 0.30
DIRECOES = {
    'pausada': ('Narre em português do Brasil, como um contador de histórias à beira de uma vela: voz grave e próxima, '
                'ritmo pausado, pausas curtas entre as frases, tom de mistério contido, sem exagero teatral. Texto: '),
    'natural': ('Narre em português do Brasil, como um contador de histórias contando um caso de mistério: voz grave e '
                'próxima, ritmo de conversa natural e fluido, sem arrastar as palavras, pausas só nos pontos finais, '
                'tom de suspense contido, sem exagero teatral. Texto: '),
}
DIRECAO = DIRECOES[os.environ.get('DIRECAO_VOZ', 'pausada')]
RAIZ = Path(__file__).resolve().parents[1]


def trecho():
    rot = json.loads((RAIZ / 'docs/teste_roteiro/rodada4/roteiros/I05_claude-sonnet-5-5.json').read_text(encoding='utf-8'))
    return ' '.join(b['narracao'] for b in rot['blocos'][:2])


def falar(voz, texto):
    url = f'https://generativelanguage.googleapis.com/v1beta/models/{MODELO}:generateContent'
    corpo = {'contents': [{'parts': [{'text': DIRECAO + texto}]}],
             'generationConfig': {'responseModalities': ['AUDIO'],
                                  'speechConfig': {'voiceConfig': {'prebuiltVoiceConfig': {'voiceName': voz}}}}}
    req = urllib.request.Request(url, data=json.dumps(corpo).encode(), method='POST',
                                 headers={'Content-Type': 'application/json', 'x-goog-api-key': os.environ['GEMINI_API_KEY']})
    with urllib.request.urlopen(req, timeout=180) as r:
        resp = json.load(r)
    parte = resp['candidates'][0]['content']['parts'][0]['inlineData']
    return base64.b64decode(parte['data']), parte.get('mimeType'), resp.get('usageMetadata', {})


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--vozes', required=True)
    a.add_argument('--saida', default='saida_voz')
    args = a.parse_args()
    saida = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    texto, gasto, resumo = trecho(), 0.0, []
    for voz in [v for v in args.vozes.split(',') if v]:
        if gasto > TETO_USD:
            break
        try:
            pcm, mime, uso = falar(voz, texto)
        except urllib.error.HTTPError as e:
            resumo.append({'voz': voz, 'erro': e.read().decode()[:400]})
            print(voz, 'ERRO', e.code, flush=True)
            continue
        nome = f"{voz}_{os.environ.get('DIRECAO_VOZ', 'pausada')}"
        bruto = saida / f'{nome}.pcm'
        bruto.write_bytes(pcm)
        taxa = 24000
        if mime and 'rate=' in mime:
            taxa = int(mime.split('rate=')[1].split(';')[0])
        subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 's16le', '-ar', str(taxa), '-ac', '1', '-i', str(bruto),
                        '-b:a', '128k', str(saida / f'{nome}.mp3')], check=True)
        bruto.unlink()
        seg = len(pcm) / 2 / taxa
        tokens = uso.get('candidatesTokenCount', int(seg * 25))
        custo = tokens * PRECO_SAIDA_USD_M.get(MODELO, 18) / 1e6
        gasto += custo
        resumo.append({'voz': voz, 'segundos': round(seg, 1), 'tokens_saida': tokens, 'custo_usd': round(custo, 4)})
        print(voz, f'{seg:.1f}s', flush=True)
    (saida / 'resumo.json').write_text(json.dumps({'modelo': MODELO, 'texto': texto, 'gasto_usd': round(gasto, 4),
                                                   'amostras': resumo}, ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
