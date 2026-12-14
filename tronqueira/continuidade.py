"""Cenógrafo e continuísta: cenários fixos do episódio e estado visível de cena a cena (pedido do titular, 05/12/2026).

Cada imagem é desenhada sozinha. Sem uma bíblia de cenários, o mesmo barracão mudava de paredes e de luz de um bloco
para o outro, e a noite virava dia sem motivo. Agora:
- cenógrafo: a escaleta lista os cenários do episódio (até 8), cada um com uma descrição visual fixa e, se for o caso,
  lugar e época; cada bloco aponta o cenário (tela.cenario) em vez de descrevê-lo de novo, e o prompt recebe sempre a
  mesma descrição;
- continuísta: cada bloco diz a hora do dia (tela.hora) e, quando houver, o estado visível que precisa continuar
  (tela.continuidade: "roupa molhada", "vela acesa na mão", "curativo na testa"). O código confere:
    C1 cenário que não está na lista;
    C2 personagem na cena que não está no elenco;
    C3 hora que muda entre blocos seguidos no mesmo cenário sem tela.passagem_de_tempo = true.
Roteiro sem lista de cenários (os antigos) não passa por nenhuma dessas regras.
"""
HORAS = ('madrugada', 'amanhecer', 'dia', 'entardecer', 'noite')
MAX_CENARIOS = 8


def cenarios(escaleta: dict) -> dict:
    saida = {}
    for c in ((escaleta or {}).get('cenarios') or [])[:MAX_CENARIOS]:
        if isinstance(c, dict) and str(c.get('id') or '').strip() and (c.get('descricao') or '').strip():
            saida[str(c['id']).strip()] = {'descricao': c['descricao'].strip()[:300],
                                           'epoca': (c.get('epoca') or '').strip()[:120]}
    return saida


def aparencias(escaleta: dict) -> dict:
    """{chave do nome: "Nome: aparência"} dos personagens da escaleta (13/12/2026: a aparência não chegava à imagem)."""
    from .elenco import chave
    saida = {}
    for p in ((escaleta or {}).get('personagens') or []):
        if isinstance(p, dict) and (p.get('nome') or '').strip() and (p.get('aparencia') or '').strip():
            saida[chave(p['nome'])] = f"{p['nome'].strip()}: {p['aparencia'].strip().rstrip('.')[:300]}"
    return saida


def carimbar(blocos: list, escaleta: dict) -> list:
    """Põe em cada bloco a descrição fixa do seu cenário (e a época dele, se o bloco não trouxer outra) e a aparência
    fixa de cada personagem que aparece na imagem (tela.personagens), igual em todas as cenas."""
    from .elenco import chave
    lista = cenarios(escaleta)
    rostos = aparencias(escaleta)
    for b in blocos:
        tela = b.get('tela') or {}
        quem = [rostos[chave(n)] for n in (tela.get('personagens') or []) if isinstance(n, str) and chave(n) in rostos]
        if quem:
            tela['personagens_descricao'] = quem[:3]
        c = lista.get(str(tela.get('cenario') or '').strip())
        if c:
            tela['cenario_descricao'] = c['descricao']
            if c['epoca'] and not tela.get('epoca'):
                tela['epoca'] = c['epoca']
    return blocos


def conferir(escaleta: dict, blocos: list) -> list:
    lista = cenarios(escaleta)
    if not lista:
        return []
    from .elenco import chave, elenco
    nomes = {p['chave'] for p in elenco({'escaleta': escaleta})}
    erros, anterior = [], None
    for b in blocos:
        tela = b.get('tela') or {}
        if tela.get('continua'):
            anterior = (anterior[0], anterior[1]) if anterior else None
            continue
        cid = str(tela.get('cenario') or '').strip()
        if cid not in lista:
            erros.append({'bloco': b.get('ordem'), 'regra': 'C1',
                          'msg': f'cenário "{cid}" não está na lista da escaleta ({", ".join(lista)}): aponte um deles'})
        for n in tela.get('personagens') or []:
            if nomes and isinstance(n, str) and chave(n) not in nomes:
                erros.append({'bloco': b.get('ordem'), 'regra': 'C2',
                              'msg': f'"{n}" não está no elenco da escaleta: use o nome da lista ou tire da cena'})
        hora = str(tela.get('hora') or '').strip().lower()
        if anterior and anterior[0] == cid and anterior[1] and hora and hora != anterior[1] \
                and tela.get('passagem_de_tempo') is not True:
            erros.append({'bloco': b.get('ordem'), 'regra': 'C3',
                          'msg': f'no mesmo cenário, a hora passou de "{anterior[1]}" para "{hora}" sem passagem de tempo: '
                                 'mantenha a hora ou marque "passagem_de_tempo": true e deixe a passagem clara na narração'})
        anterior = (cid, hora)
    return erros


PASSAGEM_NA_NARRACAO = ('amanhec', 'anoitec', 'entardec', 'madrugada', 'de manhã', 'pela manhã', 'ao meio-dia',
                        'o sol nasc', 'o sol se p', 'horas depois', 'no dia seguinte', 'naquela noite', 'à noite',
                        'de noite', 'escureceu', 'clareou', 'dias depois', 'semanas depois', 'anos depois')


def corrigir_hora(escaleta: dict, blocos: list) -> list:
    """Conserta sozinho o C3, que é só de imagem (11/12/2026: o EP-0015 parou com 3 erros de C3 e nada mais, depois de
    duas produções e três dias sem longo). Se a narração do bloco fala da passagem do tempo, marca
    passagem_de_tempo; senão, a cena continua na hora do bloco anterior. Devolve a lista de avisos."""
    if not cenarios(escaleta):
        return []
    avisos, anterior = [], None
    for b in blocos:
        tela = b.get('tela') or {}
        if tela.get('continua'):
            continue
        cid = str(tela.get('cenario') or '').strip()
        hora = str(tela.get('hora') or '').strip().lower()
        if anterior and anterior[0] == cid and anterior[1] and hora and hora != anterior[1] \
                and tela.get('passagem_de_tempo') is not True:
            narr = (b.get('narracao') or '').lower()
            if any(p in narr for p in PASSAGEM_NA_NARRACAO):
                tela['passagem_de_tempo'] = True
                avisos.append(f"bloco {b.get('ordem')}: passagem de tempo marcada ({anterior[1]} → {hora})")
            else:
                tela['hora'] = anterior[1]
                avisos.append(f"bloco {b.get('ordem')}: hora mantida em {anterior[1]} (vinha {hora})")
                hora = anterior[1]
        anterior = (cid, hora)
    return avisos
