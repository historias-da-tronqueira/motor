"""Montagem viva (22/12/2026): cortes nas pausas da fala, enquadramentos dentro da pintura e duração exata."""
import subprocess

from PIL import Image, ImageDraw

from tronqueira import quadros, roteiro


def _falas(*frases):
    out, t = [], 0.0
    for f in frases:
        for w in f.split():
            out.append((w, t, t + 0.35))
            t += 0.4
        t += 0.3
    return out, t


def test_planos_cobrem_o_bloco_e_cortam_no_fim_das_frases():
    ps, dur = _falas('Era Oxum. Pediu que a deixassem ir buscar Ogum na mata fechada.', 'E a roda inteira duvidou dela ali.',
                     'Ela, sem força de guerra nem ferro nas mãos, ia trazer Ogum.')
    pl = quadros.planos(dur, ps)
    assert pl[0][0] == 0 and pl[-1][1] == dur and all(a[1] == b[0] for a, b in zip(pl, pl[1:]))
    assert len(pl) >= 3 and all(quadros.MIN_S - 0.01 <= b - a <= quadros.MAX_S + 0.01 for a, b in pl)
    fins = [(ps[k][2] + ps[k + 1][1]) / 2 for k in range(len(ps) - 1) if ps[k][0][-1] in '.,']
    assert all(any(abs(b - x) < 1e-6 for x in fins) for _, b in pl[:-1])


def test_planos_sem_palavras_e_bloco_curto():
    assert quadros.planos(4.0) == [(0.0, 4.0)]
    pl = quadros.planos(15.0)
    assert len(pl) >= 3 and all(b - a <= quadros.MAX_S for a, b in pl)


def _pintura(p, dois=True):
    im = Image.new('RGB', (1920, 1080), (20, 30, 30))
    d = ImageDraw.Draw(im)
    for x0 in ((300, 1500) if dois else (300,)):
        for k in range(0, 300, 12):
            d.line([(x0 + k, 300), (x0 + k, 800)], fill=(230, 180, 60), width=4)
    im.save(p)
    return p


def test_outro_lado_so_quando_ha_o_que_mostrar(tmp_path):
    x = quadros.outro_lado(_pintura(tmp_path / 'a.png'), 0.23, quadros.FAIXA_VERTICAL)
    assert x is not None and x > 0.6
    assert quadros.outro_lado(_pintura(tmp_path / 'b.png', dois=False), 0.23, quadros.FAIXA_VERTICAL) is None


def test_filtro_gera_video_com_a_duracao_pedida(tmp_path):
    img = _pintura(tmp_path / 'c.png')
    for tam, vertical in (((108, 192), True), ((192, 108), False)):
        pl = quadros.planos(9.37)
        f = quadros.filtro(pl, quadros.enquadrar(len(pl), img, 0.95, 0.2, vertical), 9.37, tam, 30)
        v = tmp_path / f'v{vertical}.mp4'
        subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', str(img), '-filter_complex', f, '-map', '[q]', '-r', '30', str(v)],
                       check=True)
        r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=width,height,nb_frames', '-of', 'csv=p=0',
                            str(v)], capture_output=True, text=True).stdout.strip().split(',')
        assert (int(r[0]), int(r[1])) == tam and abs(int(r[2]) - round(9.37 * 30)) <= 1


def test_abertura_que_apresenta_a_historia_e_apontada():
    def b(depois):
        return [{'narracao': 'Gancho.'}, {'narracao': f'{roteiro.ABERTURA_FIXA} {depois}'}]
    for ruim in ('Dizem que, no começo, as coisas tinham dono.', 'Passa-se num bairro de periferia.', 'Vem de uma mata fechada.'):
        assert [e['regra'] for e in roteiro.abertura_enrola(b(ruim))] == ['E6']
    assert roteiro.abertura_enrola(b('Oxum queria ir à mata, e a roda inteira riu dela.')) == []
