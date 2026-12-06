"""P7 com o piloto (centavos): renderiza o episódio com as trilhas e gera os cortes verticais de verdade
(escolha pelo Sonnet, enquadre do assunto pela visão, legenda palavra a palavra)."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import cortes, midia, montagem, render, visao   # noqa: E402
from tronqueira.estado import abrir_producao                     # noqa: E402


def main(pasta_img, pasta_voz, saida):
    saida = Path(saida)
    saida.mkdir(parents=True, exist_ok=True)
    con = abrir_producao(Path(tempfile.mkdtemp()) / 'p.db')
    rot = json.loads((RAIZ / 'docs/piloto/roteiro_I05.json').read_text(encoding='utf-8'))
    auds = {}
    for ato in (1, 2, 3):
        bl = [b for b in rot['blocos'] if b.get('ato') == ato]
        auds.update(midia.dividir_ato(Path(pasta_voz) / f'ato{ato}.wav', bl, Path(pasta_voz)))
    imgs = {b['ordem']: Path(pasta_img) / f"b{b['ordem']:02d}.png" for b in rot['blocos']}
    cenas, _ = montagem.cenas_do_roteiro(rot, imgs, auds)
    v = render.renderizar(cenas, str(saida / 'video_1080p.mp4'))
    print('RENDER', {k: v.get(k) for k in ('ok', 'erros', 'duracao_s', 'lufs')}, flush=True)
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', str(saida / 'video_1080p.mp4'), '-vf', 'scale=-2:720', '-c:v', 'libx264',
                    '-pix_fmt', 'yuv420p', '-preset', 'veryfast', '-crf', '26', '-c:a', 'aac', '-b:a', '128k',
                    str(saida / 'piloto5_com_trilha_720p.mp4')], check=True)
    tl = json.loads((saida / 'video_1080p.timeline.json').read_text())
    r = cortes.escolher(con, 'T', rot, tl)
    print('CORTES', json.dumps(r, ensure_ascii=False), flush=True)
    for n, c in enumerate(r['cortes'], 1):
        idx = cortes.indices(rot, c)
        for k in range(idx['i'], idx['j'] + 1):
            cenas[k].setdefault('centro_x', visao.centro_do_assunto(con, f"T:assunto:{cenas[k]['scene_id']}", cenas[k]['image']))
        print('CORTE', n, cortes.montar(cenas, tl, saida / 'video_1080p.mp4', idx, saida / f'corte_{n}.mp4'),
              [round(cenas[k]['centro_x'], 2) for k in range(idx['i'], idx['j'] + 1)], flush=True)
    print('CUSTO_CENTAVOS', con.execute('SELECT SUM(cost_cents) FROM operations').fetchone()[0])


if __name__ == '__main__':
    main(*sys.argv[1:4])
