"""Coletânea com as cenas: ordem, cartões, capítulos e a escolha da montagem no envio. Nada sai da máquina."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / 'scripts'))


def _mod(nome):
    spec = importlib.util.spec_from_file_location(nome, RAIZ / 'scripts' / f'{nome}.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_cartao_entra_entre_as_historias_e_o_capitulo_comeca_nele(monkeypatch, tmp_path):
    c, ordem = _mod('coletanea'), []
    monkeypatch.setattr(c, 'baixar', lambda ep, nomes, d: ordem.append((ep, tuple(nomes))) or tmp_path)
    monkeypatch.setattr(c, 'cartao', lambda im, n, nome, sub, dest, tmp: ordem.append(('cartão', n, nome)) or 5.0)
    monkeypatch.setattr(c, 'historia', lambda v, fim, dest, primeira: ordem.append(('história', fim, primeira)) or 100.0)
    monkeypatch.setattr(c, '_run', lambda args, **k: '')
    h = [{'episodio': 'EP-0001', 'nome': 'A', 'sub': 'a', 'fim': 99.0}, {'episodio': 'EP-0002', 'nome': 'B', 'sub': 'b', 'fim': 80.0}]
    r = c.montar(h, tmp_path / 's', tmp_path)
    assert ordem == [('EP-0001', ('video_1080p.mp4',)), ('história', 99.0, True),
                     ('EP-0002', ('video_1080p.mp4', 'thumbs__b91.png')), ('cartão', 2, 'B'), ('história', None, False)]
    assert r['duracao_s'] == 205.0
    assert (tmp_path / 's' / 'capitulos.txt').read_text(encoding='utf-8') == '0:00:00 A: a\n0:01:40 B: b\n'
    with pytest.raises(ValueError):
        c.montar([{**h[0], 'fim': None}, h[1]], tmp_path / 's', tmp_path)


def test_envio_escolhe_a_montagem_pelo_campo_historias(tmp_path):
    p, usados = _mod('publicar_maratona'), []
    for ma, extra in (('MA-0008', {}), ('MA-0009', {'historias': [{'episodio': 'EP-0001'}]})):
        (tmp_path / ma).mkdir()
        (tmp_path / ma / 'metadados.json').write_text(json.dumps({'titulo': ma, 'descricao': '{capitulos}', 'episodios': ['EP-0001'], **extra}))
        (tmp_path / ma / 'thumbnail_1.jpg').write_bytes(b'x')

    class YT:
        token_do_canal = staticmethod(lambda: 'tk')
        corpo_do_video = staticmethod(lambda meta, q: {})
        enviar_video = staticmethod(lambda *a: 'v')
        enviar_miniatura = staticmethod(lambda *a: None)

    def faz(nome):
        return lambda itens, saida, baixados: usados.append(nome) or (saida / 'capitulos.txt').write_text('0:00:00 A')
    for ma in ('MA-0008', 'MA-0009'):
        p.publicar(ma, '2027-01-03T22:00:00Z', tmp_path / 'r.json', YT, faz('escura'), lambda tk, t: None, tmp_path, faz('cenas'))
    assert usados == ['escura', 'cenas']


def test_coletaneas_do_repositorio_estao_completas():
    for p in (RAIZ / 'data' / 'maratonas').glob('MA-*/metadados.json'):
        m = json.loads(p.read_text(encoding='utf-8'))
        if not m.get('historias'):
            continue
        assert len(m['titulo']) <= 100 and len(m['descricao']) < 4500 and '{capitulos}' in m['descricao']
        assert (p.parent / 'thumbnail_1.jpg').stat().st_size < 2_000_000
        assert [h['episodio'] for h in m['historias']] == m['episodios'] and all(h['fim'] > 200 for h in m['historias'])


def test_coletanea_das_19h_ocupa_o_dia_do_episodio(tmp_path):
    ld, a = _mod('longo_diario'), tmp_path / 'm.json'
    a.write_text(json.dumps([{'id': 'MA-0001', 'publicar_em': '2026-12-26T00:00:00Z'},
                             {'id': 'MA-0002', 'publicar_em': '2027-01-03T22:00:00Z'}]))
    assert ld.datas_ocupadas(ld.coletaneas(a)) == {'2027-01-03'} and ld.coletaneas(tmp_path / 'x') == []
