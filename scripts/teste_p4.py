"""P4 no piloto (centavos: só a escolha dos recortes): uma imagem para dois blocos seguidos.

Pareia os blocos do piloto (3+4, 5+6, ..., 23+24): o bloco par passa a usar a imagem do ímpar, com o recorte de
detalhe escolhido pelo modelo de visão a partir da narração do bloco par. Blocos 1 e 2 (gancho e ritual) ficam com
imagem própria. Usa as imagens e a voz já pagas dos pilotos; gera a prévia e uma folha com os recortes.

Atenção: o roteiro do piloto foi escrito com uma imagem por bloco, então a narração do bloco par às vezes fala de
outra coisa. Com o roteiro novo, o roteirista escolhe quais blocos continuam a cena.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import midia, montagem, render, visao     # noqa: E402
from tronqueira.db import conectar                        # noqa: E402


def main(pasta_img, pasta_voz, saida):
    saida = Path(saida)
    saida.mkdir(parents=True, exist_ok=True)
    con = conectar(str(Path(tempfile.mkdtemp()) / 't.db'))
    rot = json.loads((RAIZ / 'docs/piloto/roteiro_I05.json').read_text(encoding='utf-8'))
    blocos = rot['blocos']
    imgs = {}
    for b in blocos:
        if b['ordem'] >= 4 and b['ordem'] % 2 == 0:
            b['tela']['continua'] = True
    origem = montagem.origem_da_imagem(blocos)
    for b in blocos:
        if origem[b['ordem']] == b['ordem']:
            imgs[b['ordem']] = Path(pasta_img) / f"b{b['ordem']:02d}.png"
        else:
            b['tela']['recorte'] = visao.escolher_recorte(con, f"T:recorte:b{b['ordem']:02d}", imgs[origem[b['ordem']]],
                                                          b['narracao'])
    auds = {}
    pv = Path(pasta_voz)
    for ato in (1, 2, 3):
        bl = [b for b in blocos if b.get('ato') == ato]
        auds.update(midia.dividir_ato(pv / f'ato{ato}.wav', bl, pv))
    cenas, _ = montagem.cenas_do_roteiro(rot, imgs, auds)
    v = render.renderizar(cenas, str(saida / 'video.mp4'))
    print('RENDER', {k: v.get(k) for k in ('ok', 'erros', 'duracao_s', 'lufs')})
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', str(saida / 'video.mp4'), '-vf', 'scale=-2:720', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
                    '-preset', 'veryfast', '-crf', '26', '-c:a', 'aac', '-b:a', '128k', str(saida / 'previa_720p.mp4')], check=True)
    # folha: para cada par, a imagem inteira e o recorte, lado a lado
    tl = json.loads((saida / 'video.timeline.json').read_text())
    linhas = []
    for c, t in zip(cenas, tl['cenas']):
        if c.get('recorte'):
            meio = t['inicio'] + t['duracao_s'] / 2
            quadro = saida / f"{c['scene_id']}.jpg"
            subprocess.run(['ffmpeg', '-y', '-v', 'error', '-ss', f'{meio:.2f}', '-i', str(saida / 'video.mp4'), '-frames:v', '1',
                            '-vf', 'scale=480:-1', str(quadro)], check=True)
            inteira = Image.open(c['image']).convert('RGB').resize((480, 270))
            linhas.append((inteira, Image.open(quadro)))
    folha = Image.new('RGB', (960, 270 * len(linhas)), 'black')
    for i, (a, b) in enumerate(linhas):
        folha.paste(a, (0, 270 * i))
        folha.paste(b, (480, 270 * i))
    folha.save(saida / 'recortes.jpg', quality=85)
    (saida / 'recortes.json').write_text(json.dumps({b['ordem']: b['tela'].get('recorte') for b in blocos if b['tela'].get('recorte')},
                                                    ensure_ascii=False, indent=1))
    print('IMAGENS', len(imgs), 'BLOCOS', len(blocos), 'CUSTO_CENTAVOS', con.execute('SELECT SUM(cost_cents) FROM operations').fetchone()[0])


if __name__ == '__main__':
    main(*sys.argv[1:4])
