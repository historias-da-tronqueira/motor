"""Troca do corte pela versão com abertura animada: só o aprovado, só antes de ir ao YouTube e sem perder o original."""
import importlib.util
import json
from pathlib import Path

import pytest

from tronqueira import abertura, db
from tronqueira.guarda import GuardaLocal

RAIZ = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('aplicar_aberturas', RAIZ / 'scripts' / 'aplicar_aberturas.py')
ap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ap)


def _reg(n=1, **mais):
    return {'episodio': 'EP-0001', 'n': n, 'estado': 'aprovado', 'sha256': 'x' * 64, 'centro_x': 0.6, 'modelo': 'veo',
            'parecer': {c: True for c in abertura.CRITERIOS}, **mais}


def test_nao_troca_o_que_ja_esta_no_youtube_nem_o_sem_parecer():
    regs = [_reg(1), _reg(2), _reg(3, parecer={}), _reg(4, titulo='Um título'), _reg(5, estado='fila')]
    fazer, pulados = ap.pendentes(regs, {'tronqueira-ep-0001-c2', 'Um título #shorts'})
    assert [r['n'] for r in fazer] == [1] and [p['n'] for p in pulados] == [2, 3, 4]


def test_registro_mais_novo_recusado_vence_o_aprovado_antigo():
    fazer, pulados = ap.pendentes([_reg(1), _reg(1, estado='recusado')], set())
    assert not fazer and 'recusado' in pulados[0]['motivo']


def test_centro_vem_do_que_ja_foi_pago():
    con = db.conectar(':memory:')
    con.execute("INSERT INTO operations (op_id, provider, status, estimate_cents, result_ref, created_at, updated_at) "
                "VALUES ('EP-0001:assunto:B01', 'g', 'ok', 1, '{\"x\": 0.7, \"y\": 0.3}', 'a', 'a')")
    cenas = [{'scene_id': 'B01'}, {'scene_id': 'B02'}]
    ap.centros_pagos(con, 'EP-0001', cenas)
    assert cenas == [{'scene_id': 'B01', 'centro_x': 0.7, 'centro_y': 0.3}, {'scene_id': 'B02'}]


@pytest.fixture
def episodio(tmp_path, monkeypatch):
    g = GuardaLocal('EP-0001', tmp_path / 'guarda')
    o = tmp_path / 'origem'
    (o / 'cortes').mkdir(parents=True)
    (o / 'cortes' / 'corte_1.mp4').write_bytes(b'original')
    (o / 'cortes' / 'cortes.json').write_text(json.dumps([{'ok': True, 'arquivo': 'corte_1.mp4', 'titulo': 'T', 'capa': ['A'],
                                                           'blocos': [1, 1], 'revisao': {'nota': 5}}]))
    (o / 'roteiro.json').write_text(json.dumps({'blocos': [{'ordem': 1, 'narracao': 'x'}]}))
    (o / 'video_1080p.timeline.json').write_text(json.dumps({'cenas': []}))
    g.guardar(o, ['cortes/corte_1.mp4', 'cortes/cortes.json', 'roteiro.json', 'video_1080p.timeline.json'])
    monkeypatch.setattr(ap.midia, 'gerar_voz_ato', lambda *a, **k: {})
    monkeypatch.setattr(ap.montagem, 'cenas_do_roteiro', lambda *a: ([{'scene_id': 'B01'}], None))

    def clipe(ep, n, destino):
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(b'clipe')
        return destino
    sha = abertura.hashlib.sha256(b'clipe').hexdigest()
    return g, clipe, sha, tmp_path


def _montar(usada=True, ok=True):
    def m(cenas, tl, longo, idx, destino):
        Path(destino).write_bytes(b'animado')
        return {'ok': ok, 'erros': [] if ok else ['duração'], 'lufs': -14.0, 'legenda_palavras': 9, 'duracao_s': 70.0,
                'arquivo': 'corte_1.mp4', 'abertura': {'usada': usada, 'segundos': 8.1, 'motivo': 'parado'}}
    return m


def test_troca_guarda_o_original_e_nao_repete(episodio, monkeypatch):
    g, clipe, sha, tmp = episodio
    monkeypatch.setattr(ap.cortes, 'montar', _montar())
    con = db.conectar(':memory:')
    r = ap.aplicar(con, 'EP-0001', [_reg(sha256=sha)], tmp / 'a', g, clipe)
    assert r[0]['ok'] and (g.dir / 'cortes__corte_1.mp4').read_bytes() == b'animado'
    assert (g.dir / 'cortes__v1__corte_1.mp4').read_bytes() == b'original'
    c = json.loads((g.dir / 'cortes__cortes.json').read_text())[0]
    assert c['abertura']['sha256'] == sha and c['revisao'] == {'nota': 5} and c['titulo'] == 'T'
    assert ap.aplicar(con, 'EP-0001', [_reg(sha256=sha)], tmp / 'b', g, clipe)[0]['motivo'] == 'já aplicada'


@pytest.mark.parametrize('montar,sha_ok', [(_montar(usada=False), True), (_montar(ok=False), True), (_montar(), False)])
def test_com_qualquer_defeito_o_release_fica_como_estava(episodio, monkeypatch, montar, sha_ok):
    g, clipe, sha, tmp = episodio
    monkeypatch.setattr(ap.cortes, 'montar', montar)
    r = ap.aplicar(db.conectar(':memory:'), 'EP-0001', [_reg(sha256=sha if sha_ok else '0' * 64)], tmp / 'a', g, clipe)
    assert not r[0].get('ok') and r[0]['motivo']
    assert (g.dir / 'cortes__corte_1.mp4').read_bytes() == b'original' and not (g.dir / 'cortes__v1__corte_1.mp4').exists()
