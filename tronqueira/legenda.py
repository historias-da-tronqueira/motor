"""Conserto de tempos de legenda (achado do relatório de pré-execução de 17/11/2026).

O defeito: quando o alinhamento do Whisper espreme as últimas palavras de um bloco no fim da cena, a legenda que
recebe essas palavras sai com fim antes do início (EP-0001, legendas 151 e 152: 06:21,170 --> 06:21,130) e o texto
some da tela; a legenda anterior fica parada vários segundos com o tempo que era das outras.

O conserto: acha cada sequência de legendas com tempo impossível (fim <= início, ou começo antes do fim da anterior),
junta a anterior quando ela está esticada demais para o tamanho do texto, e redistribui a janela entre o início dessa
anterior e o começo da próxima legenda boa, proporcional ao número de caracteres."""
import re

CPS = 15.0            # caracteres por segundo de leitura confortável
MIN_S = 0.7           # legenda mais curta aceitável
ESTICADA = 2.5        # anterior com duração > 2,5x o necessário para o texto entra na redistribuição
FOLGA = 0.04


def ler(texto: str) -> list:
    """[[ini, fim, texto]] a partir de um .srt."""
    def seg(s):
        h, m, r = s.split(':')
        sec, ms = r.split(',')
        return int(h) * 3600 + int(m) * 60 + int(sec) + int(ms) / 1000

    saida = []
    for b in re.split(r'\n\s*\n', texto.strip().lstrip('\ufeff')):
        linhas = b.strip().splitlines()
        if len(linhas) < 2:
            continue
        m = re.match(r'(\d\d:\d\d:\d\d,\d{3}) --> (\d\d:\d\d:\d\d,\d{3})', linhas[1])
        if m:
            saida.append([seg(m.group(1)), seg(m.group(2)), '\n'.join(linhas[2:])])
    return saida


def _tempo(s: float) -> str:
    ms = round(s * 1000)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    seg, ms = divmod(ms, 1000)
    return f'{h:02d}:{m:02d}:{seg:02d},{ms:03d}'


def escrever(blocos: list) -> str:
    return '\n'.join(f'{n}\n{_tempo(a)} --> {_tempo(z)}\n{t}\n' for n, (a, z, t) in enumerate(blocos, 1))


def _ruim(blocos, i) -> bool:
    a, z, _ = blocos[i]
    return z - a < MIN_S or (i > 0 and a < blocos[i - 1][1] - 0.001)


def consertar(blocos: list) -> tuple:
    """Devolve (blocos consertados, número de legendas mexidas)."""
    b = [list(x) for x in blocos]
    mexidas, i = 0, 0
    while i < len(b):
        if not _ruim(b, i):
            i += 1
            continue
        ini = i
        fim = i
        while fim + 1 < len(b) and _ruim(b, fim + 1):
            fim += 1
        if ini > 0:
            a, z, t = b[ini - 1]
            if z - a > ESTICADA * max(MIN_S, len(t) / CPS):
                ini -= 1
        comeco = b[ini][0] if ini == i - 1 else (b[ini - 1][1] + FOLGA if ini > 0 else b[ini][0])
        if fim + 1 < len(b):
            final = b[fim + 1][0] - FOLGA
        else:
            final = max(b[fim][1], comeco + sum(max(MIN_S, len(x[2]) / CPS) for x in b[ini:fim + 1]))
        if final - comeco < MIN_S * (fim - ini + 1):
            final = comeco + MIN_S * (fim - ini + 1)   # sem janela: o mínimo legível, mesmo encostando na próxima
        total = sum(max(1, len(x[2])) for x in b[ini:fim + 1])
        t0 = comeco
        for k in range(ini, fim + 1):
            dur = (final - comeco) * max(1, len(b[k][2])) / total
            b[k][0], b[k][1] = round(t0, 3), round(t0 + dur - (FOLGA if k < fim else 0), 3)
            t0 += dur
        mexidas += fim - ini + 1
        i = fim + 1
    return b, mexidas
