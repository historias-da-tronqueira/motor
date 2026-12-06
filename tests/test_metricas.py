import sqlite3
from datetime import date

from tronqueira import metricas, youtube


def get_falso(url, p, tk):
    if url.endswith('/channels'):
        return {'items': [{'contentDetails': {'relatedPlaylists': {'uploads': 'UU1'}}, 'statistics': {'subscriberCount': '12'}}]}
    if url.endswith('/playlistItems'):
        return {'items': [{'contentDetails': {'videoId': 'L1'}}, {'contentDetails': {'videoId': 'S1'}}]}
    if url.endswith('/videos'):
        return {'items': [
            {'id': 'L1', 'snippet': {'title': 'Xangô', 'publishedAt': '2026-12-01T22:00:00Z'},
             'contentDetails': {'duration': 'PT8M5S'}, 'status': {'privacyStatus': 'public'}},
            {'id': 'S1', 'snippet': {'title': 'Corte', 'publishedAt': '2026-12-02T15:00:00Z'},
             'contentDetails': {'duration': 'PT62S'}, 'status': {'privacyStatus': 'public'}}]}
    if url == youtube.ANALYTICS:
        if p.get('dimensions') == 'day':      # o Analytics do canal tem dados até 2 dias antes da consulta
            from datetime import timedelta
            ultimo = date.fromisoformat(p['endDate']) - timedelta(days=2)
            return {'columnHeaders': [{'name': 'day'}, {'name': 'views'}],
                    'rows': [[(ultimo - timedelta(days=k)).isoformat(), 5] for k in range(3)]}
        if p.get('dimensions') == 'elapsedVideoTimeRatio':
            return {'columnHeaders': [{'name': 'elapsedVideoTimeRatio'}, {'name': 'audienceWatchRatio'}],
                    'rows': [[0.01, 0.95], [0.06, 0.62], [0.5, 0.3]]}
        nomes = p['metrics'].split(',')
        return {'columnHeaders': [{'name': n} for n in nomes], 'rows': [[10 + i for i in range(len(nomes))]]}
    raise AssertionError(url)


def test_marcos_so_saem_depois_do_atraso_e_uma_vez():
    con = sqlite3.connect(':memory:')
    assert metricas.coletar(con, 'tk', date(2026, 12, 3), get_falso) == []          # D+1 de L1 só em 04/12
    feitas = metricas.coletar(con, 'tk', date(2026, 12, 10), get_falso)
    assert ('L1', 'D+1') in feitas and ('L1', 'D+7') in feitas and ('S1', 'D+7') not in feitas
    assert metricas.coletar(con, 'tk', date(2026, 12, 10), get_falso) == []          # nunca reescreve
    import json
    d = json.loads(con.execute("SELECT dados FROM metricas_video WHERE video_id='L1' AND marco='D+1'").fetchone()[0])
    assert d['retencao_30s'] == 0.62 and 'videoThumbnailImpressionsClickRate' in d


def test_relatorio_tem_canal_e_videos(monkeypatch):
    monkeypatch.setattr(youtube, 'meu_canal', lambda tk: {'statistics': {'subscriberCount': '12'}})
    con = sqlite3.connect(':memory:')
    metricas.coletar(con, 'tk', date(2026, 12, 10), get_falso)
    md = metricas.relatorio_semanal(con, 'tk', date(2026, 12, 10), get_falso, gasto_centavos=2150)
    assert 'Horas em 365 dias' in md and 'Gasto de produção no mês | R$ 21,50 de R$ 160,00' in md and '| Xangô | Longo | D+1 |' in md
    assert 'estimativa total do Analytics' in md and 'Ganhos' in md
    assert '62%' in md


def test_duracao_iso():
    assert metricas._segundos('PT8M5S') == 485 and metricas._segundos('PT1H') == 3600 and metricas._segundos('P0D') == 0


def test_portoes_aguardam_sem_dados():
    con = sqlite3.connect(':memory:')
    metricas.preparar(con)
    assert 'aguardando' in metricas.portoes(con, 'tk', get_falso, date(2026, 12, 10), 0)[0]


def test_g1_avalia_depois_de_8_episodios():
    import json
    con = sqlite3.connect(':memory:')
    metricas.preparar(con)
    for i in range(8):
        con.execute('INSERT INTO videos_canal VALUES (?,?,?,?,0)', (f'V{i}', f'Ep {i}', f'2026-12-0{i + 1}T22:00:00Z', 480))
        con.execute("INSERT INTO metricas_video VALUES (?, 'D+7', 'x', ?)", (f'V{i}', json.dumps(
            {'averageViewPercentage': 30.0, 'retencao_30s': 0.7, 'videoThumbnailImpressions': 2000,
             'videoThumbnailImpressionsClickRate': 5.0})))
    linhas = metricas.portoes(con, 'tk', get_falso, date(2026, 12, 20), 0)
    assert '% assistida 30.0% ❌' in linhas[0] and 'CTR 5.0% ✅' in linhas[0] and 'corrigir' in linhas[0]
    assert 'aguardando' in linhas[1] and 'aguardando' in linhas[2]


def test_horas_365_usa_janela_inclusiva(monkeypatch):
    def canal(tk, get, inicio, fim):
        assert (fim - inicio).days + 1 == 365
        return {'estimatedMinutesWatched': 90}

    monkeypatch.setattr(metricas, 'canal', canal)
    assert metricas.horas_365(None, None, date(2026, 11, 28)) == 1.5


def test_gasto_do_mes_sai_do_livro_caixa_sem_o_livro():
    from scripts.metricas import gasto_producao
    from tronqueira import db
    con = db.conectar(':memory:')
    for op_id, quando in [('EP-0001:a', '2026-11-30T10:00:00'), ('EP-0012:a', '2026-12-02T10:00:00'),
                          ('LIVRO-01:a', '2026-12-02T10:00:00')]:
        con.execute("INSERT INTO operations (op_id, provider, status, estimate_cents, cost_cents, created_at, updated_at) "
                    "VALUES (?, 'x', 'ok', 300, 300, ?, ?)", (op_id, quando, quando))
    con.row_factory = None
    assert gasto_producao(con, date(2026, 12, 10)) == 300
    assert con.row_factory is None


def test_g1_com_metrica_ausente_aguarda_e_nao_passa():
    import json
    con = sqlite3.connect(':memory:')
    metricas.preparar(con)
    for i in range(8):
        con.execute('INSERT INTO videos_canal VALUES (?,?,?,?,0)', (f'V{i}', f'Ep {i}', f'2026-12-0{i + 1}T22:00:00Z', 480))
        con.execute("INSERT INTO metricas_video VALUES (?, 'D+7', 'x', ?)", (f'V{i}', json.dumps(
            {'averageViewPercentage': 40.0, 'retencao_30s': None, 'videoThumbnailImpressions': 10})))
    g1 = metricas.portoes(con, 'tk', get_falso, date(2026, 12, 20), 0)[0]
    assert 'aguardando dados de' in g1 and 'passa' not in g1


def test_fotografia_sem_linhas_fica_nula_e_marcada():
    def get(url, p, tk):
        if p.get('dimensions') == 'elapsedVideoTimeRatio':
            return {'columnHeaders': [], 'rows': []}
        return {'columnHeaders': [{'name': n} for n in p['metrics'].split(',')]}
    d = metricas.fotografia('tk', get, {'video_id': 'X', 'publicado_em': '2026-12-01T22:00:00Z',
                                         'short': 1, 'duracao_s': 60}, date(2026, 12, 2))
    assert d['sem_linhas'] is True and d['views'] is None


def test_g2_conta_so_longos(monkeypatch):
    import json
    monkeypatch.setattr(metricas, 'canal', lambda *a: {'estimatedMinutesWatched': 0})
    con = sqlite3.connect(':memory:')
    metricas.preparar(con)
    con.execute("INSERT INTO videos_canal VALUES ('S', 'Short viral', '2026-10-01T15:00:00Z', 60, 1)")
    con.execute("INSERT INTO videos_canal VALUES ('L', 'Longo', '2026-10-02T22:00:00Z', 480, 0)")
    con.execute("INSERT INTO metricas_video VALUES ('S', 'D+28', 'x', ?)", (json.dumps({'views': 50000}),))
    con.execute("INSERT INTO metricas_video VALUES ('L', 'D+28', 'x', ?)", (json.dumps({'views': 300}),))
    g2 = [l for l in metricas.portoes(con, 'tk', get_falso, date(2026, 12, 20), 0) if 'G2' in l][0]
    assert 'maior longo 300' in g2 and 'rever tema' in g2


def test_dia_do_analytics_e_o_do_pacifico():
    assert metricas.dia_analytics('2026-12-01T22:00:00Z') == date(2026, 12, 1)   # 19h Brasília, 14h Pacífico
    assert metricas.dia_analytics('2026-12-02T01:00:00Z') == date(2026, 12, 1)   # 22h Brasília: UTC já é dia 2
    assert metricas.dia_analytics('2026-12-02T09:00:00Z') == date(2026, 12, 2)   # 01h do Pacífico


def test_periodo_truncado_nao_congela_e_contrato_fica_gravado():
    import json
    pedidos = []

    def get(url, p, tk):
        pedidos.append(p)
        if url == youtube.ANALYTICS and p.get('dimensions') == 'day':
            return {'columnHeaders': [{'name': 'day'}, {'name': 'views'}], 'rows': [['2026-12-07', 3]]}
        return get_falso(url, p, tk)

    con = sqlite3.connect(':memory:')
    feitas = metricas.coletar(con, 'tk', date(2026, 12, 20), get)   # hoje distante, mas o Analytics só tem até 07/12
    assert ('L1', 'D+1') in feitas and ('L1', 'D+7') not in feitas          # D+7 de L1 vai até 08/12
    d = json.loads(con.execute("SELECT dados FROM metricas_video WHERE video_id='L1' AND marco='D+1'").fetchone()[0])
    assert d['contrato'] == {'versao': 'v2', 'fuso': 'America/Los_Angeles', 'inicio': '2026-12-01',
                             'fim': '2026-12-02', 'cobertura_ate': '2026-12-07'}
    assert d['no_ar'] == {'titulo': 'Xangô', 'duracao_s': 485}
    assert d['curva_retencao'] == [[0.01, 0.95], [0.06, 0.62], [0.5, 0.3]] and d['retencao_30s'] == 0.62
    assert any(p.get('startDate') == '2026-12-01' and p.get('endDate') == '2026-12-02' for p in pedidos)


def test_sem_dados_recentes_nao_congela_nada():
    def get(url, p, tk):
        if url == youtube.ANALYTICS and p.get('dimensions') == 'day':
            return {'columnHeaders': [{'name': 'day'}, {'name': 'views'}], 'rows': []}
        return get_falso(url, p, tk)
    assert metricas.coletar(sqlite3.connect(':memory:'), 'tk', date(2026, 12, 20), get) == []


def test_cobertura_indisponivel_volta_ao_atraso_fixo():
    def get(url, p, tk):
        if url == youtube.ANALYTICS and p.get('dimensions') == 'day':
            raise RuntimeError('HTTP 500')
        return get_falso(url, p, tk)
    feitas = metricas.coletar(sqlite3.connect(':memory:'), 'tk', date(2026, 12, 4), get)
    assert feitas == [('L1', 'D+1')]                                         # 04/12 - 2 = 02/12 = fim do D+1


def test_chave_do_short_vem_da_tag_e_fica_gravada():
    def get(url, p, tk):
        r = get_falso(url, p, tk)
        if url.endswith('/videos'):
            r['items'][1]['snippet']['tags'] = ['shorts', 'tronqueira-ep-0001-c2']
        return r
    con = sqlite3.connect(':memory:')
    metricas.coletar(con, 'tk', date(2026, 12, 10), get)
    assert con.execute('SELECT video_id, chave FROM shorts_chaves').fetchall() == [('S1', 'tronqueira-ep-0001-c2')]
