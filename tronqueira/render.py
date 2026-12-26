"""Etapas 08 (linha do tempo) e 09 (render do longo) do pipeline.

Princípio do plano: a duração de cada imagem sai do ÁUDIO JÁ GERADO, nunca de estimativa por
palavras. Assim imagem e fala ficam sincronizadas sem ninguém conferir.

Entrada: lista de cenas, cada uma com imagem, áudio da narração e movimento de câmera.
Saída: MP4 16:9 1080p, SRT e um relatório de validação técnica (portão da etapa 09).
"""
import json
import re
import subprocess
import tempfile
from pathlib import Path

LARGURA, ALTURA, FPS = 1920, 1080, 30
ALVO_LUFS = -14.0          # referência de loudness do YouTube
TOLERANCIA_LU = 1.0
PAUSA_ENTRE_CENAS = 0.35   # respiro de silêncio depois de cada cena, em segundos
MOVIMENTOS = ('zoom_in', 'zoom_out', 'pan_esquerda', 'pan_direita')
FONTE_LEGENDA = Path(__file__).resolve().parents[1] / 'assets' / 'fontes' / 'CormorantGaramond.ttf'
VOLUME_AMBIENTE, VOLUME_EFEITO = 0.12, 0.45
VOLUME_TRILHA, FUSAO_TRILHA_S = 0.25, 3.0   # trilha CC0 (aprovadas em 15/11/2026), abaixando sob a voz
# Transições (14/11/2026, depois do piloto): o titular sentiu um "corte seco" na abertura. Causa medida no áudio:
# a tempestade do gancho caía para silêncio digital (o ambiente "silencio" não tem arquivo) e a imagem trocava
# no corte. Agora: o ambiente é uma faixa contínua com fusão entre cenas, há sempre um fundo de sala muito baixo,
# o efeito sai em fade e as imagens se fundem.
FUSAO_IMAGEM_S = 0.6       # fusão entre uma imagem e a seguinte (começa junto com a cena nova)
CORTE_S = 1 / 30           # passagem para um detalhe da mesma imagem: um quadro, ou seja, corte seco
SOBRA_S = 0.1              # quadros a mais no fim de cada clipe: o xfade precisa do primeiro vídeo até o fim da passagem
FUSAO_AMBIENTE_S = 1.2     # fusão entre o ambiente de uma cena e o da seguinte
FUNDO_SALA = 'anoisesrc=color=brown:amplitude=0.004:sample_rate=48000,lowpass=f=500,aformat=channel_layouts=stereo'


from . import quadros  # noqa: E402


class RenderInvalido(RuntimeError):
    pass


def _run(args):
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode != 0:
        raise RenderInvalido(f'{args[0]} falhou: {r.stderr[-800:]}')
    return r


def duracao(caminho) -> float:
    r = _run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(caminho)])
    return float(r.stdout.strip())


# ---------------- etapa 08: linha do tempo ----------------

def linha_do_tempo(cenas: list) -> dict:
    """Mede cada áudio e calcula início e fim exatos de cada cena."""
    t, itens = 0.0, []
    for c in cenas:
        if c.get('movement', 'zoom_in') not in MOVIMENTOS:
            raise ValueError(f"movimento inválido na cena {c['scene_id']}: {c.get('movement')}")
        fala = duracao(c['audio'])
        dur = round(fala + PAUSA_ENTRE_CENAS, 3)
        itens.append({'scene_id': c['scene_id'], 'inicio': round(t, 3), 'fim': round(t + dur, 3),
                      'fala_s': round(fala, 3), 'duracao_s': dur})
        t += dur
    total_fala = sum(i['fala_s'] for i in itens)
    total = round(t, 3)
    # portão da etapa 08: a soma bate com a narração (+ as pausas)
    assert abs(total - (total_fala + PAUSA_ENTRE_CENAS * len(itens))) < 0.01
    return {'cenas': itens, 'total_s': total}


# ---------------- etapa 09: render ----------------

def _filtro_movimento(mov: str, dur: float, recorte: dict = None, tamanho=None, assunto_x=None) -> str:
    """Ken Burns com zoompan. A imagem é ampliada antes para o movimento não tremer.
    recorte ({x, y, w, h} em fração da imagem): enquadra um detalhe antes do movimento (P4, imagem reaproveitada)."""
    quadros = max(1, round(dur * FPS))
    z_in = f"min(1+0.10*on/{quadros},1.10)"
    z_out = f"max(1.10-0.10*on/{quadros},1.0)"
    centro_x, centro_y = 'iw/2-(iw/zoom/2)', 'ih/2-(ih/zoom/2)'
    if mov == 'zoom_in':
        z, x, y = z_in, centro_x, centro_y
    elif mov == 'zoom_out':
        z, x, y = z_out, centro_x, centro_y
    elif mov == 'pan_esquerda':
        z, x, y = '1.10', f'(iw-iw/zoom)*(1-on/{quadros})', centro_y
    else:  # pan_direita
        z, x, y = '1.10', f'(iw-iw/zoom)*on/{quadros}', centro_y
    # detalhe: recorta e devolve um pouco da nitidez perdida na ampliação
    corte = (f"crop=iw*{recorte['w']}:ih*{recorte['h']}:iw*{recorte['x']}:ih*{recorte['y']},"
             f"scale={LARGURA}:{ALTURA}:flags=lanczos,unsharp=5:5:0.6:5:5:0.0,"
             if recorte else '')
    lw, lh = tamanho or (LARGURA, ALTURA)              # tamanho: (1080, 1920) nos cortes verticais
    # assunto_x (0 a 1): a faixa do corte vertical acompanha o assunto em vez de pegar o meio da imagem
    pos = f":'max(0,min(iw-ow,{assunto_x:.3f}*iw-ow/2))':0" if assunto_x is not None else ''
    return (f"{corte}scale={lw * 2}:{lh * 2}:force_original_aspect_ratio=increase,"
            f"crop={lw * 2}:{lh * 2}{pos},"
            f"zoompan=z='{z}':x='{x}':y='{y}':d={quadros}:s={lw}x{lh}:fps={FPS},"
            f"format=yuv420p")


def _filtro_legenda(arquivo_texto, dur: float) -> str:
    """Legenda curta (lugar, ano) no canto inferior esquerdo, entrando e saindo em fade."""
    fim = min(dur - 0.3, 6.0)
    alfa = f"if(lt(t,0.4),0,if(lt(t,1.0),(t-0.4)/0.6,if(lt(t,{fim - 0.6:.2f}),1,max(0,({fim:.2f}-t)/0.6))))"
    return (f",drawtext=fontfile='{FONTE_LEGENDA}':textfile='{arquivo_texto}':fontsize=58:fontcolor=0xE8A33D:"
            f"alpha='{alfa}':x=96:y=h-150:shadowcolor=black@0.8:shadowx=2:shadowy=2")


def _filtro_cartao(arquivo_texto, dur: float) -> str:
    """Cartão de fonte: discreto, no canto inferior esquerdo, entra aos 1,2 s e sai até os 6 s da cena."""
    fim = min(dur - 0.3, 6.0)
    alfa = f"if(lt(t,1.2),0,if(lt(t,1.8),(t-1.2)/0.6,if(lt(t,{fim - 0.6:.2f}),0.9,max(0,({fim:.2f}-t)/0.6*0.9))))"
    return (f",drawtext=fontfile='{FONTE_LEGENDA}':textfile='{arquivo_texto}':fontsize=36:fontcolor=0xF2EBDD:"
            f"alpha='{alfa}':x=96:y=h-120:box=1:boxcolor=black@0.35:boxborderw=14:"
            f"shadowcolor=black@0.8:shadowx=1:shadowy=1")


def _srt_tempo(s: float) -> str:
    ms = round(s * 1000)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    seg, ms = divmod(ms, 1000)
    return f'{h:02d}:{m:02d}:{seg:02d},{ms:03d}'


MAX_CARACTERES_LINHA = 42   # padrão de legenda para leitura confortável no celular


PALAVRAS_DE_LIGACAO = {'a', 'o', 'as', 'os', 'e', 'de', 'do', 'da', 'dos', 'das', 'em', 'no', 'na', 'nos', 'nas', 'um',
                       'uma', 'que', 'por', 'pra', 'para', 'com', 'se', 'ao', 'aos', 'à', 'às', 'nem', 'mas', 'seu', 'sua'}


def _linhas_de_legenda(palavras: list) -> list:
    """Agrupa [(palavra, ini, fim)] em legendas de até 42 caracteres. Cada frase é dividida no menor número de
    legendas possível, com tamanhos equilibrados (nada de "poderoso." sozinho na tela); entre as divisões possíveis,
    prefere depois de vírgula e evita terminar em palavra de ligação ("do", "que", "a"...)."""
    def tam(g):
        return len(' '.join(x[0] for x in g))

    frases, atual = [], []
    for p in palavras:
        atual.append(p)
        if p[0][-1:] in '.!?':
            frases.append(atual)
            atual = []
    if atual:
        frases.append(atual)

    def dividir(f):
        if tam(f) <= MAX_CARACTERES_LINHA or len(f) == 1:
            return [f]
        n = -(-tam(f) // MAX_CARACTERES_LINHA)            # número mínimo de legendas
        alvo = tam(f) / n
        melhor, nota_melhor = None, None
        for i in range(1, len(f)):
            esq = f[:i]
            if tam(esq) > MAX_CARACTERES_LINHA:
                break
            nota = abs(tam(esq) - alvo)
            if esq[-1][0][-1:] in ',;:':
                nota -= 8                                   # pausa natural: vale um pouco de desequilíbrio
            if esq[-1][0].lower() in PALAVRAS_DE_LIGACAO:
                nota += 30
            if melhor is None or nota < nota_melhor:
                melhor, nota_melhor = i, nota
        melhor = melhor or 1
        return [f[:melhor]] + dividir(f[melhor:])

    return [g for f in frases for g in dividir(f)]


def gerar_srt(cenas: list, tl: dict, max_palavras=12) -> str:
    """Legenda do vídeo. Com os tempos de cada palavra (alinhamento do Whisper), cada legenda aparece quando a primeira
    palavra é dita e some quando a última termina. Sem eles, distribui o texto pelo tempo de fala da cena."""
    linhas, n = [], 1
    for c, t in zip(cenas, tl['cenas']):
        if c.get('palavras'):
            grupos = _linhas_de_legenda(c['palavras'])
            for k, g in enumerate(grupos):
                ini = t['inicio'] + g[0][1]
                fim = min(t['inicio'] + g[-1][2] + 0.25, t['inicio'] + t['duracao_s'])
                if k + 1 < len(grupos):                       # nunca encosta na legenda seguinte
                    fim = min(fim, t['inicio'] + grupos[k + 1][0][1] - 0.04)
                linhas.append(f'{n}\n{_srt_tempo(ini)} --> {_srt_tempo(fim)}\n{" ".join(x[0] for x in g)}\n')
                n += 1
            continue
        palavras = c.get('texto', '').split()
        if not palavras:
            continue
        blocos = [palavras[i:i + max_palavras] for i in range(0, len(palavras), max_palavras)]
        por_palavra = t['fala_s'] / len(palavras)
        ini = t['inicio']
        for b in blocos:
            fim = ini + por_palavra * len(b)
            linhas.append(f'{n}\n{_srt_tempo(ini)} --> {_srt_tempo(fim)}\n{" ".join(b)}\n')
            n, ini = n + 1, fim
    from tronqueira import legenda   # conserta tempo impossível vindo do alinhamento (achado de 17/11/2026)
    blocos, _ = legenda.consertar(legenda.ler('\n'.join(linhas)))
    return legenda.escrever(blocos)


def renderizar(cenas: list, saida: str, trilha: str = None) -> dict:
    saida = Path(saida)
    tl = linha_do_tempo(cenas)
    n = len(cenas)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        clipes_v, clipes_a = [], []
        # passagem de cada cena para a seguinte: corte seco se a seguinte é detalhe da mesma imagem, fusão nos demais
        fusoes = [CORTE_S if cenas[i + 1].get('recorte') and cenas[i + 1]['image'] == cenas[i]['image'] else FUSAO_IMAGEM_S
                  for i in range(n - 1)]
        for i, (c, t) in enumerate(zip(cenas, tl['cenas'])):
            dur = t['duracao_s']
            dur_v = dur + (fusoes[i] + SOBRA_S if i < n - 1 else 0)   # a imagem dura a passagem a mais, por baixo da seguinte
            # montagem viva: com o assunto localizado, a câmera muda de lugar no fim das frases
            vivo = c.get('centro_x') is not None and not c.get('recorte')
            if vivo:
                partes = quadros.planos(dur_v, c.get('palavras'))
                enq = quadros.enquadrar(len(partes), c['image'], c['centro_x'], c.get('centro_y') or 0.36)
                filtro_v = quadros.filtro(partes, enq, dur_v, (LARGURA, ALTURA), FPS) + ';[q]null'
            else:
                filtro_v = _filtro_movimento(c.get('movement', 'zoom_in'), dur_v, c.get('recorte'))
            if c.get('legenda'):
                txt = tmp / f"{c['scene_id']}.txt"
                txt.write_text(c['legenda'], encoding='utf-8')
                filtro_v += _filtro_legenda(txt, dur)
            elif c.get('cartao') and dur >= 4.0:
                txt = tmp / f"{c['scene_id']}_fonte.txt"
                txt.write_text(c['cartao'], encoding='utf-8')
                filtro_v += _filtro_cartao(txt, dur)
            v = tmp / f"{c['scene_id']}.mp4"
            entrada = ['-i', str(c['image']), '-filter_complex', filtro_v + '[v]', '-map', '[v]', '-r', str(FPS)] if vivo else [
                '-loop', '1', '-i', str(c['image']), '-vf', filtro_v]
            _run(['ffmpeg', '-y', '-v', 'error', *entrada, '-t', f'{dur_v:.3f}',
                  '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-preset', 'veryfast', '-crf', '20', '-an', str(v)])
            clipes_v.append((v, dur_v))
            a = tmp / f"{c['scene_id']}.wav"
            _audio_da_cena(c, dur, a)
            clipes_a.append(a)
        video = tmp / 'video.mp4'
        _fundir_imagens(clipes_v, [t['duracao_s'] for t in tl['cenas']], video, tmp, fusoes)
        lista = tmp / 'lista_a.txt'
        lista.write_text(''.join(f"file '{p}'\n" for p in clipes_a))
        fala = tmp / 'fala.wav'
        _run(['ffmpeg', '-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', str(lista), '-c', 'copy', str(fala)])
        ambiente = tmp / 'ambiente.wav'
        _faixa_de_ambiente(cenas, tl, ambiente, tmp)
        # mistura: fala+efeitos, ambiente contínuo, fundo de sala e (se houver) trilha abaixando sob a voz
        entradas = ['-i', str(video), '-i', str(fala), '-i', str(ambiente),
                    '-f', 'lavfi', '-t', f"{tl['total_s']:.3f}", '-i', FUNDO_SALA]
        faixa_trilha = tmp / 'trilha.wav'
        if _faixa_de_trilha(cenas, tl, faixa_trilha, tmp, trilha):
            entradas += ['-i', str(faixa_trilha)]
            mistura = _mistura(True)
        else:
            mistura = _mistura(False)
        filtro = mistura + ';[mx]' + _loudnorm_medido(entradas, mistura) + '[a]'
        _run(['ffmpeg', '-y', '-v', 'error', *entradas, '-filter_complex', filtro,
              '-map', '0:v', '-map', '[a]', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', '-ar', '48000',
              '-t', f"{tl['total_s']:.3f}", '-movflags', '+faststart', str(saida)])
    srt = saida.with_suffix('.srt')
    srt.write_text(gerar_srt(cenas, tl), encoding='utf-8')
    relatorio = validar(saida, tl)
    relatorio['srt'] = str(srt)
    saida.with_suffix('.timeline.json').write_text(json.dumps(tl, ensure_ascii=False, indent=1), encoding='utf-8')
    return relatorio


def _audio_da_cena(c: dict, dur: float, destino: Path):
    """Fala + pausa, com o efeito pontual no começo (sai em fade, sem corte no fim da cena)."""
    fmt = 'aresample=48000,aformat=channel_layouts=stereo'
    entradas = ['-i', str(c['audio'])]
    if c.get('efeito'):
        entradas += ['-i', str(c['efeito'])]
        filtro = (f"[0:a]{fmt},apad=whole_dur={dur}[fala];[1:a]{fmt},atrim=0:{dur},volume={VOLUME_EFEITO},"
                  f"afade=t=out:st={max(0, dur - 0.4):.2f}:d=0.4[efe];[fala][efe]amix=inputs=2:duration=first:normalize=0[a]")
    else:
        filtro = f'[0:a]{fmt},apad=whole_dur={dur}[a]'
    _run(['ffmpeg', '-y', '-v', 'error', *entradas, '-filter_complex', filtro, '-map', '[a]',
          '-t', str(dur), '-c:a', 'pcm_s16le', str(destino)])


def _mistura(com_trilha: bool, so_trilha: bool = False, volume: float = VOLUME_TRILHA) -> str:
    """Entradas: 1 fala+efeitos, 2 ambiente, 3 fundo de sala e 4 trilha. A trilha abaixa sob a voz (sidechain com a fala
    como chave) e entra por baixo de tudo. so_trilha: devolve só a trilha já abaixada, para medir; volume: outro nível de trilha (piloto)."""
    if not com_trilha:
        return '[1:a][2:a][3:a]amix=inputs=3:duration=first:normalize=0[mx]'
    trilha = (f'[4:a]volume={volume}[m];[m][f1]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400')
    if so_trilha:
        return f'[1:a]anull[f1];{trilha}[mx]'
    return f'[1:a]asplit=2[f1][f2];{trilha}[md];[f2][2:a][3:a][md]amix=inputs=4:duration=first:normalize=0[mx]'


def _fundir_imagens(clipes_v: list, duracoes: list, destino: Path, tmp: Path, fusoes: list = None):
    """Junta as cenas com xfade. fusoes[k] é a duração da passagem da cena k para a k+1: FUSAO_IMAGEM_S numa troca de
    imagem; CORTE_S (um quadro, na prática um corte seco) quando a cena seguinte é um detalhe da mesma imagem, porque
    fundir dois enquadramentos da mesma pintura cria uma imagem dupla (o titular achou essas passagens piores, 15/11).
    Cada clipe dura a sua fusão de saída a mais; a passagem para a cena k começa no instante em que a cena k começa,
    então a duração total continua a da linha do tempo. Junta em grupos de 12 para o filtro não crescer demais."""
    if fusoes is None:
        fusoes = [FUSAO_IMAGEM_S] * (len(clipes_v) - 1)
    if len(clipes_v) == 1:
        _run(['ffmpeg', '-y', '-v', 'error', '-i', str(clipes_v[0][0]), '-c', 'copy', str(destino)])
        return
    grupo, partes, fusoes_partes, k = 12, [], [], 0
    while k < len(clipes_v):
        fim = min(k + grupo, len(clipes_v))
        sub = clipes_v[k:fim]
        ultimo_do_video = fim == len(clipes_v)
        parte = tmp / f'fusao_{k:03d}.mp4'
        entradas, filtro, acum, rot = [], [], 0.0, '[0:v]'
        for j, (arq, _) in enumerate(sub):
            entradas += ['-i', str(arq)]
        for j in range(1, len(sub)):
            acum += duracoes[k + j - 1]
            saida = f'[x{j}]'
            filtro.append(f"{rot}[{j}:v]xfade=transition=fade:duration={fusoes[k + j - 1]:.3f}:offset={acum:.3f}{saida}")
            rot = saida
        dur_parte = sum(duracoes[k:fim]) + (0 if ultimo_do_video else fusoes[fim - 1] + SOBRA_S)
        if filtro:
            _run(['ffmpeg', '-y', '-v', 'error', *entradas, '-filter_complex', ';'.join(filtro), '-map', rot,
                  '-t', f'{dur_parte:.3f}', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-preset', 'veryfast', '-crf', '20', str(parte)])
        else:
            _run(['ffmpeg', '-y', '-v', 'error', '-i', str(sub[0][0]), '-c', 'copy', str(parte)])
        partes.append((parte, dur_parte))
        if not ultimo_do_video:
            fusoes_partes.append(fusoes[fim - 1])
        k = fim
    if len(partes) == 1:
        partes[0][0].replace(destino)
        return
    # as partes também se juntam entre si, pelo mesmo princípio (numa subpasta, para não sobrescrever as partes)
    nivel = tmp / f'nivel_{len(partes)}'
    nivel.mkdir(exist_ok=True)
    duracoes_partes = [d - f - SOBRA_S for (_, d), f in zip(partes[:-1], fusoes_partes)] + [partes[-1][1]]
    _fundir_imagens(partes, duracoes_partes, destino, nivel, fusoes_partes)


def _faixa_de_ambiente(cenas: list, tl: dict, destino: Path, tmp: Path):
    """Ambiente contínuo: cada cena toca o seu em loop e passa para o da seguinte com fusão. Cena sem ambiente
    (ou "silencio") toca só o fundo de sala, que é misturado depois por baixo de tudo."""
    fmt = 'aresample=48000,aformat=channel_layouts=stereo'
    trechos = []
    for i, (c, t) in enumerate(zip(cenas, tl['cenas'])):
        dur = t['duracao_s'] + (FUSAO_AMBIENTE_S if i < len(cenas) - 1 else 0)
        arq = tmp / f"amb_{i:03d}.wav"
        if c.get('ambiente'):
            _run(['ffmpeg', '-y', '-v', 'error', '-stream_loop', '-1', '-i', str(c['ambiente']), '-af',
                  f'{fmt},volume={VOLUME_AMBIENTE}', '-t', f'{dur:.3f}', '-c:a', 'pcm_s16le', str(arq)])
        else:
            _run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo',
                  '-t', f'{dur:.3f}', '-c:a', 'pcm_s16le', str(arq)])
        trechos.append(arq)
    atual = trechos[0]
    for i, prox in enumerate(trechos[1:], 1):      # encadeia de dois em dois (o filtro fica pequeno)
        out = tmp / f'amb_fusao_{i:03d}.wav'
        _run(['ffmpeg', '-y', '-v', 'error', '-i', str(atual), '-i', str(prox), '-filter_complex',
              f'[0:a][1:a]acrossfade=d={FUSAO_AMBIENTE_S}:c1=tri:c2=tri[a]', '-map', '[a]', '-c:a', 'pcm_s16le', str(out)])
        atual = out
    _run(['ffmpeg', '-y', '-v', 'error', '-i', str(atual), '-af', 'afade=t=in:d=0.8', '-t', f"{tl['total_s']:.3f}",
          '-c:a', 'pcm_s16le', str(destino)])


def _faixa_de_trilha(cenas: list, tl: dict, destino: Path, tmp: Path, trilha_unica=None) -> bool:
    """Trilha contínua: cenas seguidas com a mesma trilha formam um trecho que toca sem recomeçar; na troca de trilha
    (em geral na virada de ato) há fusão de 3 s. Entra e sai em fade. Devolve False se nenhuma cena tem trilha."""
    if any('silencio' in c for c in cenas) and not trilha_unica:      # veio de uma folha de trilha
        return _faixa_com_silencio(cenas, tl, destino, tmp)
    escolhas = [str(trilha_unica) if trilha_unica else (str(c['trilha']) if c.get('trilha') else None) for c in cenas]
    if not any(escolhas):
        return False
    fmt = 'aresample=48000,aformat=channel_layouts=stereo'
    grupos = []                                   # [trilha, duração]
    for e, t in zip(escolhas, tl['cenas']):
        if grupos and grupos[-1][0] == e:
            grupos[-1][1] += t['duracao_s']
        else:
            grupos.append([e, t['duracao_s']])
    trechos = []
    for i, (e, dur) in enumerate(grupos):
        d = dur + (FUSAO_TRILHA_S if i < len(grupos) - 1 else 0)
        arq = tmp / f'trilha_{i:02d}.wav'
        if e:
            _run(['ffmpeg', '-y', '-v', 'error', '-stream_loop', '-1', '-i', e, '-af', fmt, '-t', f'{d:.3f}',
                  '-c:a', 'pcm_s16le', str(arq)])
        else:
            _run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo', '-t', f'{d:.3f}',
                  '-c:a', 'pcm_s16le', str(arq)])
        trechos.append(arq)
    atual = trechos[0]
    for i, prox in enumerate(trechos[1:], 1):
        out = tmp / f'trilha_fusao_{i:02d}.wav'
        _run(['ffmpeg', '-y', '-v', 'error', '-i', str(atual), '-i', str(prox), '-filter_complex',
              f'[0:a][1:a]acrossfade=d={FUSAO_TRILHA_S}:c1=tri:c2=tri[a]', '-map', '[a]', '-c:a', 'pcm_s16le', str(out)])
        atual = out
    total = tl['total_s']
    _run(['ffmpeg', '-y', '-v', 'error', '-i', str(atual), '-af',
          f"afade=t=in:d=2,afade=t=out:st={max(0, total - 4):.3f}:d=4", '-t', f'{total:.3f}', '-c:a', 'pcm_s16le', str(destino)])
    return True


def _faixa_com_silencio(cenas: list, tl: dict, destino: Path, tmp: Path) -> bool:
    """Trilha da folha (cues.py). Entre músicas, a mesma fusão de 3 s da regra atual. Junto de um silêncio, a música sai
    e entra em fade do lado de fora: o trecho em silêncio é zero do começo ao fim (na regra atual, a fusão entra 3 s
    nele). Depois de um silêncio, a mesma faixa volta de onde parou."""
    sr, fusao = 48000, round(FUSAO_TRILHA_S * 48000)
    grupos = []                                   # [trilha ou None, começo, fim], em amostras
    for c, t in zip(cenas, tl['cenas']):
        e, ini = str(c['trilha']) if c.get('trilha') and not c.get('silencio') else None, round(t['inicio'] * sr)
        fim = round((t['inicio'] + t['duracao_s']) * sr)
        if grupos and grupos[-1][0] == e:
            grupos[-1][2] = fim
        else:
            grupos.append([e, ini, fim])
    # Cada trecho vira um arquivo do tamanho do vídeo, e só depois são somados. Numa chamada só, o ffmpeg do servidor
    # (Ubuntu 26.04) errava às vezes o som depois que a primeira música acabava dentro do amix (26/12/2026).
    trechos, tocado, total = [], {}, round(tl['total_s'] * sr)
    passagem = lambda i: min(fusao, (grupos[i][2] - grupos[i][1]) // 2)      # cena curta: passagem mais curta
    for i, (e, ini, fim) in enumerate(grupos):
        if not e:
            continue
        dur, segue = fim - ini, i + 1 < len(grupos) and grupos[i + 1][0]
        # no começo e no fim do vídeo só vale o fade geral, como na regra atual
        entra, sai = passagem(i) if i else 0, passagem(i + 1) if segue else passagem(i) if i + 1 < len(grupos) else 0
        n = dur + (sai if segue else 0)
        off = tocado.get(e, 0)
        tocado[e] = off + dur
        trechos.append(tmp / f'folha_{i:02d}.wav')
        filtro = (f'aresample={sr},aformat=channel_layouts=stereo,atrim=start_sample={off}:end_sample={off + n},asetpts=PTS-STARTPTS'
                  + (f',afade=t=in:ss=0:ns={entra}:curve=tri' if entra else '')
                  + (f',afade=t=out:ss={n - sai}:ns={sai}:curve=tri' if sai else '')
                  + (f',adelay={ini}S:all=1' if ini else '') + f',apad=whole_len={total}')
        _run(['ffmpeg', '-y', '-v', 'error', '-stream_loop', '-1', '-i', e, '-af', filtro, '-c:a', 'pcm_s16le', str(trechos[-1])])
    if not trechos:
        return False
    soma = tmp / 'folha_soma.wav'
    if len(trechos) > 1:
        _run(['ffmpeg', '-y', '-v', 'error', *[x for a in trechos for x in ('-i', str(a))], '-filter_complex',
              f'amix=inputs={len(trechos)}:duration=longest:normalize=0[a]', '-map', '[a]', '-c:a', 'pcm_s16le', str(soma)])
    _run(['ffmpeg', '-y', '-v', 'error', '-i', str(soma if len(trechos) > 1 else trechos[0]), '-af',
          f"afade=t=in:d=2,afade=t=out:st={max(0, tl['total_s'] - 4):.3f}:d=4", '-t', f"{tl['total_s']:.3f}",
          '-c:a', 'pcm_s16le', str(destino)])
    return True


def _loudnorm_medido(entradas: list, mistura: str) -> str:
    """Loudness em duas passadas: mede a mistura inteira e depois aplica um ganho linear para o alvo.
    Numa passada só o loudnorm trabalha em tempo real e, em fala com muitas pausas, para abaixo do alvo
    (o piloto de 14/11/2026 saiu com -15,4 LUFS para -14)."""
    alvo = f'loudnorm=I={ALVO_LUFS}:TP=-1.5:LRA=11'
    r = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', *entradas, '-filter_complex',
                        f'{mistura};[mx]{alvo}:print_format=json[a]', '-map', '[a]', '-f', 'null', '-'],
                       capture_output=True, text=True)
    m = re.search(r'\{[^{}]*"input_i"[^{}]*\}', r.stderr)
    if not m:
        return alvo
    med = json.loads(m.group(0))
    return (f"{alvo}:measured_I={med['input_i']}:measured_TP={med['input_tp']}:measured_LRA={med['input_lra']}"
            f":measured_thresh={med['input_thresh']}:offset={med['target_offset']}:linear=true")


# ---------------- portão técnico da etapa 09 ----------------

def validar(video, tl: dict) -> dict:
    erros = []
    info = json.loads(_run(['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(video)]).stdout)
    v = [s for s in info['streams'] if s['codec_type'] == 'video']
    a = [s for s in info['streams'] if s['codec_type'] == 'audio']
    if not v or not a:
        erros.append('falta faixa de vídeo ou de áudio')
    else:
        if (int(v[0]['width']), int(v[0]['height'])) != (LARGURA, ALTURA):
            erros.append(f"resolução {v[0]['width']}x{v[0]['height']}")
        # 14/11/2026: a fusão (xfade) deixou o vídeo em yuv444p (High 4:4:4), que o celular não decodifica e mostra
        # como chuvisco. O canal só entrega 4:2:0, o formato que todo aparelho e o YouTube esperam.
        if v[0].get('pix_fmt') != 'yuv420p':
            erros.append(f"formato de cor {v[0].get('pix_fmt')} ({v[0].get('profile')}): precisa ser yuv420p")
        dv, da = float(v[0].get('duration', info['format']['duration'])), float(a[0].get('duration', info['format']['duration']))
        if abs(dv - da) > 0.10:
            erros.append(f'vídeo e áudio dessincronizados: {dv:.2f}s × {da:.2f}s')
    total = float(info['format']['duration'])
    if abs(total - tl['total_s']) > 0.25:
        erros.append(f"duração {total:.2f}s difere da linha do tempo {tl['total_s']:.2f}s")
    # loudness integrada (EBU R128)
    r = subprocess.run(['ffmpeg', '-v', 'info', '-nostats', '-i', str(video), '-filter_complex', 'ebur128', '-f', 'null', '-'],
                       capture_output=True, text=True)
    m = re.findall(r'I:\s+(-?[\d.]+) LUFS', r.stderr)
    lufs = float(m[-1]) if m else None
    if lufs is None or abs(lufs - ALVO_LUFS) > TOLERANCIA_LU:
        erros.append(f'loudness {lufs} LUFS fora de {ALVO_LUFS}±{TOLERANCIA_LU}')
    # quadros pretos acima de 0,5 s
    r = subprocess.run(['ffmpeg', '-v', 'info', '-nostats', '-i', str(video), '-vf', 'blackdetect=d=0.5:pix_th=0.05',
                        '-an', '-f', 'null', '-'], capture_output=True, text=True)
    # o arquivo inteiro acabou de ser decodificado: erro de decodificação ou de tempo dos quadros reprova (S07-14)
    if r.returncode or re.search(r'Error while decoding|Invalid data found|non monoton', r.stderr, re.I):
        erros.append('o vídeo tem trecho que não decodifica')
    pretos = re.findall(r'black_start:([\d.]+)', r.stderr)
    if pretos:
        erros.append(f'quadros pretos em {pretos}')
    return {'ok': not erros, 'erros': erros, 'duracao_s': round(total, 3), 'lufs': lufs, 'video': str(video)}
