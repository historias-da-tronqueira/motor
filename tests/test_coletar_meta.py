"""Coleta das redes direto na Meta, sem sessão do Claude. HTTP falso."""
import importlib.util
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('coletar_meta', RAIZ / 'scripts' / 'coletar_meta.py')
cm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cm)
AGORA = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)
CFG = {'META_PAGE_TOKEN': 'segredo', 'META_PAGE_ID': '99', 'META_IG_ID': '77'}


class R:
    def __init__(self, corpo, codigo=200):
        self.corpo, self.status_code, self.text = corpo, codigo, ''

    def json(self):
        return self.corpo


class Http:
    def __init__(self, recusa=()):
        self.recusa = recusa

    def get(self, url, params=None, timeout=0):
        if 'connectors.windsor.ai' in url:
            return R({'data': [{'media_id': 'm1', 'timestamp': '2026-12-20T15:00:00+0000', 'media_caption': 'O rei',
                                'media_views': 99, 'media_reel_avg_watch_time': 12000,
                                'post_id': '99_123', 'post_impressions': 300}]})
        if url.endswith('/77/media'):
            return R({'data': [
                {'id': 'm1', 'caption': 'O rei chamou o raio. A história', 'media_product_type': 'REELS',
                 'timestamp': '2026-12-20T15:00:00+0000', 'like_count': 5, 'comments_count': 0},
                {'id': 'm2', 'media_product_type': 'FEED', 'timestamp': '2026-12-19T15:00:00+0000'},
                {'id': 'm3', 'media_product_type': 'REELS', 'timestamp': '2026-10-01T15:00:00+0000'}]})
        if url.endswith('/99/video_reels'):
            return R({'data': [{'id': 'v1', 'post_id': '123', 'description': 'Texto do Reel',
                                'created_time': '2026-12-20T15:00:00+0000'}]})
        nomes = params['metric'].split(',')
        if set(nomes) & set(self.recusa):
            return R({'error': {'message': 'sem permissão'}}, 400)
        return R({'data': [{'name': n, 'values': [{'value': 18000 if 'avg' in n else 40}]} for n in nomes]})


def _linhas(con):
    return {r[0]: json.loads(r[1]) for r in con.execute('SELECT post_id, dados FROM metricas_redes')}


def test_grava_as_duas_redes_com_o_id_da_serie_antiga():
    con = sqlite3.connect(':memory:')
    rel = cm.coletar(con, CFG, Http(), AGORA)
    d = _linhas(con)
    assert set(d) == {'m1', '99_123'} and rel['recusas'] == []
    assert d['m1'] == {'views': 40, 'alcance': 40, 'curtidas': 5, 'comentarios': 0, 'compartilhamentos': 40,
                       'salvamentos': 40, 'tempo_medio_s': 18.0}


def test_metrica_recusada_fica_de_fora_e_nao_vira_zero():
    con = sqlite3.connect(':memory:')
    rel = cm.coletar(con, CFG, Http(recusa=('saved',)), AGORA)
    assert 'salvamentos' not in _linhas(con)['m1'] and _linhas(con)['m1']['views'] == 40
    assert len(rel['recusas']) == 1 and 'segredo' not in str(rel)


def test_sem_permissao_de_metricas_nao_grava_so_curtidas_e_usa_a_reserva():
    """21/12/2026: o token publica, mas a Meta recusa todas as métricas (#10 e #200)."""
    http = Http(recusa=tuple(cm.IG_METRICAS) + tuple(cm.FB_METRICAS))
    con = sqlite3.connect(':memory:')
    assert cm.coletar(con, CFG, http, AGORA)['instagram'] == {'posts': 0, 'via': 'nenhuma'} and _linhas(con) == {}
    rel = cm.coletar(con, CFG, http, AGORA, chave_windsor='k')
    assert rel['instagram']['via'] == rel['facebook']['via'] == 'windsor'
    assert _linhas(con)['m1'] == {'views': 99, 'tempo_medio_s': 12.0} and _linhas(con)['99_123'] == {'impressoes': 300}


def test_facebook_sai_da_propria_pagina_sem_metricas_nem_windsor():
    """01/01/2027: o token lê `views` e curtidas no vídeo da Página, mesmo com os Insights recusados."""
    class ComViews(Http):
        def get(self, url, params=None, timeout=0):
            if url.endswith('/99/video_reels'):
                assert 'views' in params['fields'] and 'likes' in params['fields']
                base = {'created_time': '2026-12-20T15:00:00+0000'}
                return R({'data': [
                    {**base, 'id': 'v1', 'post_id': '123', 'description': 'Reel', 'views': 0,
                     'likes': {'summary': {'total_count': 0}}},
                    {**base, 'id': 'v2', 'post_id': '124', 'description': 'Longo\n\nCapítulos\n00:00', 'views': 72},
                    {**base, 'id': 'v3', 'post_id': '125', 'description': 'sem número'}]})
            return super().get(url, params, timeout)
    con = sqlite3.connect(':memory:')
    http = ComViews(recusa=tuple(cm.IG_METRICAS) + tuple(cm.FB_METRICAS))
    assert cm.coletar(con, CFG, http, AGORA)['facebook'] == {'posts': 2, 'via': 'meta'}
    assert _linhas(con) == {'99_123': {'views': 0, 'curtidas': 0}, '99_124': {'views': 72}}
