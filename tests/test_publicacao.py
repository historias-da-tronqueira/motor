import json
from datetime import datetime

from tronqueira import publicacao


def test_pacote_tem_os_campos_do_studio(tmp_path):
    (tmp_path / 'metadados.json').write_text(json.dumps({
        'titulo': 'Xangô e o raio que voltou', 'titulos_alternativos': ['O rei que virou trovão', 'B'],
        'descricao': 'Gancho.\n\nCapítulos\n0:00 Início\n', 'tags': ['xangô', 'orixá'],
        'thumbnails': ['thumbnail_1.jpg', 'thumbnail_2.jpg', 'thumbnail_3.jpg']}), encoding='utf-8')
    (tmp_path / 'cortes').mkdir()
    (tmp_path / 'cortes' / 'cortes.json').write_text(json.dumps([
        {'ok': True, 'arquivo': 'corte_1.mp4', 'titulo': 'O raio cobrou'}, {'ok': False, 'arquivo': 'corte_2.mp4'}]))
    md = publicacao.pacote(tmp_path, datetime(2026, 12, 4)).read_text(encoding='utf-8')
    assert 'Xangô e o raio que voltou' in md and '04/12/2026 19:00' in md
    assert 'Conteúdo alterado ou sintético: **Sim**' in md and 'legendas.srt' in md
    assert '`thumbnail_2.jpg` + "O rei que virou trovão"' in md
    assert 'corte_1.mp4' in md and 'corte_2.mp4' not in md and '05/12/2026 12:00' in md


def test_pacote_sem_data(tmp_path):
    (tmp_path / 'metadados.json').write_text(json.dumps({'titulo': 'T', 'descricao': 'D', 'tags': [], 'thumbnails': ['thumbnail_1.jpg']}))
    md = publicacao.pacote(tmp_path).read_text(encoding='utf-8')
    assert '[data a definir]' in md


def test_token_do_canal_recusa_outra_conta(monkeypatch):
    import pytest
    from tronqueira import youtube
    monkeypatch.setattr(youtube, 'token', lambda: 'tk')
    assert youtube.token_do_canal(lambda u, p, tk: {'items': [{'id': youtube.CANAL_ID}]}) == 'tk'
    for resposta in ({'items': [{'id': 'UCoutro'}]}, {'items': []}, {}):
        with pytest.raises(youtube.CanalErrado):
            youtube.token_do_canal(lambda u, p, tk, r=resposta: r)
