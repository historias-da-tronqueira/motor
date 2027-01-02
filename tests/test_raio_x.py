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


def test_comentarios_do_facebook_le_textos_e_mostra_recusa():
    from scripts import raio_x

    def graph(caminho, campos, token, **mais):
        if caminho == 'debug_token':
            return {'data': {'scopes': ['pages_read_engagement']}}
        if caminho == '1/posts':
            if 'after' in mais:
                return {'data': [{'id': '1_b', 'comments': {'summary': {'total_count': 0}}}]}
            return {'data': [{'id': '1_a', 'comments': {'summary': {'total_count': 1}}}],
                    'paging': {'next': 'x', 'cursors': {'after': 'z'}}}
        if caminho == '1_a/comments':
            return {'data': [{'id': '9', 'message': 'Axé'}]}
        if caminho == '1/video_reels':
            return {'data': [{'id': '7', 'comments': {'summary': {'total_count': 2}}}]}
        raise TimeoutError
    c = raio_x.comentarios_facebook({'META_PAGE_TOKEN': 't', 'META_PAGE_ID': '1'}, graph)
    por_id = {x['id']: x for x in c['itens']}
    assert c['permissoes'] == ['pages_read_engagement']
    assert c['listas'] == {'posts': 2, 'video_reels': 1, 'videos': {'lidos': 0, 'erro': 'TimeoutError'}}
    assert por_id['1_a']['comentarios'][0]['message'] == 'Axé' and 'comentarios' not in por_id['1_b']
    assert por_id['7']['comentarios'] == {'erro': 'TimeoutError'}


def test_coletaneas_mostram_horario_duracao_e_capa(tmp_path):
    a = tmp_path / 'm.json'
    a.write_text('[{"youtube_video_id": "v1"}]')
    pedido = {}

    def get(url, params, tk):
        pedido.update(params)
        return {'items': [{'id': 'v1', 'snippet': {'title': 'T', 'thumbnails': {'maxres': {}}}, 'contentDetails': {'duration': 'PT46M'},
                           'status': {'privacyStatus': 'private', 'publishAt': '2027-01-03T22:00:00Z', 'uploadStatus': 'processed'}}]}
    r = rx.coletaneas('tk', get, a)
    assert pedido['id'] == 'v1' and r[0]['publica_em'] == '2027-01-03T22:00:00Z' and r[0]['capa'] and r[0]['estado'] == 'processed'
