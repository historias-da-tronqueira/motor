import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import alarme_shorts as al  # noqa: E402


def serie(*views):
    return [{'id': f'v{i}', 'quando': f'2026-12-{1 + i // 2:02d}T15:00:00Z', 'titulo': f't{i}', 'views': v}
            for i, v in enumerate(views)]


def test_poucos_shorts_nao_avaliam():
    assert al.avaliar(serie(*[100] * 25)) is None


def test_avisa_na_queda_e_nao_na_oscilacao():
    assert al.avaliar(serie(*[100] * 20, *[10] * 6))['avisar']
    assert not al.avaliar(serie(*[100] * 20, *[55] * 6))['avisar']


def test_queda_longa_nao_se_fecha_sozinha():
    r = al.avaliar(serie(*[100] * 20, *[10] * 36))
    assert r['referencia'] == 100 and r['avisar']


def test_fotografia_sem_dado_nao_vira_zero():
    con = sqlite3.connect(':memory:')
    con.execute('CREATE TABLE videos_canal (video_id, titulo, publicado_em, duracao_s, short)')
    con.execute('CREATE TABLE metricas_video (video_id, marco, coletado_em, dados)')
    for vid, short, dados in (('a', 1, {'views': 5}), ('b', 1, {'views': None, 'sem_linhas': True}), ('c', 0, {'views': 9})):
        con.execute('INSERT INTO videos_canal VALUES (?,?,?,?,?)', (vid, vid, '2026-12-01T15:00:00Z', 60, short))
        con.execute("INSERT INTO metricas_video VALUES (?,'D+1','',?)", (vid, json.dumps(dados)))
    assert [x['id'] for x in al.shorts_medidos(con)] == ['a']


def test_origens_em_fatia_e_periodo():
    pedido = {}

    def get(url, params, tk):
        pedido.update(params)
        return {'rows': [['SHORTS', 75], ['SUBSCRIBER', 25]]}
    assert al.origens('tk', serie(1, 2, 3), get) == {'SHORTS': 0.75, 'SUBSCRIBER': 0.25}
    assert pedido['startDate'] == '2026-12-01' and pedido['endDate'] == '2026-12-03'
    assert pedido['filters'] == 'video==v0,v1,v2'


def test_issue_abre_uma_vez_e_fecha_na_volta(monkeypatch):
    monkeypatch.setenv('TRONQUEIRA_REPO_DADOS', 'dono/repo')
    chamadas = []

    def gh(abertas):
        def f(*args):
            chamadas.append(args)
            return json.dumps(abertas) if 'state=open' in args[0] else ''
        return f
    aberta = [{'title': al.TITULO, 'number': 7}]
    assert al.issue(True, 'x', gh([])) == 'aberta'
    assert al.issue(True, 'x', gh(aberta)) is None
    assert al.issue(False, 'x', gh(aberta)) == 'fechada'
    assert any('state=closed' in c for c in chamadas)
