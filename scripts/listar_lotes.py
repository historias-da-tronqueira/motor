"""Lista os lotes do Gemini da conta (nome, estado, nome de exibição). Chamada gratuita."""
import json
import os
import urllib.request

req = urllib.request.Request('https://generativelanguage.googleapis.com/v1beta/batches?pageSize=20',
                             headers={'x-goog-api-key': os.environ['GEMINI_API_KEY']})
resp = json.load(urllib.request.urlopen(req, timeout=60))
itens = resp.get('operations') or resp.get('batches') or []
for b in itens:
    md = b.get('metadata', {})
    print(b.get('name'), md.get('state'), md.get('displayName'), md.get('createTime'), 'done=' + str(b.get('done')))
if not itens:
    print(json.dumps(resp)[:500])
