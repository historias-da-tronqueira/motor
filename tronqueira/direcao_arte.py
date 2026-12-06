"""Direção de arte por história: a paleta e a luz acompanham o sentimento de cada ato (decisão do titular, 05/12/2026).

    "A paleta de cores tem que ter a ver com a história e o sentimento geral do que a história vai passar.
     Sou contra alterar a paleta de uma história de terror só por medo. História de terror deve ter estética
     de terror." (S05-05, S09-09, S19-18)

Quem escolhe é o roteirista, na escaleta, que já vê a história inteira: um gênero para o episódio e um tom de luz por
ato, de uma lista fechada. Este módulo faz o papel de continuísta, sem chamar modelo:
- tom fora da lista ou ausente vira o do ato anterior (ou o padrão do gênero);
- em história de terror, todos os atos menos o último ficam na família do terror (terror ou mistério). O último
  pode clarear (amanhecer, luto), porque o desfecho pode pedir isso; o começo e o clímax, não;
- no máximo três tons por episódio;
- o que foi corrigido fica registrado em `ajustes`, no roteiro.
O traço do canal (pintura cinematográfica semi-realista) não muda: muda a luz e a cor. Roteiro antigo, sem direção de
arte, continua com o tom "terror", que é exatamente o prompt-base de 13/11.
"""

GENERO_PADRAO = 'terror'
GENEROS = {
    'terror': 'assombração, cobrança, pacto, medo; o canal nasceu aqui',
    'misterio': 'enigma e investigação, mais tensão do que susto',
    'drama': 'perda, escolha, conto moral sem assombração',
    'mito': 'itã e origem: criação, realeza, guerra e axé dos orixás',
}
# Tom de luz -> (gênero do filme no prompt, luz e cor). "terror" reproduz o prompt-base escolhido em 13/11 (Estilo 4).
TONS = {
    'terror': ('dark folk-horror film',
               'dramatic volumetric light, deep shadows, mist, film color grading in teal and amber'),
    'misterio': ('dark mystery film',
                 'cold moonlight and fog, desaturated blue-grey palette with a single warm light source, long shadows'),
    'melancolia': ('drama film',
                   'soft overcast light, muted earth tones of ochre, slate and faded green, quiet heavy atmosphere'),
    'epico': ('mythic epic film',
              'high-contrast firelight and smoke, deep reds, burnished gold and black, heroic scale'),
    'sagrado': ('mythic film',
                'warm luminous golden light, soft haze, rich saturated colors of cloth, earth and water, reverent atmosphere'),
    'esperanca': ('drama film',
                  'dawn light breaking through darkness, warm rose and gold against deep blue, gentle mist'),
}
FAMILIA_TERROR = ('terror', 'misterio')
PADRAO_DO_GENERO = {'terror': 'terror', 'misterio': 'misterio', 'drama': 'melancolia', 'mito': 'sagrado'}
# Tons aceitos fora do último ato, por gênero. Terror: a estética de terror vai do começo ao clímax.
PERMITIDOS_ANTES_DO_FIM = {
    'terror': FAMILIA_TERROR,
    'misterio': ('misterio', 'terror', 'melancolia'),
}
MAX_TONS = 3


def _norm(t) -> str:
    import unicodedata
    t = unicodedata.normalize('NFKD', str(t or '')).encode('ascii', 'ignore').decode().lower().strip()
    return t.split()[0].strip('.,;|') if t else ''


def decidir(escaleta: dict, atos: int) -> dict:
    """Direção de arte do episódio a partir da escaleta, já conferida. Devolve
    {'genero', 'sentimento', 'tons': [tom do ato 1, ...], 'ajustes': [...]}."""
    pedido = (escaleta or {}).get('direcao_de_arte') or {}
    ajustes = []
    genero = _norm(pedido.get('genero'))
    if genero not in GENEROS:
        if pedido.get('genero'):
            ajustes.append(f'gênero "{pedido.get("genero")}" fora da lista: {GENERO_PADRAO}')
        genero = GENERO_PADRAO
    por_ato = {}
    for a in (escaleta or {}).get('atos') or []:
        try:
            por_ato[int(a.get('ato'))] = a.get('luz')
        except (TypeError, ValueError):
            continue
    tons, anterior = [], PADRAO_DO_GENERO[genero]
    for n in range(1, atos + 1):
        bruto = por_ato.get(n)
        tom = _norm(bruto)
        if tom not in TONS:
            if bruto:
                ajustes.append(f'ato {n}: tom "{bruto}" fora da lista, mantido "{anterior}"')
            tom = anterior
        permitidos = PERMITIDOS_ANTES_DO_FIM.get(genero)
        if permitidos and n < atos and tom not in permitidos:
            novo = anterior if anterior in permitidos else PADRAO_DO_GENERO[genero]
            ajustes.append(f'ato {n}: "{tom}" clareia uma história de {genero} antes do fim; mantido "{novo}"')
            tom = novo
        tons.append(tom)
        anterior = tom
    distintos = list(dict.fromkeys(tons))
    if len(distintos) > MAX_TONS:
        fora = distintos[MAX_TONS:]
        tons = [t if t not in fora else tons[i - 1] for i, t in enumerate(tons)]
        ajustes.append(f'mais de {MAX_TONS} tons no episódio: {", ".join(fora)} trocados pelo tom anterior')
    return {'genero': genero, 'sentimento': pedido.get('sentimento'), 'tons': tons, 'ajustes': ajustes}


def carimbar(blocos: list, direcao: dict) -> list:
    """Põe em cada bloco o tom do seu ato (campo `luz`), que é o que a imagem usa."""
    tons = direcao['tons']
    for b in blocos:
        ato = b.get('ato') or 1
        b['luz'] = tons[min(max(ato, 1), len(tons)) - 1]
    return blocos


def tom(bloco: dict) -> str:
    t = _norm((bloco or {}).get('luz'))
    return t if t in TONS else 'terror'


def tom_dominante(blocos: list) -> str:
    """O tom com mais blocos no episódio (empate: o que aparece primeiro). É o da miniatura."""
    contagem = {}
    for b in blocos:
        t = tom(b)
        contagem[t] = contagem.get(t, 0) + 1
    return max(contagem, key=contagem.get) if contagem else 'terror'
