"""Etapa 11: cortes verticais (9:16) para Shorts, Reels e TikTok, a partir do episódio pronto.

O Sonnet escolhe de 2 a 3 trechos de 61 a 90 s que funcionam sozinhos: começam num gancho e terminam numa
virada ou numa pergunta que leva ao episódio completo. Os limites caem sempre entre blocos, então a fala nunca é
cortada no meio. O código confere duração e sobreposição.

Montagem de cada corte:
- imagem: a pintura em tela cheia, com a câmera mudando de lugar no fim das frases (variante "vivo", a padrão desde
  22/12/2026, em quadros.py). A "cheio" é a anterior, um enquadramento só por pintura (no teste
  de 15/11 a variante "desfoque", com a cena inteira no meio sobre a pintura desfocada, ficou pequena e escura);
- áudio: o trecho exato do episódio já mixado (voz, ambiente, trilha), com fade de entrada e saída;
- legenda gravada, de até 3 palavras por vez, com a palavra que está sendo dita em amarelo (Montserrat ExtraBold,
  branco com contorno preto, como no kit visual), dentro da área segura dos apps;
- capa nos 2,5 s iniciais (2 a 4 palavras em Anton) e, nos 2,5 s finais, o convite para o episódio completo.

Área segura (kit visual): faixa de 220 px no alto, 420 px embaixo e 140 px à direita ficam sob a interface.
"""
import json
import re
import subprocess
import tempfile
from pathlib import Path

from . import abertura, convite, modelos, quadros, render
from .roteiro import _chamar

RAIZ = Path(__file__).resolve().parents[1]
FONTES = RAIZ / 'assets' / 'fontes'
W, H = 1080, 1920
MODELO = 'claude-sonnet-5-5'
# 61 s: o TikTok só paga vídeo com mais de 1 minuto; 90 s: limite do Reels pela API da Meta (16/11/2026)
DUR_MIN, DUR_MAX = 61.0, 90.0
# teste de duração (T6, 26/12/2026): o corte marcado com "curto" na escolha usa esta janela, e só ele
CURTO_MIN, CURTO_MAX = 30.0, 45.0
CAPA_S, CONVITE_S = 2.5, 2.5
Y_IMAGEM = 560                         # topo da imagem 16:9 na variante "desfoque" (altura 608)
Y_LEGENDA = 1340                       # base da legenda (acima dos 420 px de interface embaixo)

SISTEMA = ('Você escolhe trechos de um episódio narrado para virarem vídeos verticais curtos (Shorts, Reels, '
           'TikTok). Um bom trecho funciona sozinho para quem nunca viu o canal: começa prendendo nos primeiros '
           '2 segundos e termina numa virada, numa revelação ou numa pergunta que dá vontade de ver o episódio inteiro. '
           'Responda só com JSON.')
# 13/12/2026: quase todo corte reprovado na revisão cega caiu em "não se entende sozinho" (EP-0013, 15, 16 e 18).
REGRA_CONTEXTO = ('O primeiro bloco do trecho precisa situar quem nunca viu o episódio: dizer quem é o personagem '
                  '(nome e o que ele é, ex.: "Seu Aurélio, um fazendeiro que nunca pediu nada a ninguém") e o que está '
                  'em jogo. Trecho que começa em "ele", "ela", num nome sem apresentação ou em algo explicado antes será '
                  'reprovado. Prefira os trechos do começo da história, onde o personagem é apresentado: o corte do '
                  'começo é o que mais rende nas redes. Se o único trecho forte depende do que veio antes, comece um ou '
                  'dois blocos antes, no ponto em que o personagem é apresentado, desde que caiba na duração. '
                  # 22/12/2026: o Short mais visto do canal abre com Oxum pedindo para ir e a roda inteira duvidando dela
                  'O começo que mais segura o público mostra, já nas duas primeiras frases, alguém com nome querendo uma '
                  'coisa e outra pessoa duvidando, proibindo ou cobrando por ela. Prefira esse começo ao que só descreve '
                  'o lugar, o clima ou o passado do personagem.')
FORMATO = {'cortes': [{'bloco_inicial': 'número do bloco', 'bloco_final': 'número do bloco',
                       'capa': ['linha 1', 'linha 2 (opcional)'],
                       'titulo': 'título do corte, até 70 caracteres, sem hashtag',
                       'por_que': 'uma frase: o gancho e o fim'}]}


def janela_de(corte: dict) -> tuple:
    return (CURTO_MIN, CURTO_MAX) if corte.get('curto') is True else (DUR_MIN, DUR_MAX)


def blocos_com_tempo(rot: dict, tl: dict) -> list:
    return [{'bloco': b['ordem'], 'funcao': b.get('funcao'), 'inicio_s': round(c['inicio'], 1),
             'fim_s': round(c['inicio'] + c['duracao_s'], 1), 'duracao_s': round(c['duracao_s'], 1),
             'narracao': b['narracao']}
            for b, c in zip(rot['blocos'], tl['cenas'], strict=True) if not convite.da_casa(b)]


def checar(cortes: list, rot: dict, tl: dict) -> list:
    erros, ordens = [], [b['ordem'] for b in rot['blocos']]
    usados = []
    for k, c in enumerate(cortes, 1):
        try:
            i, j = ordens.index(int(c['bloco_inicial'])), ordens.index(int(c['bloco_final']))
        except (KeyError, ValueError, TypeError):
            erros.append(f'corte {k}: blocos inexistentes')
            continue
        if j < i:
            erros.append(f'corte {k}: o bloco final vem antes do inicial')
            continue
        dur = sum(tl['cenas'][x]['duracao_s'] for x in range(i, j + 1))
        minimo, maximo = janela_de(c)
        if not minimo <= dur <= maximo:
            erros.append(f'corte {k}: {dur:.0f} s (de {minimo:.0f} a {maximo:.0f})')
        if rot['blocos'][i].get('funcao') == 'ritual':
            erros.append(f'corte {k}: não começa no ritual de abertura ("Acende a vela")')
        if any(convite.da_casa(b) for b in rot['blocos'][i:j + 1]):
            erros.append(f'corte {k}: passa por cima do pedido de inscrição ou de comentário')
        if any(not (j < a or i > b) for a, b in usados):
            erros.append(f'corte {k}: sobrepõe outro corte')
        usados.append((i, j))
        if not _capa_ok(limpar_capa(c.get('capa'))):
            erros.append(f'corte {k}: capa com 2 a 4 palavras, 1 ou 2 linhas de até {MAX_CAPA} caracteres')
    if not 2 <= len(cortes) <= 3:
        erros.append(f'{len(cortes)} cortes (são de 2 a 3)')
    return erros


MAX_CAPA = 16   # mesmo limite da linha da thumbnail


def limpar_capa(capa) -> list:
    """Tira aspas e pontuação final que o modelo põe ("Ganhou poder." -> Ganhou poder)."""
    if isinstance(capa, str):
        capa = [capa]
    return [l.strip().strip('"“”\'«»').rstrip('.,;:!').strip() for l in (capa or []) if l and l.strip()]


def _capa_ok(capa) -> bool:
    capa = [l for l in (capa or []) if l]
    return 1 <= len(capa) <= 2 and 2 <= sum(len(l.split()) for l in capa) <= 4 and all(len(l) <= MAX_CAPA for l in capa)


SISTEMA_CAPA = ('Você escreve a capa de um vídeo vertical curto: o texto grande dos 2 primeiros segundos. '
                'De 2 a 4 palavras no total, em 1 ou 2 linhas de até 16 caracteres cada. Promete consequência ou '
                'segredo, sem contar o desfecho. Não copie frase da narração. Responda só com JSON.')


def _capas_faltando(con, ep, rot, tl, cortes_sem: list, chamar) -> None:
    """Uma chamada só para refazer as capas que vieram fora da regra (preenche c['capa'] no lugar)."""
    if not cortes_sem:
        return
    blocos = {b['bloco']: b['narracao'] for b in blocos_com_tempo(rot, tl)}
    pedido = {'formato_da_resposta': {'capas': [['linha 1', 'linha 2 (opcional)']]},
              'exemplos_de_formato': [['A PORTEIRA', 'FECHOU'], ['NINGUÉM', 'VOLTOU'], ['NUNCA CHAME', 'ESSE NOME']],
              'trechos': [{'titulo': c.get('titulo'),
                           'narracao': ' '.join(blocos[k] for k in range(int(c['bloco_inicial']), int(c['bloco_final']) + 1)
                                                if k in blocos)} for c in cortes_sem]}
    for t in (1, 2):
        r = _chamar(con, f'{ep}:cortes:capa:t{t}', MODELO, SISTEMA_CAPA, json.dumps(pedido, ensure_ascii=False), 600,
                    chamar) or {}
        capas = [limpar_capa(x) for x in (r.get('capas') or [])]
        if len(capas) == len(cortes_sem) and all(_capa_ok(x) for x in capas):
            for c, x in zip(cortes_sem, capas):
                c['capa'] = x
            return


def aproveitar(cortes: list, rot: dict, tl: dict) -> list:
    """Fica com os cortes que cumprem as regras de tempo, sem sobrepor, até 3. Capa fora da regra não derruba o
    corte: ele sai sem capa (no teste de 15/11 o Sonnet escreveu capas de frase inteira)."""
    bons = []
    for c in cortes:
        erros = [e for e in checar([c], rot, tl) if 'capa' not in e and 'cortes (são' not in e]
        if erros:
            continue
        ordens = [b['ordem'] for b in rot['blocos']]
        i, j = ordens.index(int(c['bloco_inicial'])), ordens.index(int(c['bloco_final']))
        if any(not (j < a or i > b) for a, b, _ in bons):
            continue
        c = dict(c)
        c['capa'] = limpar_capa(c.get('capa'))
        if not _capa_ok(c['capa']):
            c['capa'] = None
        bons.append((i, j, c))
    return [c for _, _, c in bons[:3]]


def ajustar(c: dict, rot: dict, tl: dict) -> dict:
    """Encaixa um corte proposto na janela de duração mexendo só nas pontas, sem chamar modelo: tira o ritual do
    começo, tira blocos do fim enquanto passa de DUR_MAX e junta os seguintes enquanto falta para DUR_MIN.
    Em 23/11/2026 o EP-0008 ficou sem cortes porque o modelo somou mal (97 s e 90,4 s) nas duas tentativas."""
    ordens = [b['ordem'] for b in rot['blocos']]
    try:
        i, j = ordens.index(int(c['bloco_inicial'])), ordens.index(int(c['bloco_final']))
    except (KeyError, ValueError, TypeError):
        return c
    if j < i:
        return c
    dur = lambda a, b: sum(tl['cenas'][x]['duracao_s'] for x in range(a, b + 1))   # noqa: E731
    if rot['blocos'][i].get('funcao') == 'ritual' and i < j:
        i += 1
    minimo, maximo = janela_de(c)
    while dur(i, j) > maximo and j > i:
        j -= 1
    while (dur(i, j) < minimo and j + 1 < len(ordens) and not convite.da_casa(rot['blocos'][j + 1])
           and dur(i, j + 1) <= maximo):
        j += 1
    return {**c, 'bloco_inicial': ordens[i], 'bloco_final': ordens[j]}


def escolher(con, ep, rot, tl, chamar=modelos.chamar) -> dict:
    base = {'tarefa': 'cortes verticais', 'formato_da_resposta': FORMATO,
            'regras': [f'De 2 a 3 cortes, cada um com {DUR_MIN:.0f} a {DUR_MAX:.0f} s (some a duração dos blocos), sem sobrepor.',
                       'Não comece no bloco do ritual ("Acende a vela"). O gancho do episódio (bloco 1) pode abrir um corte.',
                       REGRA_CONTEXTO,
                       f'Capa: de 2 a 4 palavras NO TOTAL, em 1 ou 2 linhas de até {MAX_CAPA} caracteres cada. Ex.: '
                       '["A porteira", "fechou"], ["Ninguém", "voltou"] (só o formato: escreva a do seu trecho). Não é frase do roteiro.',
                       'Duração de um corte = fim_s do bloco final menos inicio_s do bloco inicial.'],
            'titulo_do_episodio': rot.get('titulo_de_trabalho'), 'blocos': blocos_com_tempo(rot, tl)}
    erros, bons = [], []
    for t in (1, 2):
        pedido = {**base, 'erros_a_corrigir': erros} if erros else base
        r = _chamar(con, f'{ep}:cortes:t{t}', MODELO, SISTEMA, json.dumps(pedido, ensure_ascii=False), 2000, chamar) or {}
        propostos = [ajustar(c, rot, tl) for c in (r.get('cortes') or []) if isinstance(c, dict)]
        erros = checar(propostos, rot, tl)
        if not erros:
            return {'ok': True, 'cortes': [{**c, 'capa': limpar_capa(c.get('capa'))} for c in propostos]}
        bons = aproveitar(propostos, rot, tl)
        if len(bons) >= 2:
            break
    _capas_faltando(con, ep, rot, tl, [c for c in bons if not c['capa']], chamar)
    return {'ok': len(bons) >= 2, 'cortes': bons, 'avisos' if len(bons) >= 2 else 'erros': erros}


MAX_EXTRAS = 2


def escolher_extras(con, ep, rot, tl, existentes: list, maximo: int = MAX_EXTRAS, chamar=modelos.chamar) -> dict:
    """Até `maximo` cortes NOVOS de um episódio que já tem cortes (decisão de 28/11/2026: 2 Shorts por dia, sem
    piorar a qualidade nem repetir). Regras: não sobrepor nenhum corte existente, nem entre si; mesma janela de
    duração e mesmas regras de capa; e só propor trecho que se sustenta sozinho. Se não houver trecho forte o
    bastante, a resposta vazia é a certa: menos Shorts é melhor que Short fraco ou repetido."""
    ordens = [b['ordem'] for b in rot['blocos']]
    proibidos = []
    for c in existentes:
        try:
            proibidos.append((ordens.index(int(c['blocos'][0])), ordens.index(int(c['blocos'][1]))))
        except (KeyError, ValueError, TypeError, IndexError):
            continue
    faixas = [f"blocos {ordens[i]} a {ordens[j]}" for i, j in proibidos]
    base = {'tarefa': 'cortes verticais adicionais', 'formato_da_resposta': FORMATO,
            'regras': [f'De 0 a {maximo} cortes NOVOS, cada um com {DUR_MIN:.0f} a {DUR_MAX:.0f} s (some a duração dos blocos).',
                       'Nenhum corte novo pode usar blocos destes cortes que já existem: ' + '; '.join(faixas) + '.',
                       'Só proponha um trecho se ele prende sozinho nos 2 primeiros segundos e termina numa virada, revelação '
                       'ou pergunta. Se não houver, devolva {"cortes": []}. Não repita o gancho nem a revelação de um corte existente.',
                       'Não comece no bloco do ritual ("Acende a vela").',
                       REGRA_CONTEXTO,
                       f'Capa: de 2 a 4 palavras NO TOTAL, em 1 ou 2 linhas de até {MAX_CAPA} caracteres cada, diferente das capas existentes: '
                       + '; '.join(' '.join(c.get('capa') or []) for c in existentes) + '.',
                       'Duração de um corte = fim_s do bloco final menos inicio_s do bloco inicial. Se a soma passar '
                       'um pouco da janela, mantenha a proposta: o sistema confere e encurta o fim sozinho.',
                       'Responda com um único objeto JSON, sem texto nem correção depois dele.'],
            'titulo_do_episodio': rot.get('titulo_de_trabalho'),
            'titulos_existentes': [c.get('titulo') for c in existentes], 'blocos': blocos_com_tempo(rot, tl)}
    # v2 (13/12): com REGRA_CONTEXTO; v3 (14/12): um único JSON e o aviso de que o fim é ajustado. O pedido muda,
    # então não reaproveita a resposta antiga do livro-caixa
    r = _chamar(con, f'{ep}:cortes:extras:v3', MODELO, SISTEMA, json.dumps(base, ensure_ascii=False), 2000, chamar) or {}
    bons, usados = [], list(proibidos)
    for c in (r.get('cortes') or [])[:maximo]:
        if not isinstance(c, dict):
            continue
        c = ajustar(c, rot, tl)
        erros = [e for e in checar([c], rot, tl) if 'cortes (são' not in e and 'capa' not in e]
        if erros:
            continue
        i, j = ordens.index(int(c['bloco_inicial'])), ordens.index(int(c['bloco_final']))
        if any(not (j < a or i > b) for a, b in usados):
            continue
        usados.append((i, j))
        c = {**c, 'capa': limpar_capa(c.get('capa'))}
        if not _capa_ok(c['capa']):
            c['capa'] = None
        bons.append(c)
    _capas_faltando(con, ep, rot, tl, [c for c in bons if not c['capa']], chamar)
    return {'ok': True, 'cortes': bons, 'propostos': len(r.get('cortes') or [])}


# ---------------- legenda (ASS) ----------------

def _t(s: float) -> str:
    s = max(0.0, s)
    return f'{int(s // 3600)}:{int(s % 3600 // 60):02d}:{s % 60:05.2f}'


def _grupos(palavras: list, maximo=3) -> list:
    """Até 3 palavras e 16 caracteres por vez; frase nova começa grupo novo; grupo não termina em palavra de
    ligação ("o", "de", "que"...), que passa para o grupo seguinte."""
    grupos, atual = [], []
    for p in palavras:
        if atual and (len(atual) >= maximo or len(' '.join(x[0] for x in atual + [p])) > 16):
            resto = []
            while len(atual) > 1 and atual[-1][0].lower().strip(',.;:') in render.PALAVRAS_DE_LIGACAO:
                resto.insert(0, atual.pop())
            grupos.append(atual)
            atual = resto
        atual.append(p)
        if p[0][-1:] in '.!?':
            grupos.append(atual)
            atual = []
    if atual:
        grupos.append(atual)
    return grupos


def legenda_ass(palavras_no_tempo: list, capa: list, total: float) -> str:
    """palavras_no_tempo: [(palavra, ini, fim)] já no tempo do corte. A palavra dita fica amarela."""
    cab = (
        '[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 2\n\n'
        '[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, '
        'Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, '
        'MarginL, MarginR, MarginV, Encoding\n'
        f'Style: Fala,Montserrat ExtraBold TQ,104,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,6,2,2,70,150,{H - Y_LEGENDA},1\n'
        'Style: Capa,Anton,230,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,0,0,0,0,100,100,1,0,1,8,3,8,70,150,300,1\n'
        'Style: Convite,Montserrat ExtraBold TQ,70,&H00F1E6D2,&H00F1E6D2,&H00000000,&H64000000,0,0,0,0,100,100,1,0,1,5,2,5,90,170,0,1\n\n'
        '[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n')
    ev = []
    amarelo = '{\\c&H4DD3FF&}'
    branco = '{\\c&HFFFFFF&}'
    grupos = _grupos(palavras_no_tempo)
    for gi, g in enumerate(grupos):
        fim_grupo = min(g[-1][2] + 0.15, grupos[gi + 1][0][1] if gi + 1 < len(grupos) else total)
        for wi, (w, a, f) in enumerate(g):
            b = g[wi + 1][1] if wi + 1 < len(g) else fim_grupo
            if b - a < 0.02 and len(g) > 1:
                continue      # começa junto com a seguinte: as duas linhas apareciam empilhadas por 1 ou 2 quadros
            # caixa alta só nas palavras: as etiquetas de cor do ASS (\c&H...&) quebram se forem para maiúscula
            texto = ' '.join((amarelo + x[0].upper() + branco) if k == wi else x[0].upper() for k, x in enumerate(g))
            ev.append(f'Dialogue: 0,{_t(a)},{_t(max(b, a + 0.05))},Fala,,0,0,0,,{texto}')
    if capa:
        linhas = [l.upper() for l in capa if l]
        txt = linhas[0] + (('\\N' + amarelo + linhas[1]) if len(linhas) > 1 else '')
        ev.append(f'Dialogue: 1,{_t(0)},{_t(CAPA_S)},Capa,,0,0,0,,{{\\fad(0,300)}}{txt}')
    ev.append(f'Dialogue: 1,{_t(total - CONVITE_S)},{_t(total)},Convite,,0,0,0,,'
              f'{{\\fad(300,0)}}A HISTÓRIA COMPLETA\\NESTÁ NO CANAL')
    return cab + '\n'.join(ev) + '\n'


# ---------------- montagem ----------------

def _filtro_vertical(mov: str, dur: float, variante: str, centro_x=None) -> str:
    if variante == 'cheio':
        # a pintura ocupa a tela toda: amplia pela altura, corta o centro e faz o mesmo zoom/pan
        return render._filtro_movimento(mov, dur, tamanho=(W, H), assunto_x=centro_x)
    fps = render.FPS
    frente = render._filtro_movimento(mov, dur) + f',scale={W}:{round(W * 9 / 16)}'
    return (f"split=2[a][b];[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=30:3,"
            f"eq=brightness=-0.06:saturation=0.9,fps={fps},trim=duration={dur:.3f}[fundo];"
            f"[b]{frente}[frente];[fundo][frente]overlay=0:{Y_IMAGEM},format=yuv420p")


def _render_plano(entrada: list, filtro: str, saida: list, dur: float, destino: Path) -> None:
    render._run(['ffmpeg', '-y', '-v', 'error', *entrada, '-filter_complex', filtro, *saida, '-t', f'{dur:.3f}',
                 '-r', str(render.FPS), '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-preset', 'veryfast', '-crf', '20',
                 '-an', str(destino)])


def _abrir_com_clipe(ab: dict, cena: dict, partes: list, dur: float, destino: Path) -> dict:
    """Os primeiros segundos do corte com a pintura animada (abertura.py). Qualquer defeito devolve usada=False, e o
    bloco é montado como sempre: a abertura é enfeite e nunca segura o Short."""
    try:
        cx = cena['centro_x'] if cena.get('centro_x') is not None else 0.5
        q = abertura.conferir(ab['arquivo'], cena['image'], ab['centro_x'] if ab.get('centro_x') is not None else cx)
        if not q['ok']:
            return {'usada': False, 'motivo': '; '.join(q['erros'])}
        f = abertura.filtro(partes, cena['image'], cx, cena.get('centro_y') or 0.36, dur, (W, H), render.FPS, q['duracao_s'],
                            ab.get('ate'))
        if not f:
            return {'usada': False, 'motivo': 'o clipe acaba antes da primeira pausa da fala'}
        _render_plano(['-i', str(cena['image']), '-i', str(ab['arquivo'])], f, ['-map', '[q]'], dur, destino)
        return {'usada': True, 'segundos': round(abertura.encaixar(partes, q['duracao_s'], ab.get('ate'))[1], 2)}
    except Exception as e:   # noqa: BLE001
        return {'usada': False, 'motivo': f'{type(e).__name__}: {str(e)[:200]}'}


def montar(cenas: list, tl: dict, video_longo: Path, corte: dict, destino: Path, variante='vivo') -> dict:
    """corte: {'i': índice da primeira cena, 'j': índice da última, 'capa': [...]}."""
    i, j = corte['i'], corte['j']
    t0 = tl['cenas'][i]['inicio']
    t1 = tl['cenas'][j]['inicio'] + tl['cenas'][j]['duracao_s']
    total = t1 - t0
    animada = None                 # só existe quando o corte veio com um clipe de abertura
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        clipes = []
        for k in range(i, j + 1):
            c, t = cenas[k], tl['cenas'][k]
            dur = t['duracao_s'] + (render.FUSAO_IMAGEM_S + render.SOBRA_S if k < j else 0)
            v = tmp / f'v{k:03d}.mp4'
            if variante == 'vivo':
                partes = quadros.planos(dur, c.get('palavras'))
                enq = quadros.enquadrar(len(partes), c['image'], c.get('centro_x') if c.get('centro_x') is not None else 0.5,
                                        c.get('centro_y') or 0.36, vertical=True)
                entrada, filtro = ['-i', str(c['image'])], quadros.filtro(partes, enq, dur, (W, H), render.FPS)
                saida = ['-map', '[q]']
            else:
                entrada = ['-loop', '1', '-i', str(c['image'])]
                filtro, saida = _filtro_vertical(c.get('movement', 'zoom_in'), dur, variante, c.get('centro_x')), []
            if k == i and variante == 'vivo' and corte.get('abertura'):
                animada = _abrir_com_clipe(corte['abertura'], c, partes, dur, v)
            if not (k == i and animada and animada['usada']):
                _render_plano(entrada, filtro, saida, dur, v)
            clipes.append((v, dur))
        video = tmp / 'video.mp4'
        render._fundir_imagens(clipes, [tl['cenas'][k]['duracao_s'] for k in range(i, j + 1)], video, tmp,
                               [render.FUSAO_IMAGEM_S] * (len(clipes) - 1))
        palavras = juntar_palavras(cenas, tl, i, j)
        ass = tmp / 'legenda.ass'
        ass.write_text(legenda_ass(palavras, corte.get('capa'), total), encoding='utf-8')
        destino = Path(destino)
        render._run(['ffmpeg', '-y', '-v', 'error', '-i', str(video), '-ss', f'{t0:.3f}', '-t', f'{total:.3f}', '-i', str(video_longo),
                     '-filter_complex', f"[0:v]subtitles={ass}:fontsdir={FONTES}[v];"
                     f"[1:a]afade=t=in:d=0.15,afade=t=out:st={max(0, total - 0.8):.3f}:d=0.8[a]",
                     '-map', '[v]', '-map', '[a]', '-t', f'{total:.3f}', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
                     '-profile:v', 'high', '-preset', 'veryfast', '-crf', '21', '-c:a', 'aac', '-b:a', '160k',
                     '-movflags', '+faststart', str(destino)])
    q = validar_vertical(destino, total, palavras)
    return {'ok': q['ok'], 'erros': q['erros'], 'lufs': q['lufs'], 'legenda_palavras': len(palavras),
            'arquivo': destino.name, 'duracao_s': round(total, 1), **({'abertura': animada} if animada else {})}


# ---------------- portão técnico do vertical (auditoria S07-11, S07-15, S08-18, S06-07) ----------------

TOLERANCIA_LU_CORTE = 3.0        # trecho curto de uma mixagem normalizada mede um pouco diferente do longo inteiro
SILENCIO_DB = -45.0              # média abaixo disso é áudio mudo
PALAVRAS_POR_S_MIN = 0.7         # narração tem ~2,5 palavras/s; abaixo de 0,7 a legenda não acompanha a fala
COBERTURA_MIN = 0.5              # a legenda precisa cobrir ao menos metade do corte


def validar_vertical(video, total: float, palavras: list) -> dict:
    """Mesmo rigor do longo, mais a legenda: o Short é a maior parte das publicações e a maioria assiste sem som.
    Reprova: falta de faixa, formato errado, duração, dessincronia, erro de decodificação, áudio mudo, loudness
    fora do alvo, quadros pretos e legenda ausente, rala ou com tempos fora do corte."""
    erros = []
    info = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json',
                                               str(video)]))
    v = [x for x in info['streams'] if x['codec_type'] == 'video']
    a = [x for x in info['streams'] if x['codec_type'] == 'audio']
    dur = float(info['format']['duration'])
    if not v or not a:
        erros.append('falta faixa de vídeo ou de áudio')
    else:
        if (int(v[0]['width']), int(v[0]['height']), v[0].get('pix_fmt')) != (W, H, 'yuv420p'):
            erros.append(f"formato {v[0]['width']}x{v[0]['height']} {v[0].get('pix_fmt')} (precisa {W}x{H} yuv420p)")
        dv, da = float(v[0].get('duration', dur)), float(a[0].get('duration', dur))
        if abs(dv - da) > 0.10:
            erros.append(f'vídeo e áudio dessincronizados: {dv:.2f}s × {da:.2f}s')
    if abs(dur - total) >= 0.3:
        erros.append(f'duração {dur:.2f}s difere do corte {total:.2f}s')
    dec = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(video), '-f', 'null', '-'], capture_output=True, text=True)
    if dec.returncode or dec.stderr.strip():
        erros.append(f'erro ao decodificar: {dec.stderr.strip()[:160]}')
    lufs = None
    if a:
        r = subprocess.run(['ffmpeg', '-v', 'info', '-nostats', '-i', str(video), '-filter_complex',
                            'ebur128,volumedetect', '-f', 'null', '-'], capture_output=True, text=True)
        m = re.findall(r'I:\s+(-?[\d.]+) LUFS', r.stderr)
        lufs = float(m[-1]) if m else None
        media = re.findall(r'mean_volume:\s+(-?[\d.]+|-inf) dB', r.stderr)
        if media and (media[-1] == '-inf' or float(media[-1]) < SILENCIO_DB):
            erros.append(f'áudio mudo (média {media[-1]} dB)')
        elif lufs is None or abs(lufs - render.ALVO_LUFS) > TOLERANCIA_LU_CORTE:
            erros.append(f'loudness {lufs} LUFS fora de {render.ALVO_LUFS}±{TOLERANCIA_LU_CORTE}')
    r = subprocess.run(['ffmpeg', '-v', 'info', '-nostats', '-i', str(video), '-vf', 'blackdetect=d=0.5:pix_th=0.05',
                        '-an', '-f', 'null', '-'], capture_output=True, text=True)
    pretos = re.findall(r'black_start:([\d.]+)', r.stderr)
    if pretos:
        erros.append(f'quadros pretos em {pretos}')
    erros += checar_legenda(palavras, total)
    return {'ok': not erros, 'erros': erros, 'lufs': lufs}


FOLGA_LEGENDA_S = 0.35   # o alinhamento por bloco erra por alguns centésimos na emenda entre um áudio e o seguinte


def juntar_palavras(cenas: list, tl: dict, i: int, j: int) -> list:
    """Palavras com tempo, das cenas i..j, no relógio do corte. Cada áudio de bloco tem seu próprio alinhamento, e a
    última palavra de um bloco às vezes passa alguns centésimos do fim dele, ou a primeira do seguinte começa um pouco
    antes da anterior: foi isso que reprovou o único corte do EP-0015 em 14/12 ("tempos fora de ordem"), com revisão
    nota 5. Desvio de até FOLGA_LEGENDA_S é encaixado (no limite do bloco e em ordem); desvio maior fica como veio, e
    o portão continua reprovando, porque aí a transcrição falhou de verdade."""
    t0 = tl['cenas'][i]['inicio']
    saida = []
    for k in range(i, j + 1):
        base, dur = tl['cenas'][k]['inicio'] - t0, tl['cenas'][k]['duracao_s']
        for p, a, f in (cenas[k].get('palavras') or []):
            # 14/12 (EP-0015): "Contam" em -1,68 a 0,10 s. A palavra começa antes do bloco e termina dentro dele: só o
            # fim dela soa no corte. Palavra que cruza a borda é encaixada nela, por maior que seja o desvio do começo;
            # palavra inteira fora do bloco não soa no corte e sai da legenda.
            if f <= 0 or a >= dur + FOLGA_LEGENDA_S:
                continue
            if a < 0 < f:
                a = 0.0
            if a < dur < f:
                f = dur
            if dur < a <= dur + FOLGA_LEGENDA_S:
                a = dur
            if f < a and a - f <= FOLGA_LEGENDA_S:
                f = a
            a, f = base + a, base + f
            if saida and a < saida[-1][1] and saida[-1][1] - a <= FOLGA_LEGENDA_S:
                a, f = saida[-1][1], max(f, saida[-1][1])
            saida.append((p, a, f))
    return saida


def checar_legenda(palavras: list, total: float) -> list:
    """Sem palavras com tempo não há legenda confirmada: o corte não sai (auditoria S06-07/S07-11)."""
    if not palavras:
        return ['sem legenda: nenhuma palavra com tempo (transcrição falhou)']
    erros = []
    fora = [(n, p, a, f) for n, (p, a, f) in enumerate(palavras) if a < -0.05 or f > total + 0.5 or f < a]
    if not fora:
        fora = [(n, palavras[n][0], palavras[n][1], palavras[n][2]) for n in range(1, len(palavras))
                if palavras[n][1] < palavras[n - 1][1]]
    if fora:
        n, p, a, f = fora[0]
        erros.append(f'legenda com tempos fora do corte ou fora de ordem (palavra {n + 1} "{p}" em {a:.2f}-{f:.2f}s '
                     f'de {total:.2f}s; {len(fora)} no total)')
    if len(palavras) / max(total, 0.1) < PALAVRAS_POR_S_MIN:
        erros.append(f'legenda rala: {len(palavras)} palavras em {total:.1f}s')
    if (palavras[-1][2] - palavras[0][1]) / max(total, 0.1) < COBERTURA_MIN:
        erros.append('legenda cobre menos da metade do corte')
    return erros


def indices(rot: dict, corte: dict) -> dict:
    ordens = [b['ordem'] for b in rot['blocos']]
    return {'i': ordens.index(int(corte['bloco_inicial'])), 'j': ordens.index(int(corte['bloco_final'])),
            'capa': corte.get('capa'), 'titulo': corte.get('titulo')}
