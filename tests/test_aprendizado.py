import json
import random
import sqlite3

from tronqueira import aprendizado as A
from tronqueira import experimentos as X
from tronqueira.roteiro import ABERTURAS


def _banco():
    con = sqlite3.connect(':memory:')
    con.executescript('CREATE TABLE metricas_video (video_id TEXT, marco TEXT, coletado_em TEXT, dados TEXT);'
                      'CREATE TABLE topics (pauta_id TEXT, abertura TEXT);'
                      'CREATE TABLE episodes (episode_id TEXT, pauta_id TEXT, abertura TEXT, state TEXT);')
    A.preparar(con)
    return con


def _longo(con, vid, abertura, ret, views=100, linha='Itãs e voduns'):
    A.salvar(con, {'video_id': vid, 'episodio': 'EP-' + vid, 'formato': 'longo', 'abertura': abertura, 'linha': linha})
    con.execute('INSERT INTO metricas_video VALUES (?,?,?,?)',
                (vid, 'D+7', 'x', json.dumps({'retencao_30s': ret, 'views': views})))


def test_forma_do_titulo_e_horario():
    f = A.forma_do_titulo('Zé Pelintra apostou 3 vezes? #shorts', 'Zé Pelintra')
    assert f == {'titulo_chars': 28, 'titulo_pergunta': 1, 'titulo_numero': 1, 'titulo_nome_entidade': 1}
    assert A.quando('2026-11-27T22:00:00Z') == {'dia_semana': 4, 'hora': 19}   # sexta, 19h em Brasília


def test_posicao_do_corte():
    assert A.posicao_do_corte(['3', '7'], 27) == round(2 / 27, 3)
    assert A.posicao_do_corte(['19', '23'], 27) > 0.6
    assert A.posicao_do_corte(None, 27) is None


def test_thompson_prefere_o_braco_melhor_mas_ainda_explora():
    bracos = {'bom': [0.7, 0.72, 0.68, 0.71], 'ruim': [0.4, 0.42, 0.38, 0.41], 'novo': []}
    rng = random.Random(1)
    escolhas = [A.thompson(bracos, rng, prior_media=0.55) for _ in range(2000)]
    assert escolhas.count('bom') > escolhas.count('ruim')
    assert escolhas.count('novo') > 0          # braço sem dado ainda é sorteado


def test_prob_melhor_soma_um():
    p = A.prob_melhor({'a': [1, 2, 3], 'b': [2, 3, 4]}, prior_media=2.5)
    assert abs(sum(p.values()) - 1) < 1e-9 and p['b'] > p['a']


def test_escolher_explora_ate_ter_amostra_e_depois_usa_thompson():
    con = _banco()
    _longo(con, 'v1', 'Pergunta', 0.70)
    d = A.escolher(con, 'abertura', ['Pergunta', 'Voz de personagem'], 'retencao_30s', 'EP-0010')
    assert d['escolha'] is None and d['motivo'] == 'explorando'
    for i, (ab, r) in enumerate([('Pergunta', 0.72), ('Voz de personagem', 0.40), ('Voz de personagem', 0.42)]):
        _longo(con, f'w{i}', ab, r)
    d = A.escolher(con, 'abertura', ['Pergunta', 'Voz de personagem'], 'retencao_30s', 'EP-0010')
    assert d['motivo'] == 'thompson' and d['escolha'] in ('Pergunta', 'Voz de personagem')
    assert d['p_melhor']['Pergunta'] > 0.9
    # reproduzível pela semente
    assert d['escolha'] == A.escolher(con, 'abertura', ['Pergunta', 'Voz de personagem'], 'retencao_30s', 'EP-0010')['escolha']


def test_abertura_do_teste_cai_na_exploracao_sem_dados():
    con = _banco()
    assert X.abertura_do_teste(con, 'Pergunta', list(ABERTURAS), 'EP-0010') == 'Pergunta'


def test_importar_liga_o_post_ao_corte_pelo_titulo():
    con = _banco()
    A.salvar(con, {'video_id': 's1', 'episodio': 'EP-0001', 'formato': 'short', 'corte': 2,
                   'titulo': 'Bêbado, Ogum contou o segredo. As rivais gritaram o proibido #shorts'})
    n = A.importar(con, [{'plataforma': 'instagram', 'post_id': '99', 'publicado_em': '2026-11-28T15:31:00',
                          'texto': 'Bêbado, Ogum contou o segredo. As rivais gritaram o proibido\nA história completa...',
                          'formato': 'reel', 'views': 120, 'curtidas': 9}], '2026-12-05')
    assert n == 1
    r = con.execute('SELECT episodio, corte, dados FROM metricas_redes').fetchone()
    assert r[0] == 'EP-0001' and r[1] == 2 and json.loads(r[2])['views'] == 120
    linhas = A.dataset_redes(con)
    assert linhas[0]['idade'] == 7 and linhas[0]['views'] == 120


def test_resumo_e_regressao_nao_quebram():
    con = _banco()
    assert A.resumo(con)[0].startswith('- Base: 0 longos')
    for i in range(32):
        _longo(con, f'r{i}', list(ABERTURAS)[i % 4], 0.5 + (i % 4) * 0.05, views=100 + 40 * (i % 4))
    L = A.resumo(con)
    assert any('abertura' in l for l in L) and any(l.startswith('- Regressão (log views') for l in L)


def test_ridge_recupera_coeficientes():
    X_ = [[1.0, float(i % 2)] for i in range(40)]
    y = [2.0 + 3.0 * x[1] for x in X_]
    b = A._ridge(X_, y, 0.0)
    assert abs(b[0] - 2.0) < 1e-6 and abs(b[1] - 3.0) < 1e-6


def test_idade_nas_redes_conta_o_dia_de_brasilia():
    assert str(A.dia_brasilia('2026-12-02T01:00:00Z')) == '2026-12-01'     # 22h de Brasília do dia 1
    assert str(A.dia_brasilia('2026-12-02T01:00:00-03:00')) == '2026-12-02'
    assert str(A.dia_brasilia('2026-11-28T15:31:00')) == '2026-11-28'       # sem fuso: já é horário local
    assert str(A.dia_brasilia('2026-11-28')) == '2026-11-28'


def test_dataset_usa_o_titulo_que_estava_no_ar_na_fotografia():
    con = _banco()
    A.salvar(con, {'video_id': 'v1', 'episodio': 'EP-0001', 'formato': 'longo', 'entidade': 'Ogum',
                   'titulo': 'Por que Ogum abandonou a cidade?', **A.forma_do_titulo('Por que Ogum abandonou a cidade?', 'Ogum')})
    con.execute('INSERT INTO metricas_video VALUES (?,?,?,?)', ('v1', 'D+7', 'x', json.dumps(
        {'views': 10, 'no_ar': {'titulo': 'A guerra de Ogum'}})))
    d = A.dataset(con)[0]
    assert d['titulo'] == 'A guerra de Ogum' and d['titulo_atual'] == 'Por que Ogum abandonou a cidade?'
    assert d['titulo_pergunta'] == 0 and d['titulo_nome_entidade'] == 1


def test_post_que_casa_com_dois_cortes_fica_sem_identificacao():
    cortes = {A._norm('Ogum e a guerra'): ('EP-0001', 1), A._norm('Ogum e a guerra perdida'): ('EP-0005', 2)}
    assert A._identificar('Ogum e a guerra perdida\nA história completa', cortes) == (None, None)
    assert A._identificar('Ogum e a guerra\nA história completa', cortes) == (None, None)   # prefixo dos dois
    cortes = {A._norm('Iansã e o búfalo'): ('EP-0002', 1)}
    assert A._identificar('Iansã e o búfalo\n...', cortes) == ('EP-0002', 1)


def test_gancho_aprende_pela_fracao_assistida_mesmo_sem_retencao_aos_30s():
    """21/12/2026: o YouTube não devolve a curva de retenção em longo com poucas views; o T3 usa a % assistida."""
    con = _banco()
    for i, (ab, pct) in enumerate([('Pergunta', 30.0), ('Pergunta', 32.0),
                                   ('Voz de personagem', 70.0), ('Voz de personagem', 72.0)]):
        A.salvar(con, {'video_id': f'v{i}', 'episodio': f'EP-{i}', 'formato': 'longo', 'abertura': ab})
        con.execute('INSERT INTO metricas_video VALUES (?,?,?,?)',
                    (f'v{i}', 'D+7', 'x', json.dumps({'averageViewPercentage': pct, 'retencao_30s': None})))
    d = A.escolher(con, 'abertura', ['Pergunta', 'Voz de personagem'], A.fracao_assistida, 'EP-0010')
    assert d['motivo'] == 'thompson' and d['p_melhor']['Voz de personagem'] > 0.9
