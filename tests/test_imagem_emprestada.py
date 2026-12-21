"""Cena reprovada em todas as tentativas usa um enquadramento da cena aprovada vizinha (EP-0019, 14/12/2026)."""
from PIL import Image

from tronqueira.producao import _emprestar_imagens


class Guarda:
    def __init__(self):
        self.nomes = []

    def guardar(self, pasta, nomes):
        self.nomes += nomes


def _cenas(tmp_path, ordens):
    fora = {}
    for o in ordens:
        fora[o] = tmp_path / f'b{o:02d}.png'
        Image.new('RGB', (160, 90), (o * 20, 0, 0)).save(fora[o])
    return fora


BLOCOS = [{'ordem': o} for o in (1, 2, 4, 5, 6)]


def test_usa_a_cena_anterior_e_guarda_o_arquivo(tmp_path):
    imgs, g = _cenas(tmp_path, (1, 2, 5, 6)), Guarda()
    assert _emprestar_imagens(BLOCOS, imgs, [4], tmp_path, g, tmp_path) == [4]
    with Image.open(imgs[4]) as im:
        assert im.size == (160, 90) and im.getpixel((5, 5)) == (40, 0, 0)      # veio do bloco 2
    assert g.nomes == ['imagens/b04.png']


def test_gancho_e_muitas_faltas_nao_sao_cobertos(tmp_path):
    imgs = _cenas(tmp_path, (2, 6))
    assert _emprestar_imagens(BLOCOS, imgs, [1], tmp_path, Guarda(), tmp_path) == []
    assert _emprestar_imagens(BLOCOS, imgs, [1, 4, 5], tmp_path, Guarda(), tmp_path) == []
