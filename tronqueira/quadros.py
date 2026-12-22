"""Montagem viva: vários enquadramentos da mesma pintura, trocando com a fala (22/12/2026).

Medido em 22/12: cada pintura ficava em média 15 s na tela, com zoom de 10%. Um Short de 80 s tinha 6 imagens e nenhum
corte entre elas. Aqui cada bloco continua com a sua própria pintura (decisão de 15/11), mas a câmera muda de lugar no
fim das frases, a cada 3 a 6 s: o assunto, o rosto de perto, o outro lado da cena. Não gera imagem nem chama modelo.

- planos: onde cortar dentro do bloco, sempre numa pausa da fala.
- enquadrar: para onde a câmera olha em cada plano.
- filtro: o filter_complex do ffmpeg com os planos em corte seco.
"""
from functools import lru_cache

ALVO_S, MIN_S, MAX_S = 4.2, 2.6, 6.5
PERTO = 1.38                 # mais que isso a pintura fica mole (o titular recusou o recorte de 55% em 15/11)
FAIXA_VERTICAL = 9 / 16 * 9 / 16   # largura da faixa 9:16 dentro de uma imagem 16:9
DETALHE_MIN = 0.55           # o outro lado só entra se tiver pelo menos isso do detalhe que há no assunto


def planos(dur: float, palavras: list = None) -> list:
    """[(início, fim)] que somam dur. palavras: [(texto, ini, fim)] no tempo do bloco; sem elas, divide por igual."""
    if dur < 2 * MIN_S:
        return [(0.0, dur)]
    n = max(1, round(dur / ALVO_S))
    fortes, fracos = [], []
    for k, (p, _, f) in enumerate(palavras or []):
        prox = palavras[k + 1][1] if k + 1 < len(palavras) else None
        if prox is None:
            continue
        t = (f + prox) / 2
        if p[-1:] in '.!?…"':
            fortes.append(t)
        elif p[-1:] in ',;:':
            fracos.append(t)
    cortes, t = [], 0.0
    while dur - t > MAX_S or (len(cortes) < n - 1 and dur - t >= 2 * MIN_S):
        def perto(lista):
            boas = [x for x in lista if t + MIN_S <= x <= min(t + MAX_S, dur - MIN_S)]
            return min(boas, key=lambda x: abs(x - t - ALVO_S)) if boas else None
        c = perto(fortes) or perto(fracos) or min(t + ALVO_S, dur - MIN_S)
        cortes.append(c)
        t = c
    bordas = [0.0, *cortes, dur]
    return list(zip(bordas[:-1], bordas[1:]))


@lru_cache(maxsize=256)
def _energia(imagem: str) -> tuple:
    """Quanto desenho há em cada coluna (0 a 1 da largura), em 96 colunas, e a altura média desse desenho."""
    import numpy as np
    from PIL import Image
    a = np.asarray(Image.open(imagem).convert('L').resize((192, 108)), dtype=float)
    g = np.abs(np.diff(a, axis=1, prepend=a[:, :1])) + np.abs(np.diff(a, axis=0, prepend=a[:1]))
    g[:8], g[-14:] = 0, 0        # céu e chão enganam
    return tuple(g.sum(axis=0).reshape(96, 2).sum(axis=1))


def outro_lado(imagem, cx: float, largura: float) -> float | None:
    """Centro da segunda área com mais desenho, longe do assunto. None se o resto da pintura for vazio."""
    try:
        e = _energia(str(imagem))
    except (OSError, ValueError):
        return None

    def soma(x):
        return sum(v for k, v in enumerate(e) if abs((k + 0.5) / 96 - x) <= largura / 2)
    meia = largura / 2
    opcoes = [x / 50 for x in range(51) if meia <= x / 50 <= 1 - meia and abs(x / 50 - cx) >= 0.75 * largura]
    if not opcoes:
        return None
    melhor = max(opcoes, key=soma)
    return melhor if soma(melhor) >= DETALHE_MIN * soma(min(max(cx, meia), 1 - meia)) else None


def enquadrar(n: int, imagem, cx: float = 0.5, cy: float = 0.36, vertical: bool = False) -> list:
    """n enquadramentos {x, y, z, mov}: x e y são o centro (0 a 1) e z a aproximação."""
    larg = FAIXA_VERTICAL if vertical else 1 / PERTO
    lado = outro_lado(imagem, cx, larg) if n >= 3 else None
    aberto = {'x': cx, 'y': 0.5, 'z': 1.0, 'mov': 'zoom_in'}
    rosto = {'x': cx, 'y': cy, 'z': PERTO, 'mov': 'zoom_in'}
    outro = {'x': lado, 'y': 0.5 if vertical else cy, 'z': 1.0 if vertical else PERTO, 'mov': 'pan_direita'}
    volta = {'x': cx, 'y': 0.45, 'z': 1.16, 'mov': 'zoom_out'}
    ordem = [aberto, rosto, outro if lado is not None else volta, volta if lado is not None else rosto]
    return [dict(ordem[k % len(ordem)]) for k in range(n)]


def filtro(partes: list, quadros_: list, total: float, tamanho: tuple, fps: int) -> str:
    """filter_complex de uma pintura (entrada 0, sem -loop) que sai em [q], com total segundos exatos em quadros."""
    lw, lh = tamanho
    n = len(partes)
    marcas = [round(a * fps) for a, _ in partes] + [max(1, round(total * fps))]
    saidas = ''.join(f'[i{k}]' for k in range(n))
    f = [f'[0:v]split={n}{saidas}' if n > 1 else '[0:v]null[i0]']
    for k, q in enumerate(quadros_):
        d = max(1, marcas[k + 1] - marcas[k])
        forca = 0.07 if d / fps < 8 else 0.10
        z = {'zoom_out': f'max({1 + forca}-{forca}*on/{d},1.0)', 'pan_direita': '1.08'}.get(
            q['mov'], f'min(1+{forca}*on/{d},{1 + forca})')
        x = f'(iw-iw/zoom)*on/{d}' if q['mov'] == 'pan_direita' else 'iw/2-(iw/zoom/2)'
        # a altura do recorte é a da pintura dividida pela aproximação; a largura segue a proporção da tela
        ch, cw = f"ih/{q['z']:.3f}", f"min(iw,ih/{q['z']:.3f}*{lw}/{lh})"
        f.append(f"[i{k}]crop='{cw}':'{ch}':'max(0,min(iw-ow,{q['x']:.3f}*iw-ow/2))':'max(0,min(ih-oh,{q['y']:.3f}*ih-oh/2))',"
                 f"scale={lw * 2}:{lh * 2}:flags=lanczos"
                 + (',unsharp=5:5:0.5:5:5:0.0' if q['z'] > 1.2 else '')
                 + f",setsar=1,zoompan=z='{z}':x='{x}':y='ih/2-(ih/zoom/2)':d={d}:s={lw}x{lh}:fps={fps},format=yuv420p[o{k}]")
    f.append(''.join(f'[o{k}]' for k in range(n)) + f'concat=n={n}:v=1:a=0[q]')
    return ';'.join(f)
