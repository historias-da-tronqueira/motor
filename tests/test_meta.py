"""Publicação na Meta (Facebook e Instagram) com HTTP falso, e a agenda do workflow de hora em hora."""
import importlib.util
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tronqueira import meta

CFG = {'META_PAGE_TOKEN': 'tk', 'META_PAGE_ID': 'P', 'META_IG_ID': 'IG', 'META_APP_ID': 'APP'}


class Resp:
    def __init__(self, corpo, status=200):
        self.corpo, self.status_code, self.text = corpo, status, str(corpo)

    def json(self):
        return self.corpo


class Http:
    def __init__(self, respostas):
        self.respostas, self.chamadas = list(respostas), []

    def post(self, url, **kw):
        self.chamadas.append(('POST', url, kw))
        return self.respostas.pop(0)

    def get(self, url, **kw):
        self.chamadas.append(('GET', url, kw))
        return self.respostas.pop(0)


def test_reel_facebook_inicia_envia_bytes_e_publica(tmp_path):
    f = tmp_path / 'c.mp4'
    f.write_bytes(b'x' * 10)
    h = Http([Resp({'video_id': 'V1'}), Resp({'success': True}), Resp({'success': True})])
    assert meta.reel_facebook(f, 'texto', CFG, h) == 'V1'
    assert h.chamadas[0][1].endswith('/P/video_reels') and h.chamadas[0][2]['data']['upload_phase'] == 'start'
    up = h.chamadas[1]
    assert 'rupload.facebook.com/video-upload/' in up[1] and up[2]['headers']['file_size'] == '10'
    assert up[2]['headers']['Authorization'] == 'OAuth tk'
    fim = h.chamadas[2][2]['data']
    assert fim['upload_phase'] == 'finish' and fim['video_state'] == 'PUBLISHED' and fim['description'] == 'texto'


def test_reel_instagram_espera_processar_e_publica(tmp_path):
    f = tmp_path / 'c.mp4'
    f.write_bytes(b'abc')
    h = Http([Resp({'id': 'C1'}), Resp({'success': True}), Resp({'status_code': 'IN_PROGRESS'}),
              Resp({'status_code': 'FINISHED'}), Resp({'id': 'M1'})])
    assert meta.reel_instagram(f, 'legenda', CFG, h, espera=lambda s: None) == 'M1'
    assert h.chamadas[0][2]['data']['media_type'] == 'REELS' and 'ig-api-upload' in h.chamadas[1][1]
    assert h.chamadas[-1][2]['data']['creation_id'] == 'C1'


def test_erro_da_api_vira_excecao(tmp_path):
    f = tmp_path / 'c.mp4'
    f.write_bytes(b'abc')
    with pytest.raises(meta.ErroMeta):
        meta.reel_facebook(f, 't', CFG, Http([Resp({'error': {'message': 'token'}}, 400)]))


def _script():
    spec = importlib.util.spec_from_file_location('pr', Path(__file__).resolve().parents[1] / 'scripts' / 'publicar_redes.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_agenda_no_horario_de_brasilia_e_publica_uma_vez():
    pr = _script()
    itens = dict(pr.agenda({'episodio': 'EP-0001', 'data': '2026-11-20'}, 3))
    assert itens['fb_video'] == datetime(2026, 11, 20, 22, 0, tzinfo=timezone.utc)      # 19:00 em Brasília
    assert itens['ig_reel_1'] == datetime(2026, 11, 21, 15, 0, tzinfo=timezone.utc)     # 12:00 do dia seguinte
    assert itens['fb_reel_2'] == datetime(2026, 11, 22, 23, 30, tzinfo=timezone.utc)    # 20:30
    con = sqlite3.connect(':memory:')
    pr.preparar(con)
    lista = pr.agenda({'episodio': 'EP-0001', 'data': '2026-11-20'}, 3)
    agora = datetime(2026, 11, 20, 22, 10, tzinfo=timezone.utc)
    assert {i for i, _ in pr.vencidos(con, 'EP-0001', lista, agora)} == {'fb_video'}
    pr._registrar(con, 'EP-0001', 'fb_video', itens['fb_video'], 'ok', 'X')
    assert pr.vencidos(con, 'EP-0001', lista, agora) == []
    # 17 h depois do vídeo e 5 min depois do 1º corte: o corte sai; nada do passado volta
    agora = datetime(2026, 11, 21, 15, 5, tzinfo=timezone.utc)
    assert {i for i, _ in pr.vencidos(con, 'EP-0001', lista, agora)} == {'fb_reel_1', 'ig_reel_1'}
    # passou 6 h sem publicar: vira reprogramação, não rajada
    tarde = datetime(2026, 11, 21, 21, 30, tzinfo=timezone.utc)
    assert pr.vencidos(con, 'EP-0001', lista, tarde) == []
    st = dict(con.execute("SELECT item, status FROM publicacoes_redes").fetchall())
    assert st['fb_reel_1'] == 'reprogramacao_necessaria' and st['fb_video'] == 'ok'


def test_envio_interrompido_vira_resultado_incerto_e_nao_reenvia(monkeypatch, tmp_path):
    pr = _script()
    con = sqlite3.connect(':memory:')
    pr.preparar(con)
    entrada = {'episodio': 'EP-0001', 'data': '2026-11-20'}
    quando = dict(pr.agenda(entrada, 0))['fb_video']
    pr._registrar(con, 'EP-0001', 'fb_video', quando, 'enviando')       # a execução anterior caiu aqui
    (tmp_path / 'metadados.json').write_text('{"titulo": "T", "descricao": "D"}', encoding='utf-8')
    monkeypatch.setattr(pr, '_baixar', lambda ep, nomes, pasta: None)
    monkeypatch.setattr(pr.tempfile, 'mkdtemp', lambda: str(tmp_path))

    class Nunca:
        def __getattr__(self, n):
            raise AssertionError('não podia reenviar')

    feitos = pr.publicar(con, entrada, datetime(2026, 11, 20, 23, 0, tzinfo=timezone.utc), envio=Nunca())
    assert feitos == [('EP-0001', 'fb_video', 'resultado_incerto')]


def test_homologacao_instagram_para_no_container_pronto(tmp_path):
    arquivo = tmp_path / 'reel.mp4'
    arquivo.write_bytes(b'abc')
    http = Http([Resp({'id': 'C1'}), Resp({'success': True}), Resp({'status_code': 'FINISHED'})])
    assert meta.preparar_reel_instagram(arquivo, 'teste', CFG, http) == 'C1'
    assert all(not url.endswith('/media_publish') for _, url, _ in http.chamadas)


def test_homologacao_facebook_transfere_sem_finalizar(tmp_path):
    arquivo = tmp_path / 'reel.mp4'
    arquivo.write_bytes(b'abc')
    http = Http([Resp({'video_id': 'V1'}), Resp({'success': True})])
    assert meta.preparar_reel_facebook(arquivo, 'teste', CFG, http) == 'V1'
    assert len(http.chamadas) == 2


def test_longo_na_pagina_nao_exige_instagram(tmp_path, monkeypatch):
    """20/12: sem META_IG_ID no ambiente (publicar_longo.yml), o vídeo na Página tem de sair mesmo assim.
    21/12: envio em partes (start, transfer, finish) com o token de Página; o envio inteiro deu 413."""
    for k, v in {'META_PAGE_TOKEN': 'tk', 'META_PAGE_ID': 'P', 'META_APP_ID': 'APP'}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv('META_IG_ID', raising=False)
    f = tmp_path / 'v.mp4'
    f.write_bytes(b'abcdefghij')
    h = Http([Resp({'upload_session_id': 'S', 'video_id': 'VID', 'start_offset': '0', 'end_offset': '6'}),
              Resp({'start_offset': '6', 'end_offset': '10'}),
              Resp({'start_offset': '10', 'end_offset': '10'}),
              Resp({'success': True})])
    assert meta.video_facebook(f, 'T', 'D', http=h, agendar_em=4070988000) == 'VID'
    fases = [c[2]['data']['upload_phase'] for c in h.chamadas]
    assert fases == ['start', 'transfer', 'transfer', 'finish']
    assert all(c[1] == f'{meta.GRAPH_VIDEO}/P/videos' and c[2]['data']['access_token'] == 'tk' for c in h.chamadas)
    assert h.chamadas[0][2]['data']['file_size'] == '10'
    assert h.chamadas[1][2]['files']['video_file_chunk'][1] == b'abcdef'
    assert h.chamadas[2][2]['files']['video_file_chunk'][1] == b'ghij' and h.chamadas[2][2]['data']['start_offset'] == '6'
    fim = h.chamadas[3][2]['data']
    assert fim['published'] == 'false' and fim['scheduled_publish_time'] == '4070988000' and fim['title'] == 'T'


def test_publicar_longo_passa_os_secrets_da_pagina():
    wf = (Path(__file__).resolve().parents[1] / '.github' / 'workflows' / 'publicar_longo.yml').read_text()
    for k in ('META_PAGE_TOKEN', 'META_PAGE_ID', 'META_APP_ID', 'META_IG_ID'):
        assert f'{k}: ${{{{ secrets.{k} }}}}' in wf


def test_instagram_usa_o_link_quando_o_envio_dos_bytes_falha(tmp_path):
    """21/12/2026: o rupload recusou o primeiro Reel real (ProcessingFailedError)."""
    from tronqueira import meta as m
    arq = tmp_path / 'c.mp4'
    arq.write_bytes(b'x')

    class R:
        def __init__(self, corpo, codigo=200):
            self.corpo, self.status_code, self.text = corpo, codigo, ''

        def json(self):
            return self.corpo

    class Http:
        def __init__(self):
            self.posts = []

        def post(self, url, data=None, **k):
            self.posts.append((url, data))
            if 'rupload' in url:
                return R({'debug_info': {'type': 'ProcessingFailedError'}}, 400)
            return R({'id': f'c{len(self.posts)}'})

        def get(self, url, **k):
            return R({'status_code': 'FINISHED'})
    cfg = {'META_PAGE_TOKEN': 't', 'META_PAGE_ID': '1', 'META_IG_ID': '2', 'META_APP_ID': '3'}
    h = Http()
    m.reel_instagram(arq, 'legenda', cfg, h, espera=lambda s: None, link=lambda: 'https://exemplo/v.mp4')
    por_link = [d for u, d in h.posts if u.endswith('/media') and 'video_url' in d]
    assert por_link[0]['video_url'] == 'https://exemplo/v.mp4' and por_link[0]['is_ai_generated'] == 'true'
    assert sum(u.endswith('/media_publish') for u, _ in h.posts) == 1
    h = Http()
    try:
        m.reel_instagram(arq, 'legenda', cfg, h, espera=lambda s: None)
        raise AssertionError('sem link, o erro sobe')
    except m.ErroMeta:
        assert not any(u.endswith('/media_publish') for u, _ in h.posts)
