"""Etapa 10: título, descrição com capítulos, tags e três thumbnails no padrão do kit visual.

O texto (título, frases da thumbnail, descrição, capítulos, tags) é escrito pelo Sonnet a partir do roteiro aprovado
e passa por um portão de código. As três artes de fundo vêm do mesmo gerador de imagens das cenas, com a composição
pedida para a thumbnail (figura à direita, escuro à esquerda para o texto); o texto e o selo são aplicados por código
com as fontes do kit (Anton e Montserrat). A primeira thumbnail vai na publicação; as outras duas ficam para o teste
A/B do YouTube Studio ("Testar e comparar"), que a API não oferece.

Padrão de thumbnail (pesquisa de 407 vídeos do nicho, 11/11/2026): noite e uma fonte de luz; cena de conflito,
figura de mistério ou Pombagira; de 2 a 4 palavras grossas, branco e amarelo; selo com o nome do canal; entidade
famosa nunca como "Quem é...".

Promessa (auditoria S09-01): o portão de código confere a forma; um modelo leve e de outra família (o mesmo revisor
da narrativa) confere se o título, os textos e as cenas das thumbnails e o gancho da descrição prometem algo que o
roteiro não entrega ou contradizem a história. Problema numa thumbnail descarta só aquela; no título ou no gancho,
a embalagem é pedida de novo e, se persistir, reprova antes de gastar com voz e imagens.
"""
import json
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import filmes, modelos, series
from .execucao import CENA_PROIBIDA, SENSUAL, _norm
from .roteiro import _chamar

RAIZ = Path(__file__).resolve().parents[1]
FONTES = RAIZ / 'assets' / 'fontes'
MODELO = 'claude-sonnet-5-5'
REVISOR = 'gemini-3.5-flash-lite'
COR_LINHA = {'Entidades': '#9E1B1B', 'Itãs e voduns': '#C9A227', 'Parábolas': '#6F8FAF', 'Umbanda Sagrada': '#6B4E8E'}
AMARELO, BRANCO = '#FFD34D', '#FFFFFF'
MAX_TITULO = 70
COMPOSICAO = ('Thumbnail composition: close framing, the main figure on the right half of the frame, large empty dark '
              'negative space on the upper left, a single strong light source, high contrast, night.')

SISTEMA = (
    'Você cuida da embalagem dos vídeos de um canal de histórias de religiões afro-brasileiras no YouTube: título, '
    'thumbnail e descrição. A embalagem promete o que a história entrega, sem mentir nem exagerar o que não acontece. '
    'Responda só com JSON no formato pedido.')
FORMATO = {
    'titulo': 'até 60 caracteres; promete consequência, segredo, preço ou proibição; nome do protagonista no começo '
              'quando ajuda a busca; nunca "Quem é" para entidade ou orixá conhecido',
    'titulos_alternativos': ['outro título', 'outro título'],
    'thumbnails': [{'familia': 'conflito | misterio | pombagira',
                    'texto': ['linha 1', 'linha 2'],
                    'cena': 'o que a imagem mostra, como para um ilustrador: quem, onde, a emoção no rosto, a luz'}],
    'gancho_descricao': 'duas frases que aparecem antes do "mais" na descrição: a pergunta da história, sem revelar o fim',
    'resumo': 'de 2 a 3 frases sobre a história, sem revelar o desfecho',
    'capitulos': ['nome curto do ato 1', 'nome curto do ato 2', 'nome curto do ato 3'],
    'tags': ['até 15 tags, do termo mais específico ao mais geral'],
    'hashtags': ['3 hashtags sem espaço, começando com #'],
}
REGRAS = [
    'Três thumbnails, de famílias diferentes quando possível: "conflito" (a entidade e uma pessoa num momento de '
    'tensão, emoção legível no rosto), "misterio" (a figura sozinha, velada ou meio na sombra, diante de portão, '
    'cemitério, casarão ou encruzilhada) e, só se a história é de Pombagira, "pombagira" (close ou meio corpo, olhar '
    'direto, vermelho dominante, rosa ou taça).',
    'Texto da thumbnail: de 2 a 4 palavras no total, em 1 ou 2 linhas de até 14 caracteres cada, que prometem '
    'consequência, segredo ou proibição, ou falam com quem vê ("Pagou o preço", "Não entregue", "E a sua culpa?"). '
    'Nunca repete o título.',
    'A cena da thumbnail não mostra sangue, ferida, corda, arma apontada nem nudez, e nunca põe pessoa real.',
    'Capítulos: um nome por ato, de 2 a 5 palavras, sem revelar o desfecho.',
    'Saudação ritual (Kaô Kabecilê, Laroyê, Eparrei, Odoyá, Saravá...) nunca vira texto de thumbnail: é reza, não chamada.',
]
SAUDACOES = re.compile(r'\b(kao|kaô|kabecil[eê]|laroy[eê]|eparr?ei|epa ?hei|odoy[aá]|sarav[aá]|ora ?ye ?y[eê]|atot[oô]|'
                       r'ok[eê] aro|ag[oô]|axe|axé|motumb[aá]|mojub[aá]|salve)\b', re.I)


# ---------------- portão de embalagem ----------------

def checar(emb: dict, protege_menor=False, pessoas=()) -> list:
    erros = []
    t = (emb.get('titulo') or '').strip()
    if not t:
        erros.append('falta o título')
    elif len(t) > MAX_TITULO:
        erros.append(f'título com {len(t)} caracteres (máximo {MAX_TITULO})')
    if re.search(r'\bquem (e|é|foi)\b', t.lower()) and not emb.get('filme'):
        erros.append('título "Quem é...": a pesquisa mostrou que isso fracassa com entidade conhecida')
    thumbs = emb.get('thumbnails') or []
    if len(thumbs) != 3:
        erros.append(f'{len(thumbs)} thumbnails (são 3)')
    for i, th in enumerate(thumbs, 1):
        linhas = [l for l in (th.get('texto') or []) if l and l.strip()]
        npal = sum(len(l.split()) for l in linhas)
        if not 2 <= npal <= 4 or not 1 <= len(linhas) <= 2:
            erros.append(f'thumbnail {i}: {npal} palavras em {len(linhas)} linhas (de 2 a 4 palavras, 1 ou 2 linhas)')
        if any(len(l) > 16 for l in linhas):
            erros.append(f'thumbnail {i}: linha com mais de 16 caracteres')
        if SAUDACOES.search(' '.join(linhas)):
            erros.append(f'thumbnail {i}: saudação ritual no texto ("{SAUDACOES.search(" ".join(linhas)).group(0)}")')
        cena = th.get('cena') or ''
        m = CENA_PROIBIDA.search(_norm(cena))
        if m:
            erros.append(f'thumbnail {i}: cena proibida ("{m.group(0)}")')
        if protege_menor:
            if th.get('familia') == 'pombagira':
                erros.append(f'thumbnail {i}: pauta com menor de idade não usa a família "pombagira"')
            m = SENSUAL.search(_norm(cena + ' ' + ' '.join(linhas) + ' ' + t))
            if m:
                erros.append(f'thumbnail {i}: protagonista menor de idade, nada de sensualidade ("{m.group(0)}")')
        for p in pessoas:
            if p and p.lower() in (cena + ' ' + ' '.join(linhas)).lower():
                erros.append(f'thumbnail {i}: pessoa real ({p}) na thumbnail')
    if len(emb.get('capitulos') or []) != 3:
        erros.append('são 3 capítulos, um por ato')
    tags = emb.get('tags') or []
    if sum(len(x) for x in tags) + len(tags) > 480:
        erros.append('tags passam de 500 caracteres')
    return erros


SISTEMA_PROMESSA = (
    'Você confere a embalagem de um vídeo de histórias contra o roteiro dele. Para o título, para cada thumbnail '
    '(texto e cena) e para o gancho da descrição, aponte só o que promete algo que o roteiro não entrega ou contradiz '
    'a história: acontecimento, personagem, desfecho, lugar ou época que não estão no roteiro, ou o contrário do que '
    'acontece. Curiosidade, mistério e tom forte são aceitáveis; prometer o que não acontece não é. Não comente '
    'estilo, tamanho nem gramática. Responda só com JSON: {"problemas": [{"campo": "titulo | thumbnail 1 | '
    'thumbnail 2 | thumbnail 3 | gancho_descricao", "o_que": "o que é prometido e não acontece"}]}; sem problema, '
    '{"problemas": []}.')


def conferir_promessa(con, ep, emb, rot, tentativa, chamar) -> list:
    """Erros de promessa no formato do portão ("thumbnail N: ..." ou "promessa no título: ..."). Resposta inválida
    é pedida de novo uma vez; sem resposta válida, reprova (sem parecer não é aprovação)."""
    pedido = json.dumps({
        'tarefa': 'promessa',
        'roteiro': {'titulo_de_trabalho': rot.get('titulo_de_trabalho'), 'escaleta': rot.get('escaleta'),
                    'narracao': [b.get('narracao') for b in rot.get('blocos') or []]},
        'embalagem': {'titulo': emb.get('titulo'), 'gancho_descricao': emb.get('gancho_descricao'),
                      'thumbnails': [{'numero': i, 'texto': th.get('texto'), 'cena': th.get('cena')}
                                     for i, th in enumerate(emb.get('thumbnails') or [], 1)]}}, ensure_ascii=False)
    resp = None
    for vez in (1, 2):
        r = _chamar(con, f'{ep}:embalagem:promessa:t{tentativa}' + (f':r{vez}' if vez > 1 else ''), REVISOR,
                    SISTEMA_PROMESSA, pedido, 1500, chamar)
        if isinstance(r, dict) and isinstance(r.get('problemas'), list):
            resp = r
            break
    if resp is None:
        return ['promessa: a conferência não devolveu resposta válida']
    erros = []
    for p in resp['problemas']:
        if not isinstance(p, dict):
            continue
        campo, o_que = str(p.get('campo') or '').strip().lower(), (p.get('o_que') or '').strip()
        m = re.match(r'thumbnail\s*(\d)', campo)
        if m:
            erros.append(f'thumbnail {m.group(1)}: promete o que a história não entrega ({o_que})')
        else:
            erros.append(f'promessa no {"título" if campo.startswith("titulo") else campo or "texto"}: {o_que}')
    return erros


TAMANHO_TEXTO = re.compile(r'^thumbnail \d: (\d+ palavras em|linha com mais de 16)')
SISTEMA_ENCURTAR = (
    'Você reescreve só o texto de thumbnails de YouTube. Cada texto novo tem de 2 a 4 palavras NO TOTAL (conte), em 1 '
    'ou 2 linhas de até 14 caracteres cada, em maiúsculas, e mantém a ideia do original: consequência, segredo ou '
    'proibição. Exemplos válidos: ["PAGOU", "O PREÇO"], ["NÃO ENTREGUE"], ["ELA VOLTOU", "DE NOITE"]. Sem saudação '
    'ritual. Responda só com JSON: {"textos": {"<número>": ["LINHA 1", "LINHA 2"]}}.')


def encurtar_textos(con, ep, thumbs: list, numeros: set, chamar=modelos.chamar, rodada='') -> list:
    """Último recurso quando só o tamanho do texto reprova (EP-0013, 04/12/2026: as três thumbnails vieram com 5 e 6
    palavras nas duas tentativas). Uma chamada curta reescreve só esses textos; cena e família ficam. Quem decide se
    passou é o portão de sempre."""
    pedido = json.dumps({'tarefa': 'encurtar_thumbnails', 'textos': {str(i): thumbs[i - 1].get('texto') for i in sorted(numeros) if i <= len(thumbs)}},
                        ensure_ascii=False)
    r = _chamar(con, f'{ep}:embalagem:{rodada}encurtar', MODELO, SISTEMA_ENCURTAR, pedido, 400, chamar)
    novos = (r or {}).get('textos') if isinstance(r, dict) else None
    if not isinstance(novos, dict):
        return thumbs
    saida = []
    for i, th in enumerate(thumbs, 1):
        t = novos.get(str(i))
        ok = isinstance(t, list) and all(isinstance(x, str) for x in t)
        saida.append({**th, 'texto': [x.strip() for x in t]} if i in numeros and ok else th)
    return saida


def consertar(emb: dict, erros: list, protege_menor=False, pessoas=()) -> tuple:
    """Consertos sem modelo (25/12/2026): faltou nome de capítulo, entra "Parte N", que capitulos() já usa; título
    reprovado dá lugar ao primeiro alternativo que passa na forma. A promessa do título novo é conferida em seguida."""
    emb = dict(emb)
    if any(e.startswith('são 3 capítulos') for e in erros):
        nomes = [c for c in (emb.get('capitulos') or []) if isinstance(c, str) and c.strip()][:3]
        emb['capitulos'] = nomes + [f'Parte {n}' for n in range(len(nomes) + 1, 4)]
        erros = [e for e in erros if not e.startswith('são 3 capítulos')]
    do_titulo = [e for e in erros if e.startswith(('título', 'falta o título', 'promessa no título'))]
    if do_titulo:
        for alt in emb.get('titulos_alternativos') or []:
            novo = {**emb, 'titulo': alt}
            if isinstance(alt, str) and not any(e.startswith(('título', 'falta o título'))
                                                for e in checar(novo, protege_menor, pessoas)):
                emb, erros = novo, [e for e in erros if e not in do_titulo]
                break
    return emb, erros


RADAR = Path(__file__).resolve().parents[1] / 'docs' / 'pesquisas' / 'radar' / 'radar.json'


def aparar_texto(linhas: list) -> list:
    """Texto de miniatura comprido demais, sem modelo: fica a primeira linha que sozinha cabe no padrão ("Siga o cego / ou
    se perca" vira "Siga o cego"). Sem linha que sirva, devolve como veio e o portão decide."""
    for l in linhas or []:
        if isinstance(l, str) and 2 <= len(l.split()) <= 4 and len(l.strip()) <= 16:
            return [l.strip()]
    return linhas


def _rodada(con, ep: str) -> str:
    """Prefixo das operações. Episódio que já parou na embalagem pede uma embalagem nova: a resposta reprovada está paga e
    guardada, e relê-la reprovaria igual para sempre (EP-0020, 15 e 25/12/2026)."""
    if con is None:
        return ''
    n = con.execute("SELECT COUNT(*) FROM episode_events WHERE episode_id=? AND to_state='FALHA' AND reason LIKE 'embalagem (texto)%'",
                    (ep,)).fetchone()[0]
    return f'r{n}:' if n else ''


def titulos_em_alta(pauta: dict, caminho=None) -> list:
    """Os títulos que mais puxam público hoje sobre o mesmo assunto, do radar de demanda (S09-15). Lista vazia sem radar."""
    try:
        import importlib.util
        esp = importlib.util.spec_from_file_location('radar_demanda', Path(__file__).resolve().parents[1] / 'scripts' / 'radar_demanda.py')
        radar = importlib.util.module_from_spec(esp)
        esp.loader.exec_module(radar)
        medidas = json.loads(Path(caminho or RADAR).read_text(encoding='utf-8'))
        m = medidas.get(radar.consulta(pauta.get('protagonista'), pauta.get('titulo'), pauta.get('category'))) or {}
        return [{'titulo': t['titulo'][:120], 'views_por_dia': round(t['views_dia'])} for t in m.get('top') or []][:3]
    except Exception:   # noqa: BLE001  (é só referência: sem ela o pedido segue como antes)
        return []


def pedir(con, ep, rot, pauta: dict, protege_menor=False, pessoas=(), chamar=modelos.chamar,
          chamar_revisor=None) -> dict:
    """Pede a embalagem ao Sonnet e confere a forma e a promessa; com erro, pede de novo uma vez com a lista."""
    revisor = chamar_revisor or chamar
    base = {'tarefa': 'embalagem', 'formato_da_resposta': FORMATO, 'regras': REGRAS,
            'pauta': {k: pauta.get(k) for k in ('linha', 'categoria', 'tradicao', 'protagonista', 'titulo')},
            'protagonista_menor_de_idade': protege_menor,
            'roteiro': {'titulo_de_trabalho': rot.get('titulo_de_trabalho'), 'escaleta': rot.get('escaleta'),
                        'narracao': [b['narracao'] for b in rot['blocos']]}}
    filme = filmes.da_pauta(rot.get('pauta_id'))
    if filme:
        base['filme'] = {'pergunta': filme['pergunta'], 'como_usar':
                         'É um filme com a história completa. O título é a pergunta que o público faz, com o nome da entidade, '
                         'em até 60 caracteres, e pode começar por "Quem é" ou "Quem foi". Parta de filme.pergunta.'}
    alta = titulos_em_alta(pauta)
    if alta:
        base['titulos_que_ja_puxam_publico'] = {
            'como_usar': 'títulos de outros canais sobre o mesmo assunto: veja que palavras e que promessa o público procura. '
                         'Não copie nem imite a frase; o título tem de prometer só o que este roteiro entrega.', 'lista': alta}
    erros, rodada = [], _rodada(con, ep)
    for tentativa in (1, 2):
        pedido = {**base, 'erros_a_corrigir': erros} if erros else base
        emb = _chamar(con, f'{ep}:embalagem:{rodada}t{tentativa}', MODELO, SISTEMA, json.dumps(pedido, ensure_ascii=False),
                      3000, chamar) or {}
        if filme:
            emb['filme'] = True
        erros = checar(emb, protege_menor, pessoas)
        if not erros:
            erros = conferir_promessa(con, ep, emb, rot, f'{rodada}{tentativa}', revisor)
        if not erros:
            return {'ok': True, 'embalagem': emb}
    # Só as thumbnails erradas? Fica com as boas (ao menos uma) em vez de travar o episódio (EP-0004, 15/11/2026:
    # a thumbnail 2 veio com 6 palavras nas duas tentativas). As que sobram também passam pela promessa.
    emb, erros = consertar(emb, erros, protege_menor, pessoas)
    if all(e.startswith('thumbnail ') or e.endswith('thumbnails (são 3)') for e in erros):
        thumbs = emb.get('thumbnails') or []
        ruins = {int(m.group(1)) for e in erros for m in [re.match(r'thumbnail (\d)', e)] if m}
        def _boas(ths, fora):
            return [th for i, th in enumerate(ths, 1)
                    if i not in fora and not checar({**emb, 'thumbnails': [th, th, th]}, protege_menor, pessoas)]
        boas = _boas(thumbs, ruins)
        # Nenhuma serve e o defeito é só o tamanho do texto: uma chamada curta reescreve esses textos.
        if not boas and ruins and all(TAMANHO_TEXTO.search(e) for e in erros):
            emb = {**emb, 'thumbnails': encurtar_textos(con, ep, thumbs, ruins, chamar, rodada)}
            thumbs = emb['thumbnails']
            boas = _boas(thumbs, set())
            if not boas:
                thumbs = [{**th, 'texto': aparar_texto(th.get('texto'))} for th in thumbs]
                emb = {**emb, 'thumbnails': thumbs}
                boas = _boas(thumbs, set())
        # título que promete demais dá lugar aos alternativos, um de cada vez, e cada um passa pela mesma conferência
        titulos = [emb.get('titulo')] + [a for a in emb.get('titulos_alternativos') or [] if isinstance(a, str) and a != emb.get('titulo')
                                         and not any(e.startswith(('título', 'falta o título'))
                                                     for e in checar({**emb, 'titulo': a}, protege_menor, pessoas))]
        for k, titulo in enumerate(titulos[:3] if boas else []):
            emb = {**emb, 'titulo': titulo}
            reduzida = {**emb, 'thumbnails': boas}
            promessa = conferir_promessa(con, ep, reduzida, rot, f'{rodada}final' + (f'-alt{k}' if k else ''), revisor)
            if any(e.startswith('promessa no título') for e in promessa) and k + 1 < len(titulos[:3]):
                continue
            if not any(not e.startswith('thumbnail ') for e in promessa):
                ruins2 = {int(m.group(1)) for e in promessa for m in [re.match(r'thumbnail (\d)', e)] if m}
                finais = [th for i, th in enumerate(boas, 1) if i not in ruins2]
                if finais:
                    return {'ok': True, 'embalagem': {**emb, 'thumbnails': finais}, 'avisos': erros + promessa}
            erros = erros + promessa
            break
    return {'ok': False, 'embalagem': emb, 'erros': erros}


# ---------------- thumbnail ----------------

def _fonte(nome, tamanho, peso=None):
    f = ImageFont.truetype(str(FONTES / nome), tamanho)
    if peso:
        f.set_variation_by_axes([peso])
    return f


def compor_thumbnail(fundo: Path, linhas: list, cor_linha: str, destino: Path, selo: str = 'simbolo') -> Path:
    """1280x720 no padrão do kit: arte de fundo, sombra à esquerda, texto Anton (branco e amarelo) no alto à
    esquerda, com contorno escuro de 7% do tamanho da letra para ler sobre qualquer fundo. A letra maiúscula do Anton
    ocupa 86% do corpo: com 132 px, cada linha tem cerca de 16% da altura da imagem (o mínimo recomendado é 15%).
    selo: 'simbolo' (só o símbolo do canal, que segue reconhecível pequeno), 'nome' (caixa com o nome, ilegível
    abaixo de uns 400 px de largura) ou None."""
    W, H = 1280, 720
    img = Image.open(fundo).convert('RGB')
    escala = max(W / img.width, H / img.height)
    img = img.resize((round(img.width * escala), round(img.height * escala)), Image.LANCZOS)
    x0, y0 = (img.width - W) // 2, (img.height - H) // 2
    img = img.crop((x0, y0, x0 + W, y0 + H))
    # sombra em degradê no lado do texto, para ler em tamanho pequeno
    sombra = Image.new('L', (W, H), 0)
    ds = ImageDraw.Draw(sombra)
    for x in range(W):
        ds.line([(x, 0), (x, H)], fill=int(max(0, 170 * (1 - x / (W * 0.62)))))
    img = Image.composite(Image.new('RGB', (W, H), (8, 9, 12)), img, sombra)
    d = ImageDraw.Draw(img)

    linhas = [l.upper().strip() for l in linhas if l and l.strip()][:2]
    tam = 132
    while tam > 70:
        f = _fonte('Anton-Regular.ttf', tam)
        if all(d.textlength(l, font=f) <= 700 for l in linhas):
            break
        tam -= 6
    f = _fonte('Anton-Regular.ttf', tam)
    camada = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    dc = ImageDraw.Draw(camada)
    y = 40
    for i, l in enumerate(linhas):
        dc.text((48, y + 6), l, font=f, fill=(0, 0, 0, 230))
        y += round(tam * 0.98)
    camada = camada.filter(ImageFilter.GaussianBlur(12))
    img.paste(camada, (0, 0), camada)
    d = ImageDraw.Draw(img)
    y = 40
    contorno = max(2, round(tam * 0.07))
    for i, l in enumerate(linhas):
        d.text((48, y), l, font=f, fill=BRANCO if i == 0 else AMARELO, stroke_width=contorno, stroke_fill=(8, 9, 12))
        y += round(tam * 0.98)
    if selo == 'simbolo':
        # selo aprovado em 16/11/2026: o próprio avatar, redondo, no canto inferior esquerdo (a duração do vídeo
        # fica no direito)
        simb = Image.open(RAIZ / 'assets' / 'marca' / 'selo_thumbnail.png').convert('RGBA')
        img.paste(simb, (28, H - simb.height - 28), simb)
        destino = Path(destino)
        img.save(destino, 'JPEG', quality=90, optimize=True)
        return destino
    if selo is None:
        destino = Path(destino)
        img.save(destino, 'JPEG', quality=90, optimize=True)
        return destino

    # selo: caixa escura com borda na cor da linha, casinha com chama e o nome do canal
    fs = _fonte('Montserrat-Variable.ttf', 15, 700)
    texto = 'HISTÓRIAS DA TRONQUEIRA'
    larg = 22 + 10 + d.textlength(texto, font=fs) + 28
    x, yb, alt = 32, H - 28 - 41, 41
    d.rounded_rectangle([x, yb, x + larg, yb + alt], radius=6, fill=(14, 17, 22), outline=cor_linha, width=2)
    ix, iy = x + 14, yb + 8
    d.line([(ix, iy + 10), (ix + 11, iy), (ix + 22, iy + 10)], fill=cor_linha, width=2)
    d.rectangle([ix + 3, iy + 10, ix + 19, iy + 25], outline=cor_linha, width=2)
    d.ellipse([ix + 8, iy + 14, ix + 14, iy + 23], fill='#E8A33D')
    d.text((ix + 32, yb + 11), texto, font=fs, fill='#F1E6D2')
    destino = Path(destino)
    img.save(destino, 'JPEG', quality=90, optimize=True)
    return destino


# ---------------- descrição ----------------

def _tempo(s: float) -> str:
    s = int(s)
    return f'{s // 60:02d}:{s % 60:02d}' if s < 3600 else f'{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}'


def capitulos(rot: dict, timeline: dict, nomes: list) -> list:
    """[(início em s, nome)] do começo de cada ato. O YouTube exige o primeiro em 00:00, três ou mais e 10 s cada."""
    inicios = {}
    for b, c in zip(rot['blocos'], timeline['cenas'], strict=True):
        inicios.setdefault(b.get('ato', 1), c['inicio'])
    caps = [(0.0 if i == 0 else inicios[a], nomes[i] if i < len(nomes) else f'Parte {i + 1}')
            for i, a in enumerate(sorted(inicios))]
    ok = len(caps) >= 3 and all(caps[i + 1][0] - caps[i][0] >= 10 for i in range(len(caps) - 1)) \
        and timeline['total_s'] - caps[-1][0] >= 10
    return caps if ok else []


# Rótulo editorial fixo, por código, a partir da categoria da pauta (o "Sobre" do canal promete dizer o que é
# registro, lenda ou ficção; a pesquisa de identidade pôs o rótulo honesto como prioridade P0)
ROTULO = {
    'Itã documentado': 'Sobre esta história: itã registrado em fonte; as versões mudam de casa para casa.',
    'Fato histórico documentado': ('Sobre esta história: fato histórico com fonte; o que é relato ou tradição oral '
                                   'vem dito como tal.'),
    'Lenda popular': 'Sobre esta história: lenda popular, contada de boca em boca, sem versão única.',
    'Ficção com entidade': 'Sobre esta história: ficção do canal com a entidade, sem versão tradicional.',
    'Ficção original': 'Sobre esta história: ficção original do canal.',
    'Interpretação de autor ou corrente': ('Sobre esta história: versão de autores e correntes, com fato e lenda '
                                           'separados; não é consenso entre as casas.'),
}


def rotulo(categoria: str | None) -> str:
    return ROTULO.get(categoria or '', '')


# Onde comprar o livro do canal (vol. 1). O Kindle entra aqui quando a Amazon liberar a página.
def links_livro(catalogo: dict) -> list[str]:
    """Só expõe o Kindle com ASIN válido e página verificada ou link confirmado pelo titular."""
    linhas = ['Livro do canal, Histórias da Tronqueira vol. 1 (impresso): ' +
              catalogo['impresso']['url']]
    kindle = catalogo.get('kindle') or {}
    asin = kindle.get('asin')
    if ((kindle.get('pagina_verificada') is True or kindle.get('link_confirmado_titular') is True)
            and isinstance(asin, str) and re.fullmatch(r'[A-Z0-9]{10}', asin)):
        linhas.append('Livro do canal, Histórias da Tronqueira vol. 1 (Kindle): https://www.amazon.com.br/dp/' + asin)
    return linhas


_DISTRIBUICAO = RAIZ / 'docs/livro/LIVRO-01/distribuicao.json'   # dado do repositório privado
LIVRO = (links_livro(json.loads(_DISTRIBUICAO.read_text(encoding='utf-8'))) if _DISTRIBUICAO.exists() else [])


def descricao(emb: dict, rot: dict, caps: list, categoria: str | None = None) -> str:
    partes = [emb.get('gancho_descricao', '').strip(), '', emb.get('resumo', '').strip(), '']
    if rot.get('serie'):
        partes += [series.linha_da_descricao(rot['serie']), '']
    if rotulo(categoria):
        partes += [rotulo(categoria), '']
    if caps:
        partes += ['Capítulos'] + [f'{_tempo(t)} {n}' for t, n in caps] + ['']
    if rot.get('aviso_descricao'):
        partes += [rot['aviso_descricao'], '']
    partes += [rot.get('descricao_fontes') or '', '']
    if LIVRO:
        partes += LIVRO + ['']
    partes += ['Sons e trilha: Freesound (CC0).', '', ' '.join(emb.get('hashtags') or [])]
    return '\n'.join(partes).strip() + '\n'
