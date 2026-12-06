"""Cancela um lote do Gemini e mostra o estado depois. Pedidos não processados não são cobrados."""
import json
import os
import sys
import urllib.request

nome = sys.argv[1]
cab = {'Content-Type': 'application/json', 'x-goog-api-key': os.environ['GEMINI_API_KEY']}
req = urllib.request.Request(f'https://generativelanguage.googleapis.com/v1beta/{nome}:cancel', data=b'{}', headers=cab, method='POST')
print('cancel:', urllib.request.urlopen(req, timeout=60).read().decode()[:300])
req = urllib.request.Request(f'https://generativelanguage.googleapis.com/v1beta/{nome}', headers=cab)
md = json.load(urllib.request.urlopen(req, timeout=60)).get('metadata', {})
print('estado:', md.get('state'), md.get('batchStats'), md.get('updateTime'))
