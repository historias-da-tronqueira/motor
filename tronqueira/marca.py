"""Marca do canal desenhada por código (aprovada pelo titular em 16/11/2026): a tronqueira, casinha escura com a
chama acesa na porta, sobre um disco âmbar. É o avatar em todas as redes e o selo das miniaturas.

Formas cheias, sem traço fino e sem texto: é o que continua legível em 32 px (docs/pesquisas/BENCHMARK_NICHO.md)."""
import math

from PIL import Image, ImageDraw

NOITE = (14, 17, 22)
AMBAR = (232, 163, 61)
OURO = (201, 162, 39)
CREME = (246, 226, 178)
PORTA = (60, 30, 8)
BRANCO_QUENTE = (255, 244, 220)


def chama(d: ImageDraw.ImageDraw, cx: float, base_y: float, w: float, h: float, fill):
    """Gota com a ponta para cima, base em base_y."""
    pts = []
    for i in range(181):
        t = 2 * math.pi * i / 180
        pts.append((cx + w / 2 * math.sin(t) * abs(math.sin(t / 2)) ** 1.3, base_y - h / 2 - (h / 2) * math.cos(t)))
    d.polygon(pts, fill=fill)


def casa(d: ImageDraw.ImageDraw, S: float, ox: float, oy: float, cor_casa, cor_porta, cor_chama, cor_miolo):
    """Tronqueira numa caixa SxS a partir de (ox, oy): telhado com beiral, porta em arco, chama na porta."""
    u = S / 100

    def P(x, y):
        return ox + x * u, oy + y * u

    d.polygon([P(50, 6), P(96, 46), P(86, 46), P(86, 94), P(14, 94), P(14, 46), P(4, 46)], fill=cor_casa)
    x0, x1, yt, yb = 29, 71, 46, 94
    r = (x1 - x0) / 2
    d.pieslice([P(x0, yt), P(x1, yt + 2 * r)], 180, 360, fill=cor_porta)
    d.rectangle([P(x0, yt + r), P(x1, yb)], fill=cor_porta)
    cx = ox + 50 * u
    chama(d, cx, oy + 89 * u, 26 * u, 44 * u, cor_chama)
    chama(d, cx, oy + 88 * u, 12 * u, 22 * u, cor_miolo)


def avatar(n: int = 800) -> Image.Image:
    """Quadrado n x n (as redes recortam em círculo): disco âmbar, casa escura, chama acesa."""
    N = n * 2
    im = Image.new('RGB', (N, N), NOITE)
    d = ImageDraw.Draw(im)
    d.ellipse([0, 0, N, N], fill=AMBAR)
    S = N * 0.66
    casa(d, S, (N - S) / 2, N * 0.15, NOITE, PORTA, AMBAR, BRANCO_QUENTE)
    return im.resize((n, n), Image.LANCZOS)


def selo(n: int = 112) -> Image.Image:
    """O avatar em círculo, com um aro escuro fino para separar de fundos claros. RGBA n x n."""
    N = n * 4
    av = avatar(N).convert('RGBA')
    m = Image.new('L', (N, N), 0)
    ImageDraw.Draw(m).ellipse([0, 0, N - 1, N - 1], fill=255)
    av.putalpha(m)
    aro = N // 12
    base = Image.new('RGBA', (N + aro, N + aro), (0, 0, 0, 0))
    ImageDraw.Draw(base).ellipse([0, 0, base.width - 1, base.height - 1], fill=(8, 9, 12, 230))
    base.alpha_composite(av, (aro // 2, aro // 2))
    return base.resize((n, n), Image.LANCZOS)
