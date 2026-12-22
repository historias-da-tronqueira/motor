"""Maratona para dormir: capítulos e envio único. YouTube falso, nada sai da máquina."""
import importlib.util
import json
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]


def _mod(nome):
    spec = importlib.util.spec_from_file_location(nome, RAIZ / 'scripts' / f'{nome}.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_capitulos_comecam_em_zero_e_passam_de_uma_hora():
    m = _mod('maratona')
    t = m.capitulos([{'inicio': 6, 'titulo': 'A'}, {'inicio': 350.4, 'titulo': 'B'}, {'inicio': 3725, 'titulo': 'C'}])
    assert t.splitlines() == ['0:00:00 A', '0:05:50 B', '1:02:05 C']


class YT:
    def __init__(self, miniatura_falha=False):
        self.envios, self.falha = [], miniatura_falha

    def token_do_canal(self):
        return 'tk'

    def corpo_do_video(self, meta, quando):
        from tronqueira import youtube
        return youtube.corpo_do_video(meta, quando)

    def enviar_video(self, tk, arq, corpo):
        self.envios.append(corpo)
        return 'vid1'

    def enviar_miniatura(self, *a):
        if self.falha:
            raise RuntimeError('miniatura')


def _montar(eps, saida, baixados):
    (saida / 'capitulos.txt').write_text('0:00:00 A\n')
    (saida / 'maratona.mp4').write_bytes(b'x')


def _dados(tmp_path):
    d = tmp_path / 'MA-0001'
    d.mkdir()
    (d / 'metadados.json').write_text(json.dumps({'titulo': 'T', 'descricao': 'D\n{capitulos}', 'tags': [],
                                                  'episodios': ['EP-0001']}))
    (d / 'thumbnail_1.jpg').write_bytes(b'x')
    return tmp_path


def test_envia_uma_vez_agendada_e_com_rotulo_mesmo_se_a_miniatura_falhar(tmp_path):
    p, reg = _mod('publicar_maratona'), tmp_path / 'm.json'
    yt, dados = YT(miniatura_falha=True), _dados(tmp_path)
    with pytest.raises(RuntimeError):
        p.publicar('MA-0001', '2026-12-26T00:00:00Z', reg, yt, _montar, lambda tk, t: None, dados)
    st = yt.envios[0]['status']
    assert st['publishAt'] == '2026-12-26T00:00:00Z' and st['privacyStatus'] == 'private' and st['containsSyntheticMedia']
    assert yt.envios[0]['snippet']['description'] == 'D\n0:00:00 A'
    with pytest.raises(SystemExit):
        p.publicar('MA-0001', '2026-12-26T00:00:00Z', reg, yt, _montar, lambda tk, t: None, dados)
    assert len(yt.envios) == 1


def test_recusa_entrada_invalida(tmp_path):
    p = _mod('publicar_maratona')
    with pytest.raises(SystemExit):
        p.publicar('EP-0001', 'amanhã', tmp_path / 'm.json', YT(), _montar, lambda tk, t: None)
