"""Teste pago pequeno: as mesmas cenas de roteiros aprovados em mais de um modelo de imagem do Gemini.

Usa o prompt-base do canal (tronqueira/montagem.py) com a descrição de imagem exatamente como o roteiro a
escreveu (em português), que é o que a produção vai mandar. Teto do teste: US$ 0,60.
Saída: <saida>/<modelo>/<cena>.png, mais resumo.json com tempo, tokens e custo estimado de cada imagem.
"""
import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tronqueira.montagem import prompt_imagem  # noqa: E402

TRADICAO = {json.loads(l)['pauta_id']: json.loads(l)['tradicao'] for l in
            (Path(__file__).resolve().parents[1] / 'data' / 'pautas.jsonl').read_text(encoding='utf-8').splitlines()}

PRECO_IMAGEM_USD = {'gemini-3.1-flash-lite-image': 0.034, 'gemini-3.1-flash-image': 0.067,
                    'gemini-3-pro-image': 0.134, 'gemini-2.5-flash-image': 0.039}
TETO_USD = 0.60
RAIZ = Path(__file__).resolve().parents[1] / 'docs' / 'teste_roteiro'
CENAS = [('I05', 'rodada4', 3), ('I05', 'rodada4', 7), ('I05', 'rodada4', 14), ('I05', 'rodada4', 21),
         ('F01', 'rodada3', 3)]
if os.environ.get('CENAS'):
    CENAS = [c for c in CENAS if f'{c[0]}_b{c[2]:02d}' in os.environ['CENAS'].split(',')]


def bloco(pauta, rodada, ordem):
    rot = json.loads((RAIZ / rodada / 'roteiros' / f'{pauta}_claude-sonnet-5-5.json').read_text(encoding='utf-8'))
    return next(b for b in rot['blocos'] if b['ordem'] == ordem)


def gerar(modelo, prompt):
    url = f'https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent'
    corpo = {'contents': [{'parts': [{'text': prompt}]}],
             'generationConfig': {'responseModalities': ['IMAGE'], 'imageConfig': {'aspectRatio': '16:9'}}}
    req = urllib.request.Request(url, data=json.dumps(corpo).encode(), method='POST',
                                 headers={'Content-Type': 'application/json', 'x-goog-api-key': os.environ['GEMINI_API_KEY']})
    with urllib.request.urlopen(req, timeout=180) as r:
        resp = json.load(r)
    for p in resp['candidates'][0]['content']['parts']:
        if 'inlineData' in p:
            return base64.b64decode(p['inlineData']['data']), resp.get('usageMetadata', {})
    raise RuntimeError('sem imagem na resposta: ' + json.dumps(resp)[:500])


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--modelos', required=True)
    a.add_argument('--saida', default='saida_imagem')
    args = a.parse_args()
    saida, gasto, resumo = Path(args.saida), 0.0, []
    for modelo in [m for m in args.modelos.split(',') if m]:
        (saida / modelo).mkdir(parents=True, exist_ok=True)
        for pauta, rodada, ordem in CENAS:
            preco = PRECO_IMAGEM_USD.get(modelo, 0.15)
            if gasto + preco > TETO_USD:
                print('teto do teste atingido'); break
            b = bloco(pauta, rodada, ordem)
            prompt = prompt_imagem(b, TRADICAO.get(pauta))
            nome = f'{pauta}_b{ordem:02d}'
            t0 = time.time()
            try:
                png, uso = gerar(modelo, prompt)
            except (urllib.error.HTTPError, RuntimeError) as e:
                msg = e.read().decode()[:400] if hasattr(e, 'read') else str(e)
                resumo.append({'modelo': modelo, 'cena': nome, 'erro': msg})
                print(modelo, nome, 'ERRO', msg, flush=True)
                if hasattr(e, 'code') and e.code < 500:
                    continue
                gasto += preco                     # erro 5xx: custo incerto, conta como gasto
                continue
            gasto += preco
            (saida / modelo / f'{nome}.png').write_bytes(png)
            resumo.append({'modelo': modelo, 'cena': nome, 'segundos': round(time.time() - t0, 1), 'uso': uso,
                           'custo_usd': preco, 'imagem_do_roteiro': b['tela']['imagem'], 'narracao': b['narracao']})
            print(modelo, nome, f'{time.time() - t0:.1f}s', flush=True)
    (saida / 'resumo.json').write_text(json.dumps({'gasto_usd': round(gasto, 3), 'imagens': resumo},
                                                  ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'gasto estimado: US$ {gasto:.3f}')


if __name__ == '__main__':
    main()
