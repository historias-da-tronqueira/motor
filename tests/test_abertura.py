"""Abertura animada do Short (26/12/2026): o clipe entra só aprovado e inteiro; sem ele, o corte sai como antes."""
import json
import subprocess

import pytest
from PIL import Image, ImageDraw

from tronqueira import abertura, cortes, quadros
from tronqueira.render import linha_do_tempo


def _ff(*a):
    subprocess.run(['ffmpeg', '-y', '-v', 'error', *map(str, a)], check=True)


@pytest.fixture(scope='module')
def arte(tmp_path_factory):
    """Uma pintura 16:9, o clipe que nasce dela e o longo de onde sai o áudio."""
    p = tmp_path_factory.mktemp('arte')
    img = Image.new('RGB', (1920, 1080), (30, 60, 70))
    d = ImageDraw.Draw(img)
    d.ellipse((1150, 150, 1450, 450), fill=(210, 180, 140))
    d.rectangle((1180, 450, 1420, 1000), fill=(120, 40, 30))
    img.save(p / 'pintura.png')
    abertura.quadro_inicial(p / 'pintura.png', 0.68, p / 'q.jpg', (720, 1280))
    _ff('-loop', 1, '-i', p / 'q.jpg', '-t', 8, '-vf', "zoompan=z='1+0.0015*on':d=1:s=720x1280:fps=24,format=yuv420p",
        '-preset', 'ultrafast', '-color_range', 'pc', p / 'clipe.mp4')      # faixa completa, como sai de um JPEG
    _ff('-f', 'lavfi', '-i', 'color=c=black:s=320x180:d=12', '-f', 'lavfi', '-i', 'sine=f=200:d=12', '-af',
        'loudnorm=I=-14:TP=-1.5:LRA=11', '-ar', 48000, '-shortest', '-pix_fmt', 'yuv420p', p / 'longo.mp4')
    _ff('-f', 'lavfi', '-i', 'sine=f=300:d=10', '-ar', 24000, '-ac', 1, p / 'a.wav')
    return p


def _registro(clipe, **mais):
    return {'episodio': 'EP-0001', 'n': 1, 'estado': 'aprovado', 'sha256': abertura.sha256(clipe),
            'parecer': {c: True for c in abertura.CRITERIOS}, **mais}


def test_portao_aceita_o_clipe_da_pintura_e_recusa_o_de_outra(arte, tmp_path):
    assert abertura.conferir(arte / 'clipe.mp4', arte / 'pintura.png', 0.68) == {'ok': True, 'erros': [], 'duracao_s': 8.0}
    outra = Image.new('RGB', (1920, 1080), (200, 200, 200))
    ImageDraw.Draw(outra).rectangle((0, 700, 1920, 1080), fill=(10, 10, 10))
    outra.save(tmp_path / 'outra.png')
    r = abertura.conferir(arte / 'clipe.mp4', tmp_path / 'outra.png', 0.5)
    assert not r['ok'] and 'não é a pintura' in r['erros'][0]


def test_portao_recusa_parado_deitado_curto_e_preto(arte, tmp_path):
    _ff('-loop', 1, '-i', arte / 'q.jpg', '-t', 5, '-r', 24, '-pix_fmt', 'yuv420p', tmp_path / 'parado.mp4')
    assert any('parada' in e for e in abertura.conferir(tmp_path / 'parado.mp4')['erros'])
    _ff('-f', 'lavfi', '-i', 'color=c=black:s=1280x720:d=2:r=24', '-pix_fmt', 'yuv420p', tmp_path / 'ruim.mp4')
    erros = ' '.join(abertura.conferir(tmp_path / 'ruim.mp4')['erros'])
    assert 'formato' in erros and 'duração' in erros and 'pretos' in erros
    (tmp_path / 'lixo.mp4').write_bytes(b'nada')
    assert not abertura.conferir(tmp_path / 'lixo.mp4')['ok']


def test_so_vale_com_todos_os_criterios_e_o_mesmo_arquivo(arte):
    clipe = arte / 'clipe.mp4'
    assert abertura.aprovado(_registro(clipe), clipe) == []
    assert abertura.aprovado(_registro(clipe, estado='gerado'), clipe)
    assert abertura.aprovado(_registro(clipe, parecer={'rosto_igual': True}), clipe)
    assert any('sha256' in m for m in abertura.aprovado(_registro(clipe, sha256='0' * 64), clipe))


def test_clipe_termina_na_pausa_da_fala():
    partes = [(0.0, 4.0), (4.0, 8.6), (8.6, 13.0)]
    n, fim, lento = abertura.encaixar(partes, 8.0)
    assert (n, fim) == (2, 8.6) and 1.0 < lento <= abertura.ESTICA_MAX
    assert abertura.encaixar(partes, 8.0, ate=4.5)[:2] == (1, 4.0)       # só o começo do clipe serve
    assert abertura.encaixar([(0.0, 6.0)], 4.0) == (0, 0.0, 1.0)         # não chega na primeira pausa: fica a pintura


@pytest.mark.parametrize('dur', [16.35, 7.9])
def test_filtro_tem_os_quadros_exatos_do_bloco(arte, tmp_path, dur):
    partes = quadros.planos(dur)
    f = abertura.filtro(partes, arte / 'pintura.png', 0.68, 0.36, dur, (270, 480), 30, 8.0)
    _ff('-i', arte / 'pintura.png', '-i', arte / 'clipe.mp4', '-filter_complex', f, '-map', '[q]', '-preset', 'ultrafast',
        tmp_path / 'f.mp4')
    n = subprocess.check_output(['ffprobe', '-v', 'error', '-count_frames', '-select_streams', 'v', '-show_entries',
                                 'stream=nb_read_frames', '-of', 'csv=p=0', str(tmp_path / 'f.mp4')], text=True)
    assert abs(int(n.strip().strip(',')) - round(dur * 30)) <= 1
    cor = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'v', '-show_streams', '-of', 'json',
                                              str(tmp_path / 'f.mp4')]))['streams'][0]
    # o clipe do teste está em faixa completa de cor: no ffmpeg do Actions o corte saía yuvj420p e era recusado
    assert cor['pix_fmt'] == 'yuv420p' and cor.get('color_range') != 'pc'


def test_montar_usa_o_clipe_e_com_defeito_sai_como_antes(arte, tmp_path, monkeypatch):
    monkeypatch.setattr(cortes, 'W', 270)
    monkeypatch.setattr(cortes, 'H', 480)
    palavras = [[f'P{k}{"." if k % 5 == 4 else ""}', k * 0.5, k * 0.5 + 0.4] for k in range(19)]
    cenas = [{'scene_id': 'B1', 'image': arte / 'pintura.png', 'audio': arte / 'a.wav', 'movement': 'zoom_in',
              'centro_x': 0.68, 'palavras': palavras}]
    tl = linha_do_tempo(cenas)
    base = {'i': 0, 'j': 0, 'capa': ['Teste']}
    com = cortes.montar(cenas, tl, arte / 'longo.mp4', {**base, 'abertura': {'arquivo': arte / 'clipe.mp4', 'centro_x': 0.68}},
                        tmp_path / 'com.mp4')
    sem = cortes.montar(cenas, tl, arte / 'longo.mp4', base, tmp_path / 'sem.mp4')
    (tmp_path / 'lixo.mp4').write_bytes(b'nada')
    ruim = cortes.montar(cenas, tl, arte / 'longo.mp4', {**base, 'abertura': {'arquivo': tmp_path / 'lixo.mp4'}},
                         tmp_path / 'ruim.mp4')
    assert com['ok'] and com['abertura']['usada'] and com['abertura']['segundos'] >= 4, com
    assert sem['ok'] and 'abertura' not in sem
    assert ruim['ok'] and not ruim['abertura']['usada'] and ruim['abertura']['motivo']
    assert com['duracao_s'] == sem['duracao_s'] == ruim['duracao_s']


def test_registro_do_repositorio_e_valido():
    from pathlib import Path
    arq = Path(__file__).resolve().parents[1] / 'data' / 'aberturas.json'
    if not arq.exists():
        pytest.skip('dados do canal não estão nesta árvore')
    for r in json.loads(arq.read_text(encoding='utf-8')):
        assert r['estado'] in ('fila', 'gerado', 'aprovado', 'recusado') and r['prompt'] and 0 <= r['centro_x'] <= 1
        if r['estado'] == 'aprovado':
            assert abertura.aprovado(r) == [], (r['episodio'], r['n'])


def test_prazo_e_a_ultima_manha_antes_do_envio():
    from datetime import datetime
    assert abertura.prazo('2027-01-11', '18:00') == datetime(2027, 1, 4, 8, 23)
    assert abertura.prazo('2027-01-12', '12:00') == datetime(2027, 1, 5, 8, 23)
    assert abertura.prazo('2027-01-13', '08:00') == datetime(2027, 1, 5, 8, 23)


def test_fila_ordena_pelo_prazo_e_tira_o_que_ja_subiu():
    from datetime import datetime
    registros = [
        {'episodio': 'EP-1', 'n': 1, 'estado': 'fila'},
        {'episodio': 'EP-2', 'n': 1, 'estado': 'recusado'}, {'episodio': 'EP-2', 'n': 1, 'estado': 'fila'},
        {'episodio': 'EP-3', 'n': 1, 'estado': 'fila'}, {'episodio': 'EP-3', 'n': 1, 'estado': 'recusado'},
        {'episodio': 'EP-4', 'n': 1, 'estado': 'fila'}, {'episodio': 'EP-5', 'n': 1, 'estado': 'fila'}]
    plano = [{'episodio': 'EP-1', 'n': 1, 'dia': '2027-01-14', 'hora': '12:00', 'enviado': False},
             {'episodio': 'EP-2', 'n': 1, 'dia': '2027-01-11', 'hora': '18:00', 'enviado': False},
             {'episodio': 'EP-4', 'n': 1, 'dia': '2027-01-12', 'hora': '12:00', 'enviado': True},
             {'episodio': 'EP-5', 'n': 1, 'dia': '2027-01-09', 'hora': '12:00', 'enviado': False}]
    prontos, fora = abertura.fila(registros, plano, datetime(2027, 1, 2, 15, 27))
    assert [(r['episodio'], r['prazo']) for r in prontos] == [('EP-2', '2027-01-04 08:23'), ('EP-1', '2027-01-07 08:23')]
    assert {r['episodio']: m for r, m in fora} == {'EP-4': 'o Short já está no YouTube', 'EP-5': 'o prazo passou'}


def test_fila_deixa_por_ultimo_o_corte_que_ainda_nao_existe():
    from datetime import datetime
    registros = [{'episodio': 'EP-9', 'n': 1, 'estado': 'fila'}, {'episodio': 'EP-1', 'n': 1, 'estado': 'fila'}]
    plano = [{'episodio': 'EP-1', 'n': 1, 'dia': '2027-01-14', 'hora': '12:00', 'enviado': False}]
    prontos, _ = abertura.fila(registros, plano, datetime(2027, 1, 2, 15, 27))
    assert [(r['episodio'], r['prazo']) for r in prontos] == [('EP-1', '2027-01-07 08:23'), ('EP-9', None)]
