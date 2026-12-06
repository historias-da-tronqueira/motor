"""Mostra os detalhes de um lote do Gemini (estado, contagens, datas), sem as respostas. Chamada gratuita."""
import json
import os
import sys
import urllib.request

nome = sys.argv[1]
req = urllib.request.Request(f'https://generativelanguage.googleapis.com/v1beta/{nome}',
                             headers={'x-goog-api-key': os.environ['GEMINI_API_KEY']})
job = json.load(urllib.request.urlopen(req, timeout=60))


def podar(o):
    if isinstance(o, dict):
        return {k: ('<omitido>' if k in ('inlinedResponses', 'requests') else podar(v)) for k, v in o.items()}
    if isinstance(o, list):
        return [podar(v) for v in o[:3]]
    return o


print(json.dumps(podar(job), indent=1)[:3000])
