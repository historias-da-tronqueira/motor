"""X7: a imagem parada não descreve movimento de câmera nem passagem de tempo, mas pode MOSTRAR uma câmera.

EP-0014 (E43, Seu Sete da Lira na televisão, 07/12/2026): o roteiro foi reprovado 4 rodadas seguidas porque a cena
do estúdio de TV tinha "uma câmera grande de estúdio" e a regra reprovava a palavra "câmera" em qualquer sentido.
"""
import pytest

from tronqueira.execucao import TEMPO_OU_CAMERA
from tronqueira.portao_fontes import _norm


@pytest.mark.parametrize('imagem', [
    'à sua frente, uma câmera grande de estúdio com a luz vermelha acesa',
    'palco de televisão com câmeras grandes de estúdio e refletores',
    'um cinegrafista de costas atrás da câmera de estúdio',
])
def test_camera_como_objeto_da_cena_passa(imagem):
    assert TEMPO_OU_CAMERA.search(_norm(imagem)) is None


@pytest.mark.parametrize('imagem', [
    'a câmera se aproxima do rosto dela',
    'a câmera acompanha o cortejo pela rua',
    'câmera lenta sobre a chama da vela',
    'movimento de câmera pela sala',
    'a mulher, depois, sai pela porta',
    'zoom no charuto aceso',
])
def test_movimento_de_camera_ou_tempo_reprova(imagem):
    assert TEMPO_OU_CAMERA.search(_norm(imagem)) is not None
