"""Portão de execução do roteiro (13/11/2026): o que está escrito a automação consegue produzir?

Cada bloco vira: uma imagem parada gerada por IA (com movimento de câmera feito pelo render),
a narração em voz sintética, uma legenda curta desenhada pelo render e o som escolhido do
catálogo (data/catalogo_sons.json). Tudo o que fugir disso não tem como ser executado sem
uma pessoa, então reprova e o ato volta para reescrita.
"""
import json
import re
from pathlib import Path

from . import filmes
from .portao_fontes import _norm, _rx

CATALOGO = Path(__file__).resolve().parents[1] / 'data' / 'catalogo_sons.json'
MOVIMENTOS = ('zoom_in', 'zoom_out', 'pan_esquerda', 'pan_direita')
PALAVRAS_POR_SEGUNDO = 140 / 60    # Algenib, ritmo natural (medido pelo Whisper em 14/11/2026)
MIN_PALAVRAS_BLOCO = 15            # ~6,5 s na voz do canal: menos que isso a imagem pisca
MAX_LEGENDA = 40
MIN_PALAVRAS_IMAGEM, MAX_PALAVRAS_IMAGEM = 6, 60

# Texto dentro da imagem sai com letras erradas; marca e logotipo não podem aparecer.
TEXTO_NA_IMAGEM = _rx(r'logotipos?', r'logomarcas?', r'letreiros?', r'placas?', r'manchetes?', r'jorna(l|is)', r'revistas?',
                      r'escrit[oa]s?', r'palavras?', r'textos?', r'cartaz(es)?', r'letras?', r'tv globo', r'tv tupi',
                      r'marca d.agua', r'legenda', r'titulo',
                      r'capa d[eo] (livro|revista|disco|jornal|album|caderno|lp)')  # "capa de chuva" é roupa (EP-0005)
# O estilo é fixo no prompt-base do canal; o roteiro não escolhe outro.
OUTRO_ESTILO = _rx(r'sepia', r'fotografi\w*', r'foto', r'fotorrealis\w*', r'preto e branco', r'desenho animado', r'anime',
                   r'3d', r'cartoon', r'aquarela', r'realista')
# Uma imagem parada mostra um instante; câmera e passagem de tempo são do render.
TEMPO_OU_CAMERA = _rx(r'depois', r'em seguida', r'entao', r'comeca a', r'comecando a', r'se transforma', r'em sequencia',
                      r'corte para', r'zoom',
                      # câmera como MOVIMENTO ou ponto de vista; a câmera como OBJETO da cena (estúdio de TV, E43) é permitida
                      r'camera (se )?(aproxima\w*|afasta\w*|gira\w*|sobe|desce|acompanha\w*|segue|recua\w*|avanca\w*|'
                      r'passeia|corta|revela\w*|foca\w*|desliza\w*|move\w*|percorre\w*|viaja|mostra)',
                      r'movimento de camera', r'camera lenta', r'camera na mao', r'(ponto de vista|olhar) da camera',
                      r'plano.sequencia', r'travelling', r'ao longo', r'lentamente', r'aos poucos',
                      r'ate se', r'pouco a pouco', r'gradualmente')
# A imagem nunca mostra meio ou cena de suicídio, nem corpo ferido.
CENA_PROIBIDA = _rx(r'corda', r'enforc\w*', r'lac\w+ no pescoco', r'corpo pendurado', r'pendurad[oa]',
                    r'cadaver', r'sangue', r'ferida aberta', r'veneno')
# X11 (14/11/2026, pauta E33 "A menina que virou Pombagira" mantida pelo titular): quando a protagonista é ou foi
# criança ou adolescente, nada de sensualidade, romance ou corpo, nem na fala nem na imagem. A entidade aparece
# composta e vestida; a história trata de escolha e de destino. Vale para qualquer pauta com menor no centro.
MENOR_NA_PAUTA = _rx(r'menina', r'menino', r'crianca', r'garot[oa]', r'adolescente', r'mocinha', r'filha pequena',
                     r'mirim', r'eres?', r'pombagirinha')
SENSUAL = _rx(r'sensua\w*', r'sedu\w*', r'sexy', r'erotic\w*', r'amante', r'beij\w*', r'nua', r'nu',
              r'decote', r'seminua', r'insinuant\w*', r'provocant\w*', r'curvas', r'labios', r'quadris', r'coxas',
              r'prostitu\w*', r'bordel', r'cabare', r'programa com', r'deitou com', r'noite de amor', r'corpo dela')
# Entidades e orixás podem ser desenhados; o nome deles não marca pessoa real.
NAO_E_PESSOA = _rx(r'exu', r'seu', r'sete', r'pombagira', r'pomba gira', r'maria', r'padilha', r'mulambo', r'lira', r'ze',
                   r'xango', r'ogum', r'oxum', r'iansa', r'iemanja', r'oxossi', r'omolu', r'obaluaie', r'nana', r'oxala',
                   r'tv', r'globo', r'tupi', r'buzina', r'chacrinha', r'umbanda', r'candomble')
NAO_PRIMEIRO_NOME = {'revista', 'luta', 'jornal', 'programa', 'radio', 'tv', 'casa', 'terreiro', 'tenda', 'federacao'}
NOME = re.compile(r"\b([A-ZÀ-Ý][a-zà-ÿ]+(?:\s+(?:de|da|do|dos|das)\s+|\s+)[A-ZÀ-Ý][a-zà-ÿ]+(?:\s+[A-ZÀ-Ý][a-zà-ÿ]+)*)")


def carregar_catalogo():
    return json.loads(CATALOGO.read_text(encoding='utf-8'))


def protege_menor(con, pauta_id: str) -> bool:
    """A pauta tem menor de idade no centro? Lê protagonista e título do banco e a premissa do arquivo de pautas."""
    import json
    from pathlib import Path
    r = con.execute('SELECT protagonista, titulo FROM topics WHERE pauta_id=?', (pauta_id,)).fetchone()
    texto = ' '.join(str(x or '') for x in (r or ()))
    arq = Path(__file__).resolve().parents[1] / 'data' / 'pautas.jsonl'
    if arq.exists():
        for linha in arq.read_text(encoding='utf-8').splitlines():
            p = json.loads(linha)
            if p['pauta_id'] == pauta_id:
                texto += ' ' + ' '.join(str(p.get(k) or '') for k in ('protagonista', 'titulo', 'premissa'))
    return bool(MENOR_NA_PAUTA.search(_norm(texto)))


def pessoas_reais(con, pauta_id: str) -> list:
    """Nomes de pessoas reais da pauta (afirmações marcadas como pessoa_real), para não irem à imagem."""
    nomes = set()
    onde, ps = filmes.onde(pauta_id)
    for r in con.execute(f"SELECT proposition FROM claims WHERE {onde} AND sensitivity = 'pessoa_real'", ps):
        for m in NOME.finditer(r['proposition'] or ''):
            if not NAO_E_PESSOA.search(_norm(m.group(1))):
                nomes.add(m.group(1))
                primeiro = m.group(1).split()[0]
                if _norm(primeiro) not in NAO_PRIMEIRO_NOME:
                    nomes.add(primeiro)                # o primeiro nome sozinho também identifica
    return sorted(nomes)


# Nos 29 episódios aprovados até 26/12/2026: o EP-0035 deu 0,39; o seguinte, com final legítimo, 0,31; a mediana, 0,20.
MAX_RECONTA = 0.35


def ato_final_reconta(blocos: list) -> float:
    """Média, nos blocos do último ato (menos o fechamento fixo), da maior parte de palavras já dita num bloco anterior."""
    def raizes(b):
        return {w[:6] for w in re.findall(r'\w{4,}', (b.get('narracao') or '').lower())}
    atos = {b.get('ato') or 1 for b in blocos}
    ultimo = [b for b in blocos if (b.get('ato') or 1) == max(atos)][:-1] if len(atos) > 1 else []
    # filme (mais de 3 atos): compara só com o capítulo anterior. Com mais de 100 blocos, algum sempre parece por acaso, e o
    # último capítulo volta de propósito à cena do primeiro.
    antes = [raizes(b) for b in blocos if (b.get('ato') or 1) != max(atos)
             and (len(atos) <= 3 or (b.get('ato') or 1) == sorted(atos)[-2])]
    if len(ultimo) < 3:                                   # com um ou dois blocos a média não diz nada
        return 0.0
    return sum(max(len(raizes(b) & a) for a in antes) / max(1, len(raizes(b))) for b in ultimo) / len(ultimo)


def avaliar_execucao(blocos: list, pessoas=(), catalogo=None, protege_menor=False) -> list:
    catalogo = catalogo or carregar_catalogo()
    erros = []
    rx_pessoa = _rx(*[re.escape(_norm(p)) for p in pessoas]) if pessoas else None

    def falha(b, regra, msg):
        erros.append({'bloco': b.get('ordem'), 'regra': regra, 'msg': msg})

    for i, b in enumerate(blocos):
        tela = b.get('tela') or {}
        imagem, im = tela.get('imagem') or '', _norm(tela.get('imagem'))
        if tela.get('movimento') not in MOVIMENTOS:
            falha(b, 'X1', f'movimento "{tela.get("movimento")}" não existe; use {", ".join(MOVIMENTOS)}')
        n = len((b.get('narracao') or '').split())
        if i > 0 and n < MIN_PALAVRAS_BLOCO:
            falha(b, 'X2', f'narração de {n} palavras (~{n / PALAVRAS_POR_SEGUNDO:.0f} s): a imagem pisca; junte com o bloco vizinho')
        if len(tela.get('legenda') or '') > MAX_LEGENDA:
            falha(b, 'X3', f'legenda com mais de {MAX_LEGENDA} caracteres')
        if rx_pessoa and rx_pessoa.search(im):
            falha(b, 'X4', f'pessoa real nomeada na imagem ("{rx_pessoa.search(im).group(0)}"): descreva sem nome, de costas ou em silhueta')
        m = TEXTO_NA_IMAGEM.search(im)
        if m:
            falha(b, 'X5', f'a imagem pede texto ou marca ("{m.group(0)}"): a IA desenha letras erradas; mostre a cena sem escrita')
        m = OUTRO_ESTILO.search(im)
        if m:
            falha(b, 'X6', f'a imagem escolhe estilo ("{m.group(0)}"): o estilo é fixo do canal, descreva só a cena')
        m = TEMPO_OU_CAMERA.search(im)
        if m:
            falha(b, 'X7', f'a imagem descreve passagem de tempo ou câmera ("{m.group(0)}"): uma imagem parada mostra um instante só')
        if protege_menor:
            m = SENSUAL.search(im) or SENSUAL.search(_norm(b.get('narracao')))
            if m:
                falha(b, 'X11', f'a protagonista é ou foi menor de idade: nada de sensualidade, romance ou corpo ("{m.group(0)}")')
        m = CENA_PROIBIDA.search(im) or re.search(r'\bforcas?\b', imagem.lower())
        if m:
            falha(b, 'X10', f'a imagem mostra meio de morte ou ferimento ("{m.group(0)}"): mostre a consequência, a ausência, o céu, o povo')
        continua = bool(tela.get('continua'))
        if continua and i < 2:
            falha(b, 'X12', 'o gancho e o ritual têm imagem própria: tela.continua só a partir do bloco 3')
        elif continua and (blocos[i - 1].get('tela') or {}).get('continua'):
            falha(b, 'X12', 'uma imagem serve no máximo a dois blocos seguidos: este bloco precisa de imagem nova')
        npal = len(imagem.split())
        if continua:
            pass                                   # usa a imagem do bloco anterior; a descrição é opcional
        elif not MIN_PALAVRAS_IMAGEM <= npal <= MAX_PALAVRAS_IMAGEM:
            falha(b, 'X9', f'descrição da imagem com {npal} palavras (use de {MIN_PALAVRAS_IMAGEM} a {MAX_PALAVRAS_IMAGEM})')
        som = b.get('som')
        if not isinstance(som, dict):
            falha(b, 'X8', 'som deve ser {"ambiente": id, "efeito": id ou null} do catálogo')
            continue
        if som.get('ambiente') not in catalogo['ambiente']:
            falha(b, 'X8', f'ambiente "{som.get("ambiente")}" não está no catálogo de sons')
        if som.get('efeito') is not None and som.get('efeito') not in catalogo['efeito']:
            falha(b, 'X8', f'efeito "{som.get("efeito")}" não está no catálogo de sons')
    # X13 (23/11/2026): bloco que repete outro. O EP-0006 saiu com os blocos 10 e 11 copiados dos 8 e 9 e perdeu duas
    # rodadas de revisão por isso; o código pega de graça o que o revisor cobrava caro.
    telhas = []
    for b in blocos:
        w = re.findall(r'\w+', _norm(b.get('narracao')))
        telhas.append({tuple(w[k:k + 4]) for k in range(max(0, len(w) - 3))})
    for i, b in enumerate(blocos):
        for j in range(i):
            if telhas[i] and telhas[j] and len(telhas[i] & telhas[j]) / min(len(telhas[i]), len(telhas[j])) >= 0.6:
                falha(b, 'X13', f'a narração repete a do bloco {blocos[j].get("ordem")}: cada bloco precisa fazer a '
                                'história andar; escreva o que acontece depois, ou junte os dois')
                break
    # X14 (26/12/2026): ato final que reconta o anterior com outras palavras. No EP-0035 o ato 2 já terminava a história e o
    # ato 3 a contou de novo; o X13 só pega cópia. Medida: quanto do vocabulário de cada bloco final já está num bloco só.
    r = ato_final_reconta(blocos)
    if r > MAX_RECONTA:
        falha(next(b for b in blocos if b.get('ato') == blocos[-1].get('ato')), 'X14',
              f'o último ato reconta o que os atos anteriores já contaram ({r:.0%} das palavras repetidas): comece de onde o '
              'ato anterior parou e conte só o que ainda não aconteceu')
    return erros
