"""Monta uma coletânea: episódios completos do canal em sequência, num vídeo só de uns 45 min (01/01/2027).

Por que: 46% do tempo de exibição do canal é na TV e os vizinhos publicam vídeo de 20 min ou mais; os episódios têm 7.
A coletânea dá uma sessão inteira ao mesmo público sem gastar geração nova.

Diferente da maratona (voz, chuva e tela escura): aqui entram as cenas, a locução e a trilha de cada episódio. Entre uma
história e outra há um cartão de 5 s com o nome da próxima. O fecho "A vela apagou. Mas a história continua andando por
aí." sai do meio e fica só no fim: repetido seis vezes, é convite para ir embora.

Cada história em metadados.json: {"episodio", "nome", "sub", "fim" (segundo do corte do fecho), "imagem"}."""
import json
import tempfile
from pathlib import Path

from maratona import CHUVA, FONTE, RAIZ, _run, capitulos, duracao, tempo

FPS, CARTAO, SAIDA = 30, 5.0, 0.7
TITULO = RAIZ / 'assets/fontes/Anton-Regular.ttf'
AUDIO = 'aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo'
QUADRO = ('scale=1920:1080:force_original_aspect_ratio=increase:flags=lanczos,crop=1920:1080,setsar=1,'
          f'fps={FPS},format=yuv420p')
CODIFICA = ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '21', '-g', FPS * 2, '-video_track_timescale', '90000',
            '-c:a', 'aac', '-b:a', '192k', '-ar', '48000']


def baixar(ep: str, nomes: list, destino: Path) -> Path:
    import subprocess
    from tronqueira.config import repo_dados
    destino = destino / ep
    destino.mkdir(parents=True, exist_ok=True)
    repo = f'repos/{repo_dados()}'
    rel = json.loads(_run(['gh', 'api', f'{repo}/releases/tags/midia-{ep}']))
    ids, p = {}, 1
    while True:
        lote = json.loads(_run(['gh', 'api', f"{repo}/releases/{rel['id']}/assets?per_page=100&page={p}"]))
        ids.update({a['name']: a['id'] for a in lote})
        if len(lote) < 100:
            break
        p += 1
    for n in nomes:
        arq = destino / n
        if not arq.exists() or not arq.stat().st_size:
            with open(arq, 'wb') as f:
                subprocess.run(['gh', 'api', '-H', 'Accept: application/octet-stream',
                                f'{repo}/releases/assets/{ids[n]}'], stdout=f, check=True)
    return destino


def historia(video: Path, fim: float | None, destino: Path, primeira: bool) -> float:
    """O episódio até `fim`, com a imagem e o som saindo juntos. Sem `fim` (a última), vai até o último quadro."""
    d = round((fim or duracao(video)) * FPS) / FPS
    sai = SAIDA if fim else 1.5
    entra = '' if primeira else 'fade=t=in:d=0.4,'
    som = '' if primeira else 'afade=t=in:d=0.3,'
    _run(['ffmpeg', '-y', '-v', 'error', '-i', video, '-filter_complex',
          f'[0:v]{QUADRO},{entra}fade=t=out:st={d - sai:.3f}:d={sai}[v];'
          f'[0:a]{AUDIO},{som}afade=t=out:st={d - sai:.3f}:d={sai},apad[a]',
          '-map', '[v]', '-map', '[a]', '-t', f'{d:.3f}', *CODIFICA, destino])
    return d


def cartao(imagem: Path, n: int, nome: str, sub: str, destino: Path, tmp: Path) -> float:
    textos = {}
    for k, v in (('num', f'HISTÓRIA {n}'), ('nome', nome.upper()), ('sub', sub)):
        textos[k] = tmp / f'{k}.txt'
        textos[k].write_text(v, encoding='utf-8')
    linha = lambda k, fonte, tam, cor, y: (  # noqa: E731
        f"drawtext=fontfile='{fonte}':textfile='{textos[k]}':fontsize={tam}:fontcolor={cor}:x=140:y={y}:"
        'shadowcolor=black@0.9:shadowx=3:shadowy=4')
    _run(['ffmpeg', '-y', '-v', 'error', '-loop', '1', '-framerate', FPS, '-t', CARTAO, '-i', imagem,
          '-ss', '20', '-t', CARTAO, '-i', CHUVA, '-filter_complex',
          f'[0:v]{QUADRO},eq=brightness=-0.07:saturation=0.9,'
          f"{linha('num', FONTE, 54, '0xF1C76A', 690)},{linha('nome', TITULO, 118, 'white', 756)},"
          f"{linha('sub', FONTE, 58, '0xF1E3C4', 912)},fade=t=in:d=0.5,fade=t=out:st={CARTAO - 0.5}:d=0.5[v];"
          f'[1:a]{AUDIO},loudnorm=I=-34:TP=-8,aresample=48000,afade=t=in:d=0.8,'
          f'afade=t=out:st={CARTAO - 0.8}:d=0.8,apad[a]',
          '-map', '[v]', '-map', '[a]', '-t', CARTAO, *CODIFICA, destino])
    return CARTAO


def montar(historias: list, saida: Path, baixados: Path) -> dict:
    saida.mkdir(parents=True, exist_ok=True)
    itens, partes, t = [], [], 0.0
    with tempfile.TemporaryDirectory(dir=saida) as tmp:
        tmp = Path(tmp)
        for n, h in enumerate(historias):
            ultima = n == len(historias) - 1
            if not ultima and not h.get('fim'):
                raise ValueError(f"{h['episodio']}: falta o ponto de corte do fecho")
            imagem = h.get('imagem') or 'thumbs__b91.png'
            pasta = baixar(h['episodio'], ['video_1080p.mp4'] + ([imagem] if n else []), baixados)
            inicio = t
            if n:
                c = tmp / f'{n:02d}_c.mp4'
                t += cartao(pasta / imagem, n + 1, h['nome'], h['sub'], c, tmp)
                partes.append(c)
            v = tmp / f'{n:02d}_h.mp4'
            d = historia(pasta / 'video_1080p.mp4', None if ultima else h['fim'], v, n == 0)
            partes.append(v)
            t += d
            itens.append({'episodio': h['episodio'], 'titulo': f"{h['nome']}: {h['sub']}", 'inicio': round(inicio, 1),
                          'duracao': round(d, 1)})
            print(h['episodio'], tempo(t), flush=True)
        (tmp / 'l.txt').write_text(''.join(f"file '{p}'\n" for p in partes), encoding='utf-8')
        # o vídeo entra como está; o som é refeito inteiro para não sobrar estalo de emenda de AAC
        _run(['ffmpeg', '-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', tmp / 'l.txt', '-c:v', 'copy',
              '-af', 'aresample=async=1:first_pts=0', '-c:a', 'aac', '-b:a', '192k', '-ar', '48000',
              '-movflags', '+faststart', saida / 'maratona.mp4'])
    (saida / 'capitulos.txt').write_text(capitulos(itens) + '\n', encoding='utf-8')
    resumo = {'duracao_s': round(t, 1), 'historias': itens}
    (saida / 'resumo.json').write_text(json.dumps(resumo, ensure_ascii=False, indent=1), encoding='utf-8')
    return resumo
