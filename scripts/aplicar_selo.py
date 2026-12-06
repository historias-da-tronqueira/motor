"""Troca o símbolo provisório pelo selo aprovado (16/11/2026) nas miniaturas já prontas de episódios.

O fundo limpo das miniaturas antigas não foi guardado, então o selo novo (112 px, redondo) é colado por cima do
antigo, que ficava em (40, 616) com 65 x 74 px e cabe inteiro sob o disco. Baixa só as thumbnails da guarda.
Uso: aplicar_selo.py EP-0001 EP-0003 ..."""
import sys
import tempfile
from pathlib import Path

from PIL import Image

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira.guarda import GuardaRelease  # noqa: E402

POSICAO = (17, 597)  # centro do disco sobre o centro do símbolo antigo


def aplicar(caminho: Path, selo: Image.Image):
    im = Image.open(caminho).convert('RGB')
    im.paste(selo, POSICAO, selo)
    im.save(caminho, 'JPEG', quality=90, optimize=True)


if __name__ == '__main__':
    selo = Image.open(RAIZ / 'assets' / 'marca' / 'selo_thumbnail.png').convert('RGBA')
    for ep in sys.argv[1:]:
        g = GuardaRelease(ep)
        rel = g._release()
        if not rel:
            print(ep, 'sem guarda')
            continue
        p = Path(tempfile.mkdtemp())
        nomes = []
        for a in rel.get('assets', []):
            if a['name'].startswith('thumbnail_') and a['name'].endswith('.jpg'):
                g._api('-H', 'Accept: application/octet-stream', f"repos/{g.repo}/releases/assets/{a['id']}",
                       saida=p / a['name'])
                aplicar(p / a['name'], selo)
                nomes.append(a['name'])
        g.guardar(p, nomes)
        print(ep, 'selo aplicado em', ', '.join(sorted(nomes)))
