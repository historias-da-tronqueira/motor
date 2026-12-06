"""Lista os modelos do Gemini que a chave GEMINI_API_KEY enxerga e que geram imagem (chamada gratuita)."""
import json
import os
import urllib.request

url = 'https://generativelanguage.googleapis.com/v1beta/models?pageSize=200'
req = urllib.request.Request(url, headers={'x-goog-api-key': os.environ['GEMINI_API_KEY']})
modelos = json.load(urllib.request.urlopen(req, timeout=60)).get('models', [])
for m in modelos:
    nome = m['name']
    if any(k in nome for k in ('image', 'imagen', 'flash')):
        print(nome, '|', ','.join(m.get('supportedGenerationMethods', [])), '|', m.get('displayName'))
