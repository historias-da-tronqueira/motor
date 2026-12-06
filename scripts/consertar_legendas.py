"""Conserta tempos impossíveis no legendas.srt já guardado de episódios prontos (tronqueira/legenda.py) e devolve à
guarda. Episódio sem problema não é tocado. Uso: consertar_legendas.py EP-0001 EP-0003 ..."""
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import legenda  # noqa: E402
from tronqueira.guarda import GuardaRelease  # noqa: E402

for ep in sys.argv[1:]:
    g = GuardaRelease(ep)
    rel = g._release() or {}
    a = next((x for x in rel.get('assets', []) if x['name'] == 'legendas.srt'), None)
    if not a:
        print(ep, 'sem legendas.srt')
        continue
    p = Path(tempfile.mkdtemp())
    g._api('-H', 'Accept: application/octet-stream', f"repos/{g.repo}/releases/assets/{a['id']}", saida=p / 'legendas.srt')
    blocos, n = legenda.consertar(legenda.ler((p / 'legendas.srt').read_text(encoding='utf-8-sig')))
    if not n:
        print(ep, 'legenda sem problema')
        continue
    (p / 'legendas.srt').write_text(legenda.escrever(blocos), encoding='utf-8')
    g.guardar(p, ['legendas.srt'])
    print(ep, f'{n} legendas com tempo redistribuído')
