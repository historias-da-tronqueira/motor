"""Embalagem (etapa 10): portão do texto, capítulos, descrição e composição da thumbnail."""
from PIL import Image

from tronqueira import embalagem

BOA = {'titulo': 'Xangô e o raio que queimou o próprio palácio',
       'thumbnails': [{'familia': 'conflito', 'texto': ['Pagou', 'o preço'], 'cena': 'rei diante do fogo'},
                      {'familia': 'misterio', 'texto': ['Não chame'], 'cena': 'figura velada'},
                      {'familia': 'conflito', 'texto': ['E a sua', 'culpa?'], 'cena': 'dois homens'}],
       'capitulos': ['O pedido', 'O raio', 'O preço'], 'tags': ['xangô'] * 5}


def test_embalagem_boa_passa():
    assert embalagem.checar(BOA) == []


def test_quem_e_texto_longo_e_cena_proibida_reprovam():
    ruim = {**BOA, 'titulo': 'Quem é Xangô?',
            'thumbnails': [{'familia': 'conflito', 'texto': ['Ele chamou o raio', 'e pagou caro'], 'cena': 'rei com sangue'},
                           *BOA['thumbnails'][1:]]}
    erros = ' | '.join(embalagem.checar(ruim))
    assert 'Quem é' in erros and 'palavras' in erros and 'cena proibida' in erros


def test_pauta_com_menor_nao_usa_pombagira_nem_sensualidade():
    th = [{'familia': 'pombagira', 'texto': ['Olhar', 'sedutor'], 'cena': 'moça de vermelho'}] + BOA['thumbnails'][1:]
    erros = ' | '.join(embalagem.checar({**BOA, 'thumbnails': th}, protege_menor=True))
    assert 'família "pombagira"' in erros and 'sensualidade' in erros
    assert embalagem.checar({**BOA, 'thumbnails': th}) == []          # sem menor, a família é permitida


def test_capitulos_no_inicio_de_cada_ato_e_descricao_completa():
    rot = {'blocos': [{'ato': 1}, {'ato': 1}, {'ato': 2}, {'ato': 3}], 'descricao_fontes': 'Fontes: X',
           'aviso_descricao': 'Se você precisa de apoio, ligue 188 (CVV).'}
    tl = {'total_s': 300, 'cenas': [{'inicio': 0}, {'inicio': 30}, {'inicio': 75.4}, {'inicio': 200}]}
    caps = embalagem.capitulos(rot, tl, ['O pedido', 'O raio', 'O preço'])
    assert caps == [(0.0, 'O pedido'), (75.4, 'O raio'), (200, 'O preço')]
    d = embalagem.descricao({'gancho_descricao': 'Ele chamou o raio.', 'resumo': 'R.', 'hashtags': ['#xango']}, rot, caps)
    assert '00:00 O pedido\n01:15 O raio\n03:20 O preço' in d
    assert d.index('188') < d.index('Fontes') and 'inteligência artificial' not in d and d.rstrip().endswith('#xango')
    assert d.index('Fontes') < d.index('clubedeautores.com.br/livro/historias-da-tronqueira') < d.index('Sons e trilha')
    d2 = embalagem.descricao({'gancho_descricao': 'G.', 'resumo': 'R.'}, rot, caps, 'Lenda popular')
    assert 'lenda popular' in d2 and d2.index('lenda popular') < d2.index('Capítulos')
    tl_curto = {'total_s': 25, 'cenas': [{'inicio': 0}, {'inicio': 5}, {'inicio': 9}, {'inicio': 20}]}
    assert embalagem.capitulos(rot, tl_curto, ['a', 'b', 'c']) == []   # capítulo com menos de 10 s: sem capítulos


def test_thumbnail_1280x720_jpg_pequena(tmp_path):
    fundo = tmp_path / 'f.png'
    Image.new('RGB', (1920, 1080), (60, 50, 40)).save(fundo)
    out = embalagem.compor_thumbnail(fundo, ['Pagou', 'o preço'], '#C9A227', tmp_path / 't.jpg')
    im = Image.open(out)
    assert im.size == (1280, 720) and im.format == 'JPEG' and out.stat().st_size < 2_000_000


def test_saudacao_ritual_nao_vira_texto_de_thumbnail():
    th = BOA['thumbnails'][:2] + [{'familia': 'conflito', 'texto': ['Kaô', 'Kabecilê'], 'cena': 'rei no alto'}]
    assert any('saudação ritual' in e for e in embalagem.checar({**BOA, 'thumbnails': th}))


def test_fica_com_as_thumbnails_boas():
    from tronqueira import embalagem
    boa = {'texto': ['ELA VOLTOU', 'DE NOITE'], 'cena': 'rua', 'familia': 'x'}
    ruim = {'texto': ['uma frase longa demais aqui', 'e mais'], 'cena': 'rua', 'familia': 'x'}
    emb = {'titulo': 'A passageira', 'thumbnails': [boa, ruim, boa], 'capitulos': [1, 2, 3], 'tags': ['a']}
    r = embalagem.pedir(None, 'EP-X', {'blocos': [{'narracao': 'n'}]}, {}, chamar=None) if False else None
    import json
    respostas = iter([emb, emb, {'problemas': []}])
    orig = embalagem._chamar
    embalagem._chamar = lambda *a, **k: next(respostas)
    try:
        r = embalagem.pedir(None, 'EP-X', {'blocos': [{'narracao': 'n'}]}, {})
    finally:
        embalagem._chamar = orig
    assert r['ok'] and len(r['embalagem']['thumbnails']) == 2 and r['avisos']


def _com_respostas(*respostas):
    it = iter(respostas)
    orig = embalagem._chamar
    embalagem._chamar = lambda *a, **k: next(it)
    return orig


def test_promessa_que_o_roteiro_nao_cumpre_reprova_o_titulo():
    orig = _com_respostas(BOA, {'problemas': [{'campo': 'titulo', 'o_que': 'promete a morte de Ogum, que não acontece'}]},
                          BOA, {'problemas': [{'campo': 'titulo', 'o_que': 'idem'}]})
    try:
        r = embalagem.pedir(None, 'EP-X', {'blocos': [{'narracao': 'n'}]}, {})
    finally:
        embalagem._chamar = orig
    assert not r['ok'] and r['erros'] == ['promessa no título: idem']


def test_promessa_numa_thumbnail_descarta_so_ela():
    p = {'problemas': [{'campo': 'thumbnail 2', 'o_que': 'mostra uma cena que não existe'}]}
    orig = _com_respostas(BOA, p, BOA, p, {'problemas': []})
    try:
        r = embalagem.pedir(None, 'EP-X', {'blocos': [{'narracao': 'n'}]}, {})
    finally:
        embalagem._chamar = orig
    assert r['ok'] and r['embalagem']['thumbnails'] == [BOA['thumbnails'][0], BOA['thumbnails'][2]]


def test_conferencia_sem_resposta_valida_nao_aprova():
    orig = _com_respostas(BOA, None, {'x': 1}, BOA, None, None)
    try:
        r = embalagem.pedir(None, 'EP-X', {'blocos': [{'narracao': 'n'}]}, {})
    finally:
        embalagem._chamar = orig
    assert not r['ok'] and 'resposta válida' in r['erros'][0]


def test_texto_longo_nas_tres_thumbnails_e_encurtado_numa_chamada_curta():
    # EP-0013 (04/12/2026): 5 e 6 palavras nas três thumbnails, nas duas tentativas; o episódio parou já renderizado.
    longa = {'texto': ['ELE NÃO SABIA', 'O QUE PEDIU'], 'cena': 'rua', 'familia': 'x'}
    emb = {'titulo': 'A passageira', 'thumbnails': [longa, longa, longa], 'capitulos': [1, 2, 3], 'tags': ['a']}
    curtos = {'textos': {'1': ['PAGOU', 'O PREÇO'], '2': ['NÃO PEÇA'], '3': ['ERA TARDE', 'DEMAIS']}}
    orig = _com_respostas(emb, emb, curtos, {'problemas': []})
    try:
        r = embalagem.pedir(None, 'EP-X', {'blocos': [{'narracao': 'n'}]}, {})
    finally:
        embalagem._chamar = orig
    assert r['ok'], r
    assert [th['texto'] for th in r['embalagem']['thumbnails']] == [['PAGOU', 'O PREÇO'], ['NÃO PEÇA'], ['ERA TARDE', 'DEMAIS']]
    assert all(th['cena'] == 'rua' for th in r['embalagem']['thumbnails'])


def test_encurtar_que_ainda_erra_continua_reprovando():
    longa = {'texto': ['ELE NÃO SABIA MESMO O QUE PEDIU'], 'cena': 'rua', 'familia': 'x'}
    emb = {'titulo': 'A passageira', 'thumbnails': [longa, longa, longa], 'capitulos': [1, 2, 3], 'tags': ['a']}
    orig = _com_respostas(emb, emb, {'textos': {'1': ['AINDA COM CINCO PALAVRAS AQUI']}})
    try:
        r = embalagem.pedir(None, 'EP-X', {'blocos': [{'narracao': 'n'}]}, {})
    finally:
        embalagem._chamar = orig
    assert not r['ok']


def test_erro_de_saudacao_nao_chama_o_encurtar():
    ruim = {'texto': ['LAROYÊ', 'EXU'], 'cena': 'rua', 'familia': 'x'}
    emb = {'titulo': 'A passageira', 'thumbnails': [ruim, ruim, ruim], 'capitulos': [1, 2, 3], 'tags': ['a']}
    orig = _com_respostas(emb, emb)          # uma terceira chamada esgotaria o iterador (StopIteration)
    try:
        r = embalagem.pedir(None, 'EP-X', {'blocos': [{'narracao': 'n'}]}, {})
    finally:
        embalagem._chamar = orig
    assert not r['ok']


def test_conserta_capitulo_que_falta_e_troca_titulo_reprovado():
    emb = {'titulo': 'Quem é Exu', 'titulos_alternativos': ['Quem foi Exu', 'O chapéu que separou dois amigos'],
           'capitulos': ['A estrada']}
    novo, erros = embalagem.consertar(emb, ['são 3 capítulos, um por ato', 'título "Quem é...": fracassa',
                                            'thumbnail 1: cena proibida ("sangue")'])
    assert novo['capitulos'] == ['A estrada', 'Parte 2', 'Parte 3']
    assert novo['titulo'] == 'O chapéu que separou dois amigos'
    assert erros == ['thumbnail 1: cena proibida ("sangue")']


def test_embalagem_reprovada_nao_relê_a_mesma_resposta_e_troca_o_titulo():
    """EP-0020: duas linhas compridas e um título que promete demais (25/12/2026)."""
    import sqlite3
    con = sqlite3.connect(':memory:')
    con.execute('CREATE TABLE episode_events (episode_id, to_state, reason)')
    assert embalagem._rodada(con, 'EP-0020') == ''
    con.execute("INSERT INTO episode_events VALUES ('EP-0020','FALHA','embalagem (texto): x')")
    assert embalagem._rodada(con, 'EP-0020') == 'r1:'
    assert embalagem.aparar_texto(['Siga o cego', 'ou se perca']) == ['Siga o cego']
    assert embalagem.aparar_texto(['uma frase longa demais aqui']) == ['uma frase longa demais aqui']

    ruim = {'texto': ['Siga o cego', 'ou se perca'], 'cena': 'rua', 'familia': 'x'}
    emb = {'titulo': 'O preço do caminho', 'titulos_alternativos': ['O cego que guiou a serra'],
           'thumbnails': [ruim] * 3, 'capitulos': [1, 2, 3], 'tags': ['a']}
    ids, promessa = [], {'problemas': [{'campo': 'titulo', 'o_que': 'o preço'}]}

    def responde(c, op_id, *a, **k):
        ids.append(op_id)
        if ':promessa:' in op_id:
            return {'problemas': []} if 'alt1' in op_id else promessa
        return None if 'encurtar' in op_id else emb
    orig, embalagem._chamar = embalagem._chamar, responde
    try:
        r = embalagem.pedir(con, 'EP-0020', {'blocos': [{'narracao': 'n'}]}, {})
    finally:
        embalagem._chamar = orig
    assert r['ok'] and r['embalagem']['titulo'] == 'O cego que guiou a serra'
    assert [t['texto'] for t in r['embalagem']['thumbnails']] == [['Siga o cego']] * 3
    assert ids[0] == 'EP-0020:embalagem:r1:t1' and len(ids) == len(set(ids))
