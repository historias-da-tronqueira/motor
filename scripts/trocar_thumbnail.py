"""Refaz uma thumbnail de um episódio pronto usando uma imagem de bloco já paga como fundo (sem chamada a modelo).
Uso: trocar_thumbnail.py EP-0004 1 01 "linha 1|linha 2" Entidades"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tronqueira import embalagem  # noqa: E402
from tronqueira.guarda import GuardaRelease  # noqa: E402

ep, n, bloco, texto, linha = sys.argv[1:6]
g = GuardaRelease(ep)
p = Path(tempfile.mkdtemp())
g.baixar(p)
fundo = p / 'imagens' / f'b{int(bloco):02d}.png'
embalagem.compor_thumbnail(fundo, texto.split('|'), embalagem.COR_LINHA[linha], p / f'thumbnail_{n}.jpg')
g.guardar(p, [f'thumbnail_{n}.jpg'])
print('thumbnail trocada', ep, n, 'fundo', fundo.name)
