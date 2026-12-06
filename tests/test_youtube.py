import json

import pytest

from tronqueira import youtube


class Resp:
    def __init__(self, code, js=None, headers=None):
        self.status_code, self._js, self.headers = code, js or {}, headers or {}

    def json(self):
        return self._js

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class HttpFalso:
    def __init__(self):
        self.chamadas = []
        self.recebido = 0

    def post(self, url, **kw):
        self.chamadas.append(('POST', url, kw))
        if url.endswith('/videos'):
            return Resp(200, headers={'Location': 'https://sessao'})
        return Resp(200)

    def get(self, url, **kw):
        self.chamadas.append(('GET', url, kw))
        return Resp(200, {'items': [{'status': {'containsSyntheticMedia': self.sintetico}}]})

    sintetico = False

    def put(self, url, data, headers, **kw):
        if 'Content-Range' not in headers:          # videos.update
            self.chamadas.append(('UPDATE', json.loads(data)))
            self.sintetico = True
            return Resp(200, {'status': {'containsSyntheticMedia': True}})
        self.chamadas.append(('PUT', headers['Content-Range']))
        ini = int(headers['Content-Range'].split()[1].split('-')[0])
        total = int(headers['Content-Range'].split('/')[1])
        self.recebido = ini + len(data)
        if self.recebido >= total:
            return Resp(201, {'id': 'abc123'})
        return Resp(308, headers={'Range': f'bytes=0-{self.recebido - 1}'})


def test_corpo_declara_sintetico_e_nao_infantil():
    c = youtube.corpo_do_video({'titulo': 'T' * 120, 'descricao': 'd', 'tags': ['a']}, '2026-12-04T22:00:00Z')
    assert c['status']['containsSyntheticMedia'] is True and c['status']['selfDeclaredMadeForKids'] is False
    assert c['status']['privacyStatus'] == 'private' and c['status']['publishAt'] == '2026-12-04T22:00:00Z'
    assert len(c['snippet']['title']) == 100


def test_envio_retomavel_em_pedacos(tmp_path, monkeypatch):
    monkeypatch.setattr(youtube, 'PEDACO', 10)
    f = tmp_path / 'v.mp4'
    f.write_bytes(b'x' * 25)
    http = HttpFalso()
    assert youtube.enviar_video('tk', f, {'snippet': {}}, http) == 'abc123'
    assert [c[1] for c in http.chamadas if c[0] == 'PUT'] == ['bytes 0-9/25', 'bytes 10-19/25', 'bytes 20-24/25']


def test_publicar_recusa_com_a_trava_desligada(tmp_path, monkeypatch):
    monkeypatch.setattr(youtube, 'ENVIO_LIBERADO', False)
    with pytest.raises(RuntimeError, match='auditoria'):
        youtube.publicar_episodio(tmp_path)


def test_publicar_episodio_completo(tmp_path, monkeypatch):
    monkeypatch.setattr(youtube, 'ENVIO_LIBERADO', True)
    (tmp_path / 'metadados.json').write_text(json.dumps({'titulo': 'T', 'descricao': 'D', 'thumbnails': ['thumbnail_1.jpg'],
                                                         'legenda': 'legendas.srt'}))
    for n in ('video_1080p.mp4', 'thumbnail_1.jpg', 'legendas.srt'):
        (tmp_path / n).write_bytes(b'1')
    http = HttpFalso()
    r = youtube.publicar_episodio(tmp_path, tk='tk', http=http)
    assert r['video_id'] == 'abc123'
    urls = [c[1] for c in http.chamadas if c[0] == 'POST']
    assert any('thumbnails/set' in u for u in urls) and any(u.endswith('/captions') for u in urls)
    upd = [c[1] for c in http.chamadas if c[0] == 'UPDATE']
    assert r['sintetico'] is True and upd[0]['status']['containsSyntheticMedia'] is True
