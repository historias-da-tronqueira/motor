"""Piloto da trilha: cenas reais com voz e imagem idênticas, para escuta cega (HT-FLOW-EDIT-001).

Parte 1, nível: a trilha atual e mais dois níveis, com a mesma faixa. Parte 2, escolha: A0 sem música; B uma faixa por ato
(regra vigente); A a folha de trilha (tronqueira/cues.py). Na parte 2 as faixas são igualadas em volume e tocam na mesma
distância da voz, para o teste medir a escolha e não o volume. Nada é gerado, gasto ou publicado: voz e vídeo vêm do
release do episódio e as músicas são as CC0 já aprovadas.

A voz seca de cada bloco é achada dentro da gravação do ato por correlação com o vídeo pronto, então a sincronia é a
publicada. O ganho final é um só por episódio (o loudnorm da produção daria um a cada versão e mudaria a voz).

    piloto_trilha.py montar --midia PASTA --saida PASTA     PASTA/EP-0029/{roteiro.json,voz/ato1.wav,video_1080p.*}
    piloto_trilha.py diagnosticar --midia PASTA --saida PASTA     o que máquina mede; não é escuta
    piloto_trilha.py cultural --saida PASTA                       páginas curtas: nível e cenas sensíveis
    piloto_trilha.py apurar --saida PASTA resposta1.json resposta2.json

montar grava medidas.json, clipes/, chave.json (qual versão é qual, por revisor) e uma página de escuta por revisor.
Precisa de numpy.
"""
import argparse
import base64
import json
import random
import re
import statistics
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import montagem, render  # noqa: E402

PLANO = RAIZ / 'data' / 'piloto_trilha.json'
MODELO = RAIZ / 'scripts' / 'piloto_trilha.html'
VERSOES = ('A0', 'B', 'A')
ANTES_S, DEPOIS_S, SR = 7.0, 5.0, 48000
PESOS = {'intencao': .30, 'clareza': .25, 'cultura': .25, 'encaixe': .10, 'mistura': .10}
NUCLEO = ('intencao', 'clareza', 'cultura')


def _pcm(arq, sr=SR, de=None, dur=None):
    import numpy as np
    corte = (['-ss', f'{de:.4f}'] if de is not None else []) + ['-i', str(arq)] + (['-t', f'{dur:.4f}'] if dur else [])
    r = subprocess.run(['ffmpeg', '-v', 'error', *corte, '-ac', '1', '-ar', str(sr), '-f', 'f32le', '-'], capture_output=True, check=True)
    return np.frombuffer(r.stdout, dtype='<f4')


def _gravar(arq, x, sr=SR):
    import numpy as np
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'f32le', '-ar', str(sr), '-ac', '1', '-i', '-', '-c:a', 'pcm_s16le', str(arq)],
                   input=np.asarray(x, dtype='<f4').tobytes(), check=True)


def _posicao(trecho, onde) -> tuple:
    """(amostra em que `trecho` melhor casa dentro de `onde`, correlação normalizada)."""
    import numpy as np
    n = 1 << (len(trecho) + len(onde)).bit_length()
    c = np.fft.irfft(np.fft.rfft(onde, n) * np.conj(np.fft.rfft(trecho, n)), n)[:len(onde) - len(trecho) + 1]
    soma = np.concatenate(([0.0], np.cumsum(onde.astype('f8') ** 2)))
    norma = np.sqrt(np.maximum(soma[len(trecho):] - soma[:-len(trecho)], 1e-9)) * np.linalg.norm(trecho)
    k = int(np.argmax(c / norma))
    return k, float(c[k] / norma[k])


def voz_dos_blocos(pasta: Path, rot: dict, tl: dict, destino: Path) -> tuple:
    """Voz seca por bloco, com a duração exata da linha do tempo publicada. ({ordem: wav}, menor correlação)."""
    atos = {a: [_pcm(pasta / 'voz' / f'ato{a}.wav', sr) for sr in (SR, 8000)] for a in {b.get('ato', 1) for b in rot['blocos']}}
    out, pior = {}, 1.0
    for b, t in zip(rot['blocos'], tl['cenas']):
        ato, leve = atos[b.get('ato', 1)]
        alvo = _pcm(pasta / 'video_1080p.mp4', 8000, t['inicio'], t['fala_s'])
        k, r = _posicao(alvo, leve)
        ini = k * SR // 8000
        out[b['ordem']] = destino / f"b{b['ordem']:02d}.wav"
        _gravar(out[b['ordem']], ato[ini:ini + round(t['fala_s'] * SR)])
        pior = min(pior, r)
    return out, pior


def _lufs(arq, pico=False) -> dict:
    r = subprocess.run(['ffmpeg', '-nostats', '-i', str(arq), '-af', f"ebur128{'=peak=true' if pico else ''}", '-f', 'null', '-'],
                       capture_output=True, text=True).stderr
    achar = lambda rx: float(re.findall(rx, r)[-1])
    return {'lufs': achar(r'I:\s+(-?[\d.]+) LUFS'), **({'pico': achar(r'Peak:\s+(-?[\d.]+) dBFS')} if pico else {})}


def base_do_episodio(cenas: list, tl: dict, pasta: Path) -> list:
    """Entradas fixas da mistura (fala com efeitos, ambiente e fundo de sala): as mesmas em todas as versões."""
    pasta.mkdir(parents=True, exist_ok=True)
    partes = []
    for c, x in zip(cenas, tl['cenas']):
        partes.append(pasta / f"{c['scene_id']}.wav")
        render._audio_da_cena(c, x['duracao_s'], partes[-1])
    (pasta / 'l.txt').write_text(''.join(f"file '{p}'\n" for p in partes))
    render._run(['ffmpeg', '-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', str(pasta / 'l.txt'), '-c', 'copy', str(pasta / 'fala.wav')])
    render._faixa_de_ambiente(cenas, tl, pasta / 'amb.wav', pasta)
    # o primeiro -i ocupa o lugar do vídeo; o fundo de sala é sorteado, então fica gravado uma vez só
    render._run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-t', f"{tl['total_s']:.3f}", '-i', render.FUNDO_SALA, str(pasta / 'sala.wav')])
    return [x for f in ('fala', 'fala', 'amb', 'sala') for x in ('-i', str(pasta / f'{f}.wav'))]


def mixar(base: list, cenas: list, tl: dict, pasta: Path, volume: float, so_trilha=False):
    """Mistura sem o ganho final (ou só a trilha já abaixada). None se so_trilha e nada toca."""
    pasta.mkdir(parents=True, exist_ok=True)
    tem = render._faixa_de_trilha(cenas, tl, pasta / 'faixa.wav', pasta)
    if so_trilha and not tem:
        return None
    saida = pasta / ('trilha.wav' if so_trilha else 'mix.wav')
    render._run(['ffmpeg', '-y', '-v', 'error', *base, *(['-i', str(pasta / 'faixa.wav')] if tem else []), '-filter_complex',
                 render._mistura(tem, so_trilha, volume), '-map', '[mx]', '-t', f"{tl['total_s']:.3f}", '-c:a', 'pcm_f32le', str(saida)])
    return saida


def igualar(faixa: Path, pasta: Path, alvo=-23.0) -> Path:
    """Cópia da faixa em -23 LUFS: as aprovadas vão de -26 a -22, e a mais alta ganharia pela altura."""
    out = pasta / f'{faixa.stem}.wav'
    if not out.exists():
        pasta.mkdir(parents=True, exist_ok=True)
        render._run(['ffmpeg', '-y', '-v', 'error', '-i', str(faixa), '-af', f"volume={alvo - _lufs(faixa)['lufs']:.2f}dB", '-c:a', 'pcm_f32le', str(out)])
    return out


def distancia(voz, trilha, de: float, ate: float, pasta: Path):
    """LU entre voz e música só onde há fala ativa, na mesma janela. None se a música não toca ali."""
    import numpy as np
    a, b = int(de * SR), int(ate * SR)
    v, m = voz[a:b], trilha[a:b]
    q = SR // 20
    n = min(len(v), len(m)) // q
    nivel = 20 * np.log10(np.sqrt((v[:n * q].reshape(n, q) ** 2).mean(1)) + 1e-9)
    ativa = np.repeat(nivel > nivel.max() - 25, q)
    if np.abs(m).max() < 1e-4 or ativa.sum() < SR:
        return None
    _gravar(pasta / 'v.wav', v[:n * q][ativa])
    _gravar(pasta / 'm.wav', np.clip(m[:n * q][ativa] * 8, -1, 1))      # +18 dB só para medir longe do piso
    return round(_lufs(pasta / 'v.wav')['lufs'] - _lufs(pasta / 'm.wav')['lufs'] + 20 * np.log10(8), 1)


def montar(midia: Path, saida: Path):
    plano = json.loads(PLANO.read_text(encoding='utf-8'))
    (saida / 'clipes').mkdir(parents=True, exist_ok=True)
    medidas = {'episodios': {}, 'cenas': {}}
    for ep, folha in plano['folhas'].items():
        pasta, trab = midia / ep, saida / 'mix' / ep
        rot = json.loads((pasta / 'roteiro.json').read_text(encoding='utf-8'))
        tl = json.loads((pasta / 'video_1080p.timeline.json').read_text(encoding='utf-8'))
        (trab / 'voz').mkdir(parents=True, exist_ok=True)
        auds, r = voz_dos_blocos(pasta, rot, tl, trab / 'voz')
        nada = {b['ordem']: None for b in rot['blocos']}
        legado = montagem.cenas_do_roteiro(rot, nada, auds)[0]
        por_igual = lambda cs: [{**c, 'trilha': c['trilha'] and igualar(Path(c['trilha']), saida / 'faixas')} for c in cs]
        cenas = {'A0': [{**c, 'trilha': None} for c in legado], 'B': por_igual(legado),
                 'A': por_igual(montagem.cenas_do_roteiro(rot, nada, auds, cues=folha)[0])}
        base = base_do_episodio(legado, tl, trab / 'base')
        voz = _pcm(trab / 'base' / 'fala.wav')
        medir = lambda cs, vol, nome: _pcm(mixar(base, cs, tl, trab / nome, vol, so_trilha=True))
        hoje = distancia(voz, medir(legado, render.VOLUME_TRILHA, 'atual'), 0, tl['total_s'], trab)
        igual = distancia(voz, medir(cenas['B'], render.VOLUME_TRILHA, 'B'), 0, tl['total_s'], trab)
        volume = lambda lu: render.VOLUME_TRILHA * 10 ** ((igual - lu) / 20)       # a compressão depende só da voz
        v2 = volume(plano['nivel_da_parte_2_lu'])
        versoes = {v: (cenas[v], v2) for v in VERSOES}
        if any(c['episodio'] == ep for c in plano['cenas_de_nivel']):
            versoes.update({n: (legado, render.VOLUME_TRILHA) if lu is None else (cenas['B'], volume(lu)) for n, lu in plano['niveis'].items()})
        mix = {v: mixar(base, cs, tl, trab / v, vol) for v, (cs, vol) in versoes.items()}
        nivel = {v: _lufs(m, pico=True) for v, m in mix.items()}
        ganho = min(render.ALVO_LUFS - nivel['B']['lufs'], -1.5 - max(n['pico'] for n in nivel.values()))
        trilhas = {v: medir(*versoes[v], v) for v in versoes if v != 'A0'}
        medidas['episodios'][ep] = {'correlacao_da_voz': round(r, 3), 'ganho_db': round(ganho, 2), 'voz_menos_musica_hoje_lu': hoje,
                                    'pico_final': {v: round(n['pico'] + ganho, 2) for v, n in nivel.items()}}
        for c in plano['cenas_de_nivel'] + plano['cenas']:
            if c['episodio'] != ep:
                continue
            i = next(i for i, b in enumerate(rot['blocos']) if b['ordem'] == c['foco'])
            x = tl['cenas'][i]
            de, ate = max(0, x['inicio'] - ANTES_S), min(tl['total_s'], x['fim'] + DEPOIS_S)
            render._run(['ffmpeg', '-y', '-v', 'error', '-ss', f'{de:.3f}', '-i', str(pasta / 'video_1080p.mp4'), '-t', f'{ate - de:.3f}', '-an',
                         '-vf', 'scale=480:270,fps=24', '-c:v', 'libx264', '-preset', 'slow', '-crf', '30', '-pix_fmt', 'yuv420p',
                         '-movflags', '+faststart', str(saida / 'clipes' / f"{c['id']}.mp4")])
            quais = plano['niveis'] if c in plano['cenas_de_nivel'] else VERSOES
            for v in quais:
                render._run(['ffmpeg', '-y', '-v', 'error', '-ss', f'{de:.3f}', '-i', str(mix[v]), '-t', f'{ate - de:.3f}', '-af',
                             f'volume={ganho:.2f}dB,afade=t=in:d=0.3,afade=t=out:st={ate - de - 0.5:.3f}:d=0.5', '-c:a', 'aac', '-b:a', '80k',
                             '-ar', '48000', '-map_metadata', '-1', '-movflags', '+faststart', str(saida / 'clipes' / f"{c['id']}_{v}.m4a")])
            faixa = lambda v: Path(versoes[v][0][i]['trilha']).stem if versoes[v][0][i].get('trilha') else 'silêncio'
            medidas['cenas'][c['id']] = {'episodio': ep, 'foco': c['foco'], 'janela_s': [round(de, 2), round(ate, 2)], 'faixas': {v: faixa(v) for v in quais},
                                         'voz_menos_musica_lu': {v: distancia(voz, trilhas[v], x['inicio'], x['fim'], trab) for v in quais if v in trilhas}}
        print(ep, json.dumps(medidas['episodios'][ep], ensure_ascii=False), flush=True)
    (saida / 'medidas.json').write_text(json.dumps(medidas, ensure_ascii=False, indent=1), encoding='utf-8')
    chave = {r: sortear(plano) for r in ('R1', 'R2')}
    (saida / 'chave.json').write_text(json.dumps(chave, indent=1), encoding='utf-8')
    for r in chave:
        pagina(plano, chave[r], r, saida)


def pagina(plano: dict, ordem: dict, revisor: str, saida: Path, so=None, nome='Teste cego da trilha'):
    """Uma página por revisor, sozinha num arquivo. Nada nela diz qual versão é qual."""
    b64 = lambda f: base64.b64encode((saida / 'clipes' / f).read_bytes()).decode()
    itens = [{'id': c['id'], 'cena': c['intencao_da_cena'], 'nivel': c in plano['cenas_de_nivel'], 'video': b64(f"{c['id']}.mp4"),
              'audios': [b64(f"{c['id']}_{v}.m4a") for v in ordem[c['id']]]} for c in plano['cenas_de_nivel'] + plano['cenas'] if so is None or c['id'] in so]
    html = MODELO.read_text(encoding='utf-8').replace('__REVISOR__', revisor).replace('__ITENS__', json.dumps(itens, ensure_ascii=False))
    (saida / f'{nome} - revisor {revisor[1]}.html').write_text(html, encoding='utf-8')


def sortear(plano: dict) -> dict:
    """{cena: [versão tocada em 1º, 2º, 3º]}, sorteio diferente por revisor."""
    rnd = random.SystemRandom()
    return {**{c['id']: rnd.sample(list(plano['niveis']), 3) for c in plano['cenas_de_nivel']},
            **{c['id']: rnd.sample(VERSOES, 3) for c in plano['cenas']}}


def diagnosticar(midia: Path, saida: Path) -> dict:
    """O que dá para medir sem ouvido: a voz continua reconhecível em cada versão (Whisper contra o roteiro), pico, e a
    música que sobra onde a folha manda silêncio. Não diz se a música combina, emociona ou respeita: isso é escuta."""
    import difflib
    from tronqueira import alinhamento
    plano, medidas = (json.loads(f.read_text(encoding='utf-8')) for f in (PLANO, saida / 'medidas.json'))
    n, out = alinhamento.normalizar, {}
    for c in plano['cenas_de_nivel'] + plano['cenas']:
        rot = json.loads((midia / c['episodio'] / 'roteiro.json').read_text(encoding='utf-8'))
        i = next(i for i, b in enumerate(rot['blocos']) if b['ordem'] == c['foco'])
        foco = [w for w in map(n, rot['blocos'][i]['narracao'].split()) if w]
        out[c['id']] = {'intencao': c['intencao_da_cena'], 'narracao': rot['blocos'][i]['narracao'], 'versoes': {}}
        for v, faixa in medidas['cenas'][c['id']]['faixas'].items():
            arq = saida / 'clipes' / f"{c['id']}_{v}.m4a"
            dito = [w for w in (n(p) for p, _, _ in alinhamento.transcrever(arq)) if w]
            casa = sum(m.size for m in difflib.SequenceMatcher(None, foco, dito, autojunk=False).get_matching_blocks())
            out[c['id']]['versoes'][v] = {'faixa': faixa, 'palavras_reconhecidas': round(casa / len(foco), 3), 'pico_db': _lufs(arq, pico=True)['pico'],
                                          'voz_menos_musica_lu': medidas['cenas'][c['id']]['voz_menos_musica_lu'].get(v)}
        print(c['id'], {v: x['palavras_reconhecidas'] for v, x in out[c['id']]['versoes'].items()}, flush=True)
    (saida / 'diagnostico.json').write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    return out


# ---------------- apuração ----------------

def nota(n: dict) -> float:
    return round(sum(PESOS[k] * n[k] for k in PESOS), 2)


def apurar_nivel(plano: dict, chave: dict, respostas: list) -> dict:
    """Parte 1: o nível mais escolhido entre os que ninguém disse cobrir a voz. Empate fica com o mais baixo."""
    votos, cobre = {n: 0 for n in plano['niveis']}, set()
    for r in respostas:
        for c in plano['cenas_de_nivel']:
            x, ordem = r['cenas'].get(c['id']) or {}, chave[r['revisor']][c['id']]
            if str(x.get('preferida')) in ('1', '2', '3'):
                votos[ordem[int(x['preferida']) - 1]] += 1
            cobre |= {v for i, v in enumerate(ordem) if 'cobre a voz' in ((x.get(str(i + 1)) or {}).get('veto') or [])}
    if sum(votos.values()) < 2 * len(plano['cenas_de_nivel']):
        return {'nivel': 'PENDENTE', 'votos': votos}
    ficam = [n for n in votos if n not in cobre] or ['atual']
    return {'nivel': max(ficam, key=lambda n: votos[n]), 'votos': votos, 'cobriram_a_voz': sorted(cobre)}


def apurar(plano: dict, chave: dict, respostas: list) -> dict:
    """Parte 2. respostas: [{'revisor': 'R1', 'cenas': {'C01': {'1': {'notas': {...}, 'veto': [...]}, ..., 'preferida': '2' ou 'empate'}}}].
    Sem dois revisores e todas as cenas, o resultado é PENDENTE: nota que falta não é inventada."""
    por = {}
    for r in respostas:
        for cid, x in r['cenas'].items():
            ordem = chave[r['revisor']][cid]
            d = {v: x[str(i + 1)] for i, v in enumerate(ordem) if set(PESOS) <= set((x.get(str(i + 1)) or {}).get('notas') or {})}
            if len(d) == 3 and x.get('preferida'):
                p = x['preferida']
                por.setdefault(cid, {})[r['revisor']] = {'v': d, 'preferida': 'empate' if p == 'empate' else ordem[int(p) - 1]}
    ids = [c['id'] for c in plano['cenas']]
    faltam = [c for c in ids if len(por.get(c, {})) < 2]
    if faltam:
        return {'decisao': 'PENDENTE', 'faltam': faltam}
    linhas, ok = {}, 0
    for c in ids:
        rs = por[c].values()
        media = {v: round(statistics.mean(nota(r['v'][v]['notas']) for r in rs), 2) for v in VERSOES}
        nucleo = {k: statistics.mean(r['v']['A']['notas'][k] for r in rs) for k in NUCLEO}
        veto = sorted({z for r in rs for z in r['v']['A'].get('veto') or []})
        aceita = all(r['preferida'] in ('A', 'empate') for r in rs)
        passou = aceita and not veto and media['A'] >= 8 and min(nucleo.values()) >= 8
        ok += passou
        linhas[c] = {'media': media, 'veto_A': veto, 'preferidas': [r['preferida'] for r in rs], 'passou': passou}
    dif = lambda v: round(statistics.median(l['media'][v] - l['media']['A0'] for l in linhas.values()), 2)
    acordo = round(sum(len(set(l['preferidas'])) == 1 for l in linhas.values()) / len(ids), 2)
    vetos = [c for c, l in linhas.items() if l['veto_A']]
    return {'decisao': 'ADOTAR' if ok >= .8 * len(ids) and not vetos else 'MANTER A REGRA ATUAL', 'aprovadas': ok, 'de': len(ids), 'vetos': vetos,
            'mediana_A_menos_A0': dif('A'), 'mediana_B_menos_A0': dif('B'), 'acordo_na_preferida': acordo, 'cenas': linhas}


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('acao', choices=['montar', 'diagnosticar', 'cultural', 'apurar'])
    p.add_argument('respostas', nargs='*')
    p.add_argument('--midia', type=Path)
    p.add_argument('--saida', type=Path, required=True)
    a = p.parse_args()
    if a.acao == 'montar':
        montar(a.midia, a.saida)
    elif a.acao == 'diagnosticar':
        diagnosticar(a.midia, a.saida)
    elif a.acao == 'cultural':      # só o que máquina não decide: o nível e as cenas sensíveis, com a chave já sorteada
        pl, ch = (json.loads(f.read_text(encoding='utf-8')) for f in (PLANO, a.saida / 'chave.json'))
        so = {c['id'] for c in pl['cenas_de_nivel']} | {c['id'] for c in pl['cenas'] if c['sensivel']}
        for r in ch:
            pagina(pl, ch[r], r, a.saida, so, 'Escuta cultural da trilha')
    else:
        ler = lambda f: json.loads(Path(f).read_text(encoding='utf-8'))
        args = ler(PLANO), ler(a.saida / 'chave.json'), [ler(f) for f in a.respostas]
        print(json.dumps({'parte_1': apurar_nivel(*args), 'parte_2': apurar(*args)}, ensure_ascii=False, indent=1))
