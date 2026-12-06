"""Gera os arquivos da identidade aprovada em 16/11/2026 (custo zero: tudo por código e com imagens já pagas).

    python scripts/gerar_identidade.py                     # avatar e selo
    python scripts/gerar_identidade.py esquerda.png direita.png   # e também o banner

O banner aprovado usa EP-0001 b26 (aldeia africana, à esquerda) e EP-0003 b29 (rua colonial com o malandro, à
direita). Saída em assets/marca/."""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import marca  # noqa: E402

SAIDA = RAIZ / 'assets' / 'marca'
FONTES = RAIZ / 'assets' / 'fontes'
W, H = 2560, 1440  # banner do YouTube; área segura central 1235 x 338


def _cobrir(f, w, h, ax=0.5, ay=0.5):
    im = Image.open(f).convert('RGB')
    e = max(w / im.width, h / im.height)
    im = im.resize((round(im.width * e), round(im.height * e)), Image.LANCZOS)
    x, y = int((im.width - w) * ax), int((im.height - h) * ay)
    return im.crop((x, y, x + w, y + h))


def banner(esquerda: Path, direita: Path) -> Image.Image:
    can = Image.new('RGB', (W, H), marca.NOITE)
    can.paste(_cobrir(esquerda, 1430, H, ax=1.0, ay=0.6), (0, 0))
    m = Image.new('L', (1430, H), 0)
    dm = ImageDraw.Draw(m)
    for x in range(1430):
        dm.line([(x, 0), (x, H)], fill=int(255 * min(1, x / 300)))
    can.paste(_cobrir(direita, 1430, H, ax=0.72, ay=0.55), (W - 1430, 0), m)
    sombra = Image.new('L', (W, H), 0)
    ImageDraw.Draw(sombra).ellipse([W / 2 - 900, H / 2 - 420, W / 2 + 900, H / 2 + 420], fill=215)
    can = Image.composite(Image.new('RGB', (W, H), (8, 9, 12)), can, sombra.filter(ImageFilter.GaussianBlur(160)))
    d = ImageDraw.Draw(can)
    nome = 'HISTÓRIAS DA TRONQUEIRA'
    tam = 150
    while True:
        fn = ImageFont.truetype(str(FONTES / 'CormorantGaramond.ttf'), tam)
        fn.set_variation_by_axes([600])
        if d.textlength(nome, font=fn) <= 1150:
            break
        tam -= 2
    fl = ImageFont.truetype(str(FONTES / 'Montserrat-Variable.ttf'), 40)
    fl.set_variation_by_axes([600])
    wn = d.textlength(nome, font=fn)
    yc = H // 2 - 30
    d.text((W / 2, yc + 10), nome, font=fn, fill=marca.CREME, anchor='ms')
    cx, yf = W / 2, yc + 52
    d.line([(cx - wn / 2, yf), (cx - 40, yf)], fill=marca.OURO, width=3)
    d.line([(cx + 40, yf), (cx + wn / 2, yf)], fill=marca.OURO, width=3)
    marca.chama(d, cx, yf + 20, 26, 46, marca.AMBAR)
    marca.chama(d, cx, yf + 19, 12, 22, marca.CREME)
    d.text((W / 2, yf + 110), 'Mitos de orixás, exus e pombagiras, contados com fonte', font=fl,
           fill=(222, 214, 198), anchor='ms')
    return can


if __name__ == '__main__':
    SAIDA.mkdir(parents=True, exist_ok=True)
    marca.avatar(800).save(SAIDA / 'avatar_800.png')
    marca.selo(112).save(SAIDA / 'selo_thumbnail.png')
    if len(sys.argv) == 3:
        banner(Path(sys.argv[1]), Path(sys.argv[2])).save(SAIDA / 'banner_2560x1440.jpg', quality=92)
    print('identidade gerada em', SAIDA)
