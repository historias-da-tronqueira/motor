import json

from tronqueira import aprendizado, db, montagem, portao_fontes


def _rot():
    funcoes = ['gancho', 'ritual', 'apresentacao', 'conflito', 'conflito', 'virada', 'conflito', 'climax',
               'desfecho', 'desfecho', 'fechamento']
    blocos = [{'ordem': i + 1, 'funcao': f, 'tela': {}, 'fontes': ['CLM-1']} for i, f in enumerate(funcoes)]
    blocos[2]['tela']['legenda'] = 'Oyó, século XVIII'
    return {'blocos': blocos}


def test_cartoes_espacados_fora_de_gancho_ritual_fechamento_e_legenda():
    rot = _rot()
    rotulos = iter(['Fonte: A', 'Fonte: B', 'Fonte: C', 'Fonte: D', 'Fonte: E', 'Fonte: F', 'Fonte: G', 'Fonte: H'])
    n = montagem.marcar_cartoes(rot, lambda ids: next(rotulos), maximo=3, distancia=4)
    com = [b['ordem'] for b in rot['blocos'] if b['tela'].get('cartao_fonte')]
    assert n == len(com) == 2
    assert com == [4, 8]
    assert all(b - a >= 4 for a, b in zip(com, com[1:]))


def test_mesma_fonte_nao_repete():
    rot = _rot()
    assert montagem.marcar_cartoes(rot, lambda ids: 'Fonte: Verger', maximo=3, distancia=2) == 1


def test_sem_rotulo_nao_ha_cartao_e_remarcar_limpa():
    rot = _rot()
    montagem.marcar_cartoes(rot, lambda ids: 'Fonte: Verger')
    assert montagem.marcar_cartoes(rot, lambda ids: None) == 0
    assert not any(b['tela'].get('cartao_fonte') for b in rot['blocos'])


def test_fonte_curta_ignora_fonte_sem_autor():
    import sqlite3
    con = sqlite3.connect(':memory:')
    con.row_factory = sqlite3.Row
    con.executescript('''CREATE TABLE IF NOT EXISTS claims (claim_id TEXT, span_ids TEXT);
                         CREATE TABLE IF NOT EXISTS evidence_spans (span_id TEXT, source_id TEXT);
                         CREATE TABLE IF NOT EXISTS sources (source_id TEXT, title TEXT, author TEXT);''')
    con.execute("INSERT INTO claims (claim_id, span_ids) VALUES ('C1', ?)", (json.dumps(['S1', 'S2']),))
    con.execute("INSERT INTO evidence_spans (span_id, source_id) VALUES ('S1','F1'), ('S2','F2')")
    con.execute("INSERT INTO sources (source_id, title, author) VALUES ('F1','Iansã e o manto',''), "
                "('F2','Orixás','Pierre Verger')")
    assert portao_fontes.fonte_curta(con, ['C1']) == 'Fonte: Pierre Verger, Orixás'
    con.execute("UPDATE sources SET author = 'sem autor indicado' WHERE source_id = 'F2'")
    assert portao_fontes.fonte_curta(con, ['C1']) is None


def test_formato_visual_pela_data():
    assert aprendizado.formato_visual('2026-11-27T22:00:00Z') == 'base'
    assert aprendizado.formato_visual('2026-12-04T22:00:00Z') == 'cartao_fonte'
