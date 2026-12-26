"""Ponte entre o roteiro aprovado e as etapas de mídia e render.

- prompt_imagem: o prompt-base do canal, com a luz do tom do ato (direção de arte), e a cena do bloco;
- arquivo_de_som: o arquivo do catálogo, se já existe e tem licença registrada;
- cenas_do_roteiro: a lista de cenas no formato do render.
"""
import re
import json
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
SONS = RAIZ / 'assets' / 'sons'

# Estilo 4, escolhido pelo titular em 13/11/2026 (ranking 4 > 1 > 3 > 2 no teste F1 no ChatGPT).
PROMPT_BASE = ('Wide 16:9 image, full frame, no black bars. Cinematic concept art for a dark folk-horror film: '
               'semi-realistic painted look, dramatic volumetric light, deep shadows, mist, film color grading in teal '
               'and amber. Setting: [CENARIO]. Scene: [CENA]. [PESSOAS], '
               'expressive faces. No text, no letters, no logo, no watermark, no gore, no explicit nudity.')
PESSOAS_PADRAO = 'Characters with dark skin portrayed with dignity'
# Cena passada na Península Ibérica (EP-0004, 15/11/2026: as Cortes de Sevilha de 1362 saíram com rei e nobres
# negros e casario brasileiro, porque o cenário e as pessoas vinham só da tradição da pauta).
IBERIA = re.compile(r'sevilha|castela|castelhan|espanh|portug|lisboa|beja|coimbra|madri|toledo|europ', re.I)
CENARIO_IBERIA = ('medieval and early-modern Iberian Peninsula (Castile, Portugal): stone palaces, cathedrals, '
                  'whitewashed villages, period clothing, no modern objects')
PESSOAS_IBERIA = 'Characters are Iberian Europeans of the period, portrayed with dignity'

# O cenário vem da tradição da pauta. No teste de 13/11, sem isso, o palácio de Oyó saiu como casario
# colonial brasileiro e o povo do mito, com roupa moderna.
CENARIOS = [
    (('vodu haitiano',), 'rural Haiti in the colonial era, sugar-cane fields, wooden huts, period clothing, no modern objects'),
    (('jeje', 'vodum', 'mina'), 'mythic pre-colonial kingdom of Dahomey in West Africa: earthen palaces, thatched roofs, '
                                'royal cloth and beads, period clothing, no colonial buildings, no modern objects; '
                                'light only from fire, torches and clay oil lamps, no glass lanterns, no kerosene lamps'),
    (('salvador',), 'Salvador, Bahia, by the sea, fishing boats and colonial houses, 20th century'),
    (('ketu', 'iorub'), 'mythic pre-colonial Yoruba kingdom in West Africa (Oyo, Ife): mud-brick walls, thatched roofs, '
                        'woven cloth, beaded crowns only on kings, period clothing, no colonial buildings, no modern objects; '
                        'light only from fire, torches and clay oil lamps, no glass lanterns, no kerosene lamps'),
]
CENARIO_BRASIL = ('Brazil in the 20th century: dirt roads, small towns, old city streets, terreiro yards, '
                  'period-appropriate clothing')


def cenario(tradicao: str = None) -> str:
    t = (tradicao or '').lower()
    for chaves, texto in CENARIOS:
        if any(k in t for k in chaves):
            return texto
    return CENARIO_BRASIL


def base_do_tom(tom: str = 'terror') -> str:
    """Prompt-base com a luz e a cor do tom do ato (direcao_arte.TONS). O traço do canal não muda."""
    from tronqueira.direcao_arte import TONS
    genero, luz = TONS.get(tom) or TONS['terror']
    return (PROMPT_BASE.replace('a dark folk-horror film', f'a {genero}')
            .replace('dramatic volumetric light, deep shadows, mist, film color grading in teal and amber', luz))


EPOCA_MAX = 120
# Auditoria S05-04: o lugar e a época vêm do roteiro, cena a cena, quando o roteirista os escreve (tela.epoca). Inferir
# pela tradição da pauta errava quando a história sai do lugar de origem (a Lapa numa pauta de tradição banta, Recife
# numa história que começa em Sevilha). Sem o campo, vale a inferência antiga.
GENERICO_EPOCA = 'period-accurate clothing, objects, buildings and light for that place and time, no anachronisms'


def epoca(bloco: dict) -> str:
    e = ((bloco.get('tela') or {}).get('epoca') or '').strip().rstrip('.')
    return e if 3 <= len(e) <= EPOCA_MAX else ''


def prompt_imagem(bloco: dict, tradicao: str = None) -> str:
    from tronqueira.direcao_arte import tom
    cena = (bloco.get('tela') or {}).get('imagem', '').strip().rstrip('.')
    iberia = bool(IBERIA.search(cena))
    tela = bloco.get('tela') or {}
    lugar = epoca(bloco)
    fixo = (tela.get('cenario_descricao') or '').strip().rstrip('.')
    if lugar:
        cenario_cena = f'{lugar}; {GENERICO_EPOCA}'
        iberia = bool(IBERIA.search(lugar)) or iberia
    else:
        cenario_cena = CENARIO_IBERIA if iberia else cenario(tradicao)
    if fixo:      # cenógrafo: a mesma descrição do lugar em toda cena que se passa nele
        cenario_cena = f'{fixo}; {cenario_cena}'
    hora = (tela.get('hora') or '').strip().lower()
    if hora in ('madrugada', 'amanhecer', 'dia', 'entardecer', 'noite'):
        cena += '. Time of day: ' + {'madrugada': 'late night before dawn', 'amanhecer': 'dawn', 'dia': 'daytime',
                                     'entardecer': 'dusk', 'noite': 'night'}[hora]
    if (tela.get('continuidade') or '').strip():
        cena += '. Continuity: ' + tela['continuidade'].strip().rstrip('.')[:200]
    quem = [q for q in (tela.get('personagens_descricao') or []) if isinstance(q, str) and q.strip()]
    if quem:     # 13/12/2026: o mesmo rosto, idade e roupa em todas as cenas do personagem
        cena += ('. Characters in this scene, always with exactly this appearance: ' + '; '.join(quem[:3]))
    return (base_do_tom(tom(bloco)).replace('[CENARIO]', cenario_cena)
            .replace('[CENA]', cena).replace('[PESSOAS]', PESSOAS_IBERIA if iberia else PESSOAS_PADRAO))


def tratar_imagem(origem, destino, largura=1920, altura=1080, limiar=8) -> dict:
    """Tira faixas pretas das bordas (o Nano Banana 2 Lite às vezes devolve a imagem com tarjas), recorta para
    16:9 e amplia para 1080p. Se as faixas ocupam mais de 12% da altura ou da largura, pede outra geração."""
    import numpy as np
    from PIL import Image
    im = Image.open(origem).convert('RGB')
    cinza = np.asarray(im.convert('L')).astype(float)
    linhas, colunas = cinza.mean(axis=1), cinza.mean(axis=0)

    def borda(v):
        i = 0
        while i < len(v) // 4 and v[i] < limiar:
            i += 1
        return i
    topo, base = borda(linhas), borda(linhas[::-1])
    esq, dir_ = borda(colunas), borda(colunas[::-1])
    h, w = cinza.shape
    faixa = max((topo + base) / h, (esq + dir_) / w)
    if faixa > 0.12:
        return {'ok': False, 'motivo': f'faixas pretas em {faixa:.0%} da imagem: gerar de novo', 'faixa': faixa}
    im = im.crop((esq, topo, w - dir_, h - base))
    alvo = largura / altura
    w2, h2 = im.size
    if w2 / h2 > alvo:                       # larga demais: corta as laterais
        novo = int(h2 * alvo)
        im = im.crop(((w2 - novo) // 2, 0, (w2 - novo) // 2 + novo, h2))
    else:                                    # alta demais: corta em cima e embaixo
        novo = int(w2 / alvo)
        im = im.crop((0, (h2 - novo) // 2, w2, (h2 - novo) // 2 + novo))
    im.resize((largura, altura), Image.LANCZOS).save(destino)
    return {'ok': True, 'faixa': faixa, 'cortou_faixas': faixa > 0}


def arquivo_de_som(tipo: str, som_id):
    if not som_id or som_id == 'silencio':
        return None
    achados = sorted((SONS / tipo).glob(f'{som_id}.*'))
    return achados[0] if achados else None


OPOSTO = {'zoom_in': 'zoom_out', 'zoom_out': 'zoom_in', 'pan_esquerda': 'pan_direita', 'pan_direita': 'pan_esquerda'}


def origem_da_imagem(blocos: list) -> dict:
    """{ordem: ordem do bloco cuja imagem ele usa}. Bloco com tela.continua usa a imagem do anterior (P4)."""
    origem = {}
    for i, b in enumerate(blocos):
        cont = (b.get('tela') or {}).get('continua') and i > 0
        origem[b['ordem']] = origem[blocos[i - 1]['ordem']] if cont else b['ordem']
    return origem


TRILHAS = RAIZ / 'assets' / 'trilhas'


def semente_da_trilha(rot: dict) -> int:
    import hashlib
    return int(hashlib.sha1((rot.get('titulo_de_trabalho') or '').encode()).hexdigest(), 16)


def trilhas_por_ato(rot: dict) -> dict:
    """{ato: arquivo da trilha}. O clima vem da escaleta (atos[].trilha); sem ele, mistério, suspense e melancolia.
    Dentro do clima, a faixa varia de episódio para episódio (escolha estável pelo título)."""
    cat = json.loads((RAIZ / 'data' / 'catalogo_trilhas.json').read_text(encoding='utf-8'))
    climas = {str(a.get('ato')): a.get('trilha') for a in (rot.get('escaleta') or {}).get('atos') or []}
    semente = semente_da_trilha(rot)
    out = {}
    for ato in {b.get('ato', 1) for b in rot['blocos']}:
        clima = climas.get(str(ato))
        if clima not in cat['climas']:
            clima = cat['padrao_por_ato'].get(str(ato), 'misterio')
        faixas = cat['climas'][clima]
        out[ato] = TRILHAS / faixas[semente % len(faixas)]
    return out


def _palavras(audio) -> list:
    p = Path(audio).with_suffix('.palavras.json')
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


def cenas_do_roteiro(rot: dict, imagens: dict, audios: dict, cues: list = None, **opcoes_cues) -> tuple:
    """imagens: {ordem do bloco que tem imagem própria: caminho}; audios: {ordem: caminho}.
    Bloco que continua a cena do anterior usa a mesma imagem, com o recorte de detalhe (tela.recorte) e o movimento
    trocado se repetir o do anterior. Devolve (cenas, sons_faltando).
    cues: folha de trilha opcional (tronqueira/cues.py). A produção não passa: vale a faixa do ato."""
    cenas, faltando = [], set()
    origem = origem_da_imagem(rot['blocos'])
    trilhas = trilhas_por_ato(rot) if TRILHAS.exists() else {}
    for b in rot['blocos']:
        som = dict(b.get('som') or {})
        if b.get('funcao') == 'ritual' and som.get('ambiente') in (None, 'silencio'):
            # assinatura sonora da abertura: o fósforo acende e a chama fica crepitando sob "Essa história vem de longe"
            # (no piloto, o silêncio depois de "Acende a vela" soou como corte seco)
            som['ambiente'] = 'fogo'
        amb, efe = arquivo_de_som('ambiente', som.get('ambiente')), arquivo_de_som('efeito', som.get('efeito'))
        for tipo, sid, arq in (('ambiente', som.get('ambiente'), amb), ('efeito', som.get('efeito'), efe)):
            if sid and sid != 'silencio' and arq is None:
                faltando.add(f'{tipo}/{sid}')
        tela = b.get('tela') or {}
        mov = tela.get('movimento', 'zoom_in')
        recorte = None
        if origem[b['ordem']] != b['ordem']:
            recorte = tela.get('recorte')
            if cenas and mov == cenas[-1]['movement']:
                mov = OPOSTO.get(mov, 'zoom_out')
        cenas.append({'scene_id': f"B{b['ordem']:02d}", 'image': imagens[origem[b['ordem']]], 'audio': audios[b['ordem']],
                      'movement': mov, 'recorte': recorte,
                      'legenda': (b.get('tela') or {}).get('legenda'),
                      'cartao': (b.get('tela') or {}).get('cartao_fonte'), 'texto': b.get('narracao', ''),
                      'palavras': _palavras(audios[b['ordem']]),
                      'trilha': trilhas.get(b.get('ato', 1)),
                      'ambiente': amb, 'efeito': efe})
    if cues is not None:
        from .cues import resolver
        r = resolver(rot, cues, trilhas, **opcoes_cues)
        for b, c in zip(rot['blocos'], cenas):
            c.update({'trilha': r['cenas'][b['ordem']]['trilha'], 'silencio': r['cenas'][b['ordem']]['silencio']})
        for aviso in r['avisos']:
            print(f'folha de trilha: {aviso}', flush=True)
    return cenas, sorted(faltando)


SEM_CARTAO = {'gancho', 'ritual', 'fechamento'}


def marcar_cartoes(rot: dict, rotulo, maximo: int = 3, distancia: int = 4) -> int:
    """Cartão de fonte na tela (decisão de 28/11/2026, a partir da produção de 1/12). Até `maximo` por episódio, um em
    cada parte da história (começo, meio, fim), cada um com uma fonte diferente, com pelo menos `distancia` blocos entre
    um e outro; só em bloco que cita fonte, não tem legenda e não é gancho, ritual nem fechamento.
    rotulo(claim_ids) devolve o texto ou None (fonte sem autor não vira cartão)."""
    blocos = rot['blocos']
    for b in blocos:
        b.setdefault('tela', {}).pop('cartao_fonte', None)
    n = len(blocos)
    usados, escolhidos = set(), []
    for parte in range(maximo):
        for i in range(parte * n // maximo, (parte + 1) * n // maximo):
            b = blocos[i]
            if b.get('funcao') in SEM_CARTAO or b['tela'].get('legenda') or not b.get('fontes'):
                continue
            if escolhidos and i - escolhidos[-1] < distancia:
                continue
            texto = rotulo(b['fontes'])
            if not texto or texto in usados:
                continue
            b['tela']['cartao_fonte'] = texto
            usados.add(texto)
            escolhidos.append(i)
            break
    return len(escolhidos)
