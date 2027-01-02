import io
import sys
import urllib.error
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import raio_x as rx  # noqa: E402


def test_consultas_cobrem_periodos_sem_sobreposicao():
    c = rx.consultas(date(2027, 1, 1), ['abc'])
    p = [(c[k]['startDate'], c[k]['endDate']) for k in c if k.startswith('origem_shorts_')]
    assert p == [('2026-11-27', '2026-12-15'), ('2026-12-16', '2026-12-24'), ('2026-12-25', '2027-01-01')]
    assert c['abc_origem']['filters'] == 'video==abc' and all(x['ids'] == 'channel==MINE' for x in c.values())


def test_consulta_recusada_vira_erro_e_nao_zero():
    def get(url, p, tk):
        if p['dimensions'] == 'country':
            raise urllib.error.HTTPError('https://x?access_token=SEGREDO', 400, 'x', {}, io.BytesIO(b'{"error":{"message":"nao da"}}'))
        return {'rows': [[1]]}
    r = rx.ler('tk', {'a': {'dimensions': 'day'}, 'b': {'dimensions': 'country'}}, get)
    assert r == {'a': [[1]], 'b': {'erro': 'HTTP 400 nao da'}}


def test_meta_sem_credencial_e_com_falha_parcial():
    assert 'erro' in rx.meta({})

    def graph(caminho, campos, token, **mais):
        if 'video' in caminho:
            raise TimeoutError
        return {'data': [1]} if '/' in caminho else {'followers_count': 9}
    r = rx.meta({'META_PAGE_TOKEN': 't', 'META_PAGE_ID': 'p', 'META_IG_ID': 'i'}, graph)
    assert r['pagina'] == {'followers_count': 9} and r['ig_midias'] == [1] and r['fb_videos'] == {'erro': 'TimeoutError'}


def test_origem_do_facebook_diz_o_aplicativo():
    def graph(caminho, campos, token, **mais):
        if caminho == 'v1':
            return {'post_id': '9', 'published': True, 'privacy': {'value': 'EVERYONE'}}
        assert caminho == 'p_9'
        return {'application': {'name': 'Tronqueira Publicador'}, 'is_published': True}
    r = rx.origem_facebook({'pagina': {'id': 'p'}, 'fb_reels': [{'id': 'v1', 'created_time': '2027-01-01T00:00', 'views': 0}]}, 't', graph)
    assert r[0]['aplicativo'] == 'Tronqueira Publicador' and r[0]['privacidade'] == 'EVERYONE'
