"""Abertura animada do Short: a pintura do primeiro bloco ganha movimento nos primeiros segundos (26/12/2026).

O clipe é feito no Google Flow com os créditos diários da conta, usando como primeiro quadro a própria pintura do
motor, recortada em 9:16. Por isso rosto, roupa e estilo não mudam. O clipe é opcional: sem clipe do dia, reprovado ou
com defeito, o corte sai exatamente como sempre saiu. O som do clipe é descartado; vale a mixagem do episódio.

- quadro_inicial: o recorte 9:16 da pintura que serve de primeiro quadro no Flow.
- conferir: portão técnico do arquivo (formato, duração, decodificação, quadro preto, congelado, primeiro quadro).
- encaixar: até onde o clipe vai dentro do bloco, sempre terminando num corte de quadros.planos (pausa da fala).
- filtro: o clipe (entrada 1) e, depois dele, os outros enquadramentos da pintura (entrada 0).
- aprovado: o registro de data/aberturas.json só vale com parecer aprovado e o sha256 do arquivo que foi visto.
"""
import hashlib
import json
import subprocess
from datetime import datetime, time, timedelta
from pathlib import Path

from . import quadros, shorts

DUR_MIN, DUR_MAX = 3.8, 15.5
LARGURA_MIN, ALTURA_MIN = 720, 1280
ESTICA_MAX = 1.12          # câmera até 12% mais lenta para o clipe terminar no fim da frase; mais que isso arrasta
FOLGA_S = 0.08             # o último quadro do clipe costuma repetir
SEMELHANCA_MIN = 0.80      # correlação do primeiro quadro com o recorte da pintura
MOVIMENTO_MIN = 1.0        # diferença média (0 a 255) entre o começo e o meio; abaixo disso é imagem parada
CRITERIOS = ('rosto_igual', 'maos_e_corpo_sem_deformacao', 'roupa_e_objetos_iguais', 'estilo_do_canal',
             'sem_texto_ou_marca', 'sem_personagem_novo', 'gesto_respeitoso')


def sha256(arquivo) -> str:
    return hashlib.sha256(Path(arquivo).read_bytes()).hexdigest()


def quadro_inicial(pintura, centro_x: float, destino=None, tamanho=(1080, 1920)):
    from PIL import Image
    img = Image.open(pintura).convert('RGB')
    larg = min(img.width, round(img.height * tamanho[0] / tamanho[1]))
    x = min(max(round(centro_x * img.width - larg / 2), 0), img.width - larg)
    img = img.crop((x, 0, x + larg, img.height)).resize(tamanho, Image.LANCZOS)
    if destino:
        img.save(destino, quality=95)
    return img


def _quadro(video, instante: float):
    """Quadro do vídeo em cinza, 72x128."""
    import numpy as np
    r = subprocess.run(['ffmpeg', '-v', 'error', '-ss', f'{instante:.3f}', '-i', str(video), '-frames:v', '1', '-vf',
                        'scale=72:128:force_original_aspect_ratio=increase,crop=72:128,format=gray', '-f', 'rawvideo', '-'],
                       capture_output=True)
    a = np.frombuffer(r.stdout, dtype='uint8')
    return a.reshape(128, 72).astype(float) if a.size == 72 * 128 else None


def conferir(clipe, pintura=None, centro_x: float = 0.5) -> dict:
    """Portão técnico. Rosto, mãos e gesto são conferidos por quem olha o clipe (parecer), não aqui."""
    import numpy as np
    erros, dur = [], 0.0
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(clipe)],
                       capture_output=True, text=True)
    info = json.loads(r.stdout or '{}')
    v = next((s for s in info.get('streams', []) if s['codec_type'] == 'video'), None)
    if not v:
        return {'ok': False, 'erros': ['arquivo sem faixa de vídeo'], 'duracao_s': 0.0}
    dur = float(v.get('duration') or info['format'].get('duration') or 0)
    w, h = int(v['width']), int(v['height'])
    n, d = (v.get('avg_frame_rate') or '0/1').split('/')
    fps = float(n) / float(d) if float(d) else 0.0
    if w < LARGURA_MIN or h < ALTURA_MIN or abs(w / h - 9 / 16) > 0.02:
        erros.append(f'formato {w}x{h} (precisa 9:16 com pelo menos {LARGURA_MIN}x{ALTURA_MIN})')
    if not DUR_MIN <= dur <= DUR_MAX:
        erros.append(f'duração {dur:.1f}s (de {DUR_MIN} a {DUR_MAX})')
    if fps < 23:
        erros.append(f'{fps:.0f} quadros por segundo (mínimo 23)')
    dec = subprocess.run(['ffmpeg', '-v', 'info', '-nostats', '-i', str(clipe), '-vf', 'blackdetect=d=0.2:pix_th=0.05',
                          '-an', '-f', 'null', '-'], capture_output=True, text=True)
    if dec.returncode:
        erros.append('erro ao decodificar')
    if 'black_start' in dec.stderr:
        erros.append('quadros pretos')
    ini, meio = _quadro(clipe, 0), _quadro(clipe, dur / 2)
    if ini is None or meio is None:
        erros.append('não consegui ler os quadros')
    else:
        if np.abs(ini - meio).mean() < MOVIMENTO_MIN:
            erros.append('imagem parada: sem movimento entre o começo e o meio')
        if pintura is not None:
            p = np.asarray(quadro_inicial(pintura, centro_x, tamanho=(72, 128)).convert('L'), dtype=float)
            c = float(np.corrcoef(ini.ravel(), p.ravel())[0, 1])
            if not c >= SEMELHANCA_MIN:
                erros.append(f'o primeiro quadro não é a pintura do bloco (semelhança {c:.2f})')
    return {'ok': not erros, 'erros': erros, 'duracao_s': round(dur, 2)}


def aprovado(registro: dict, clipe=None) -> list:
    """Motivos para não usar o registro; lista vazia = pode usar."""
    parecer = registro.get('parecer') or {}
    motivos = [f'parecer sem o critério {c}' for c in CRITERIOS if parecer.get(c) is not True]
    if registro.get('estado') != 'aprovado':
        motivos.append(f"estado {registro.get('estado')!r}")
    if not registro.get('sha256'):
        motivos.append('sem sha256 do clipe conferido')
    elif clipe is not None and sha256(clipe) != registro['sha256']:
        motivos.append('o arquivo não é o que foi conferido (sha256 diferente)')
    return motivos


def encaixar(partes: list, dur_clipe: float, ate: float = None) -> tuple:
    """(quantos planos o clipe cobre, segundos, fator de câmera lenta). (0, 0, 1) quando não cabe.
    ate: usa só o começo do clipe, quando o fim foi recusado na conferência."""
    util = min(dur_clipe - FOLGA_S, ate or dur_clipe)
    n = max((k for k, (_, fim) in enumerate(partes, 1) if fim <= util * ESTICA_MAX), default=0)
    if not n:
        return 0, 0.0, 1.0
    fim = partes[n - 1][1]
    return n, fim, max(1.0, fim / util)


def filtro(partes: list, imagem, cx: float, cy: float, total: float, tamanho: tuple, fps: int, dur_clipe: float,
           ate: float = None) -> str | None:
    """filter_complex com a pintura na entrada 0 e o clipe na 1, saindo em [q]. None se o clipe não cabe no bloco."""
    n, fim, lento = encaixar(partes, dur_clipe, ate)
    if not n:
        return None
    w, h = tamanho
    marca = max(1, round(fim * fps)) if n < len(partes) else max(1, round(total * fps))
    # range=tv: clipe em faixa completa de cor sairia yuvj420p e o portão do vertical recusaria o corte
    # tpad: se faltar um quadro na conta do fps, repete o último em vez de encurtar o bloco
    f = (f"[1:v]setpts=(PTS-STARTPTS)*{lento:.5f},fps={fps},scale={w}:{h}:force_original_aspect_ratio=increase:"
         f"flags=lanczos:out_range=tv,crop={w}:{h},unsharp=5:5:0.4:5:5:0.0,tpad=stop_mode=clone:stop_duration=1,"
         f"trim=end_frame={marca},setpts=PTS-STARTPTS,setsar=1,format=yuv420p,setparams=range=tv")
    if n == len(partes):
        return f + '[q]'
    d = marca / fps
    resto = [(max(0.0, a - d), b - d) for a, b in partes[n:]]
    # o clipe faz o papel do plano aberto: depois dele a câmera já entra no rosto
    enq = quadros.enquadrar(len(resto) + 1, imagem, cx, cy, vertical=True)[1:]
    q = quadros.filtro(resto, enq, total - d, tamanho, fps)
    return f"{f}[abertura];{q[:-len('[q]')]}[resto];[abertura][resto]concat=n=2:v=1:a=0[q]"


def do_corte(registros: list, episodio: str, n: int) -> dict | None:
    """O registro mais novo daquele corte."""
    return next((r for r in reversed(registros) if r.get('episodio') == episodio and r.get('n') == n), None)


ENVIO_DIARIO = time(8, 23)  # publicar_shorts.yml, em São Paulo


def prazo(dia: str, hora: str) -> datetime:
    """A última manhã em que o Short ainda não subiu: a abertura precisa estar aplicada antes dela."""
    limite = datetime.fromisoformat(f'{dia}T{hora}') - timedelta(days=shorts.HORIZONTE_DIAS)
    envio = datetime.combine(limite.date(), ENVIO_DIARIO)
    return envio if envio >= limite else envio + timedelta(days=1)


def fila(registros: list, plano: list, agora: datetime) -> tuple:
    """(pedidos na ordem do prazo, [(pedido, motivo de ficar fora)]). Corte que ainda não está no plano vai por último."""
    agenda = {(p['episodio'], p['n']): p for p in plano}
    prontos, fora = [], []
    for ep, n in sorted({(r['episodio'], r['n']) for r in registros}):
        r = do_corte(registros, ep, n)
        if r.get('estado') != 'fila':
            continue
        p = agenda.get((ep, n))
        limite = prazo(p['dia'], p['hora']) if p else None
        if p and p['enviado']:
            fora.append((r, 'o Short já está no YouTube'))
        elif limite and limite <= agora:
            fora.append((r, 'o prazo passou'))
        else:
            prontos.append({**r, 'prazo': limite.strftime('%Y-%m-%d %H:%M') if limite else None})
    return sorted(prontos, key=lambda r: (r['prazo'] or '9', r['episodio'], r['n'])), fora
