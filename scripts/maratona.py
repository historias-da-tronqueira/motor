"""Maratona para dormir: junta a narração já paga de vários episódios num vídeo longo, com chuva e tela escura.

    maratona.py --episodios EP-0007,EP-0001 --saida pasta [--baixados pasta]

Nenhuma chamada a modelo pago: usa a voz limpa (sem trilha e sem sustos), uma imagem de cada release e a chuva CC0 do
catálogo. A imagem abre com o título e escurece aos poucos, para não acordar quem está ouvindo. Saem maratona.mp4,
capitulos.txt (para a descrição) e resumo.json. Medição que motivou o formato: docs/EVOLUCAO_2026-12-22.md.
"""
import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira.config import repo_dados  # noqa: E402

CHUVA = RAIZ / 'assets/sons/ambiente/chuva.mp3'
FONTE = RAIZ / 'assets/fontes/CormorantGaramond.ttf'
RITMO = 0.95          # um pouco mais devagar que no episódio
ENTRE_ATOS, ENTRE_HISTORIAS, ABERTURA, FECHO = 1.5, 9.0, 6.0, 90.0
FPS = 5


def _run(args, **k):
    r = subprocess.run([str(a) for a in args], capture_output=True, text=True, **k)
    if r.returncode:
        raise RuntimeError(f'{args[0]} falhou: {r.stderr[-1500:]}')
    return r.stdout


def duracao(arq) -> float:
    return float(_run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', arq]))


def baixar(ep: str, pasta: Path) -> Path:
    destino = pasta / ep.replace('EP-', '')
    destino.mkdir(parents=True, exist_ok=True)
    repo = f'repos/{repo_dados()}'
    rel = json.loads(_run(['gh', 'api', f'{repo}/releases/tags/midia-{ep}']))
    nomes, p = {}, 1
    while True:
        lote = json.loads(_run(['gh', 'api', f"{repo}/releases/{rel['id']}/assets?per_page=100&page={p}"]))
        nomes.update({a['name']: a['id'] for a in lote})
        if len(lote) < 100:
            break
        p += 1
    for n in ('voz__ato1.wav', 'voz__ato2.wav', 'voz__ato3.wav', 'metadados.json', 'imagens__b05.png'):
        arq = destino / n
        if not arq.exists() or not arq.stat().st_size:
            with open(arq, 'wb') as f:
                subprocess.run(['gh', 'api', '-H', 'Accept: application/octet-stream',
                                f'{repo}/releases/assets/{nomes[n]}'], stdout=f, check=True)
    return destino


def tempo(s: float) -> str:
    s = int(s)
    return f'{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}'


def capitulos(itens: list) -> str:
    """Linhas de capítulo do YouTube: a primeira precisa ser 0:00:00."""
    return '\n'.join(f"{tempo(0 if n == 0 else i['inicio'])} {i['titulo']}" for n, i in enumerate(itens))


def historia_audio(pasta: Path, destino: Path) -> float:
    vozes = [pasta / f'voz__ato{n}.wav' for n in (1, 2, 3)]
    ent = sum((['-i', v] for v in vozes), [])
    filtro = ''.join(f'[{i}:a]aresample=48000,apad=pad_dur={ENTRE_ATOS if i < 2 else 0}[a{i}];' for i in range(3))
    filtro += ('[a0][a1][a2]concat=n=3:v=0:a=1,'
               f'atempo={RITMO},highpass=f=70,equalizer=f=6500:t=q:w=1:g=-4,'
               'loudnorm=I=-21:TP=-3:LRA=7,aresample=48000[o]')
    _run(['ffmpeg', '-y', '-v', 'error', *ent, '-filter_complex', filtro, '-map', '[o]', '-ac', '2',
          '-c:a', 'pcm_s16le', destino])
    return duracao(destino)


def historia_video(imagem: Path, titulo: str, dur: float, destino: Path, tmp: Path):
    """Imagem com título por uns 25 s, que escurece até quase preto e fica parada."""
    txt = tmp / 'titulo.txt'
    txt.write_text(titulo, encoding='utf-8')
    base = 'scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,setsar=1'
    clara, escura = tmp / 'clara.png', tmp / 'escura.png'
    texto = (f"drawtext=fontfile='{FONTE}':textfile='{txt}':fontsize=62:fontcolor=0xF1E3C4:"
             'x=(w-text_w)/2:y=h-190:shadowcolor=black@0.9:shadowx=2:shadowy=3')
    _run(['ffmpeg', '-y', '-v', 'error', '-i', imagem, '-vf', f'{base},lutrgb=r=val*0.6:g=val*0.6:b=val*0.6,{texto}',
          '-frames:v', '1', clara])
    _run(['ffmpeg', '-y', '-v', 'error', '-i', imagem, '-vf', f'{base},lutrgb=r=val*0.13:g=val*0.11:b=val*0.10',
          '-frames:v', '1', escura])
    _run(['ffmpeg', '-y', '-v', 'error', '-loop', '1', '-framerate', FPS, '-t', '36', '-i', clara,
          '-loop', '1', '-framerate', FPS, '-t', f'{dur - 24:.3f}', '-i', escura, '-filter_complex',
          '[0:v][1:v]xfade=transition=fade:duration=12:offset=24,fade=t=in:d=2,format=yuv420p[v]',
          '-map', '[v]', '-t', f'{dur:.3f}', '-r', FPS, '-c:v', 'libx264', '-preset', 'veryfast', '-tune',
          'stillimage', '-crf', '24', '-g', FPS * 10, destino])


def montar(episodios: list, saida: Path, baixados: Path) -> dict:
    saida.mkdir(parents=True, exist_ok=True)
    itens, t = [], 0.0
    with tempfile.TemporaryDirectory(dir=saida) as tmp:
        tmp = Path(tmp)
        lista_v, lista_a = [], []
        for n, ep in enumerate(episodios):
            pasta = baixar(ep, baixados)
            titulo = json.loads((pasta / 'metadados.json').read_text(encoding='utf-8'))['titulo']
            voz = tmp / f'{n:02d}.wav'
            d = historia_audio(pasta, voz)
            antes, depois = (ABERTURA if n == 0 else 0), (FECHO if n == len(episodios) - 1 else ENTRE_HISTORIAS)
            bloco = tmp / f'{n:02d}_b.wav'
            _run(['ffmpeg', '-y', '-v', 'error', '-i', voz, '-af',
                  f'adelay={int(antes * 1000)}:all=1,apad=pad_dur={depois}', '-c:a', 'pcm_s16le', bloco])
            # o vídeo tem quadros de 1/FPS: a duração do bloco é arredondada para o som não descolar da imagem
            d = round(duracao(bloco) * FPS) / FPS
            cortado = tmp / f'{n:02d}_c.wav'
            _run(['ffmpeg', '-y', '-v', 'error', '-i', bloco, '-af', 'apad', '-t', f'{d:.3f}', '-c:a', 'pcm_s16le',
                  cortado])
            voz.unlink()
            bloco.unlink()
            v = tmp / f'{n:02d}.mp4'
            historia_video(pasta / 'imagens__b05.png', titulo, d, v, tmp)
            lista_v.append(v)
            lista_a.append(cortado)
            itens.append({'episodio': ep, 'titulo': titulo, 'inicio': round(t, 1), 'duracao': round(d, 1)})
            t += d
            print(ep, tempo(t), flush=True)
        for nome, arqs in (('v.txt', lista_v), ('a.txt', lista_a)):
            (tmp / nome).write_text(''.join(f"file '{a}'\n" for a in arqs))
        # chuva sem emenda: o fim do arquivo se funde com o começo antes de repetir
        volta, dc = tmp / 'chuva.wav', duracao(CHUVA)
        _run(['ffmpeg', '-y', '-v', 'error', '-i', CHUVA, '-filter_complex',
              '[0:a]aresample=48000,asplit=3[x][y][z];'
              f'[x]atrim=0:4,afade=t=in:d=4:curve=qsin[ini];'
              f'[y]atrim={dc - 4:.3f}:{dc:.3f},asetpts=PTS-STARTPTS,afade=t=out:d=4:curve=qsin[fim];'
              f'[z]atrim=4:{dc - 4:.3f},asetpts=PTS-STARTPTS[meio];'
              '[ini][fim]amix=inputs=2:duration=first:normalize=0[emenda];[emenda][meio]concat=n=2:v=0:a=1,'
              'loudnorm=I=-37:TP=-9,aresample=48000[o]', '-map', '[o]', '-ac', '2', volta])
        if duracao(volta) < 30:
            raise RuntimeError('chuva vazia: a montagem ficaria presa repetindo um arquivo sem som')
        _run(['ffmpeg', '-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', tmp / 'v.txt',
              '-f', 'concat', '-safe', '0', '-i', tmp / 'a.txt', '-stream_loop', '-1', '-i', volta,
              '-filter_complex', f'[1:a][2:a]amix=inputs=2:duration=first:normalize=0,afade=t=in:d=4,'
              f'afade=t=out:st={t - 30:.1f}:d=30,alimiter=limit=0.7[a]',
              '-map', '0:v', '-map', '[a]', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '160k', '-t', f'{t:.3f}',
              '-movflags', '+faststart', saida / 'maratona.mp4'])
    (saida / 'capitulos.txt').write_text(capitulos(itens) + '\n', encoding='utf-8')
    resumo = {'duracao_s': round(t, 1), 'historias': itens}
    (saida / 'resumo.json').write_text(json.dumps(resumo, ensure_ascii=False, indent=1), encoding='utf-8')
    return resumo


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--episodios', required=True)
    a.add_argument('--saida', required=True, type=Path)
    a.add_argument('--baixados', type=Path)
    args = a.parse_args()
    r = montar(args.episodios.split(','), args.saida.resolve(), (args.baixados or args.saida / 'baixados').resolve())
    print(f"{len(r['historias'])} histórias, {tempo(r['duracao_s'])}")


if __name__ == '__main__':
    sys.exit(main())
