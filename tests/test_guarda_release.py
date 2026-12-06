"""Guarda em release: só 404 é "não existe"; troca de arquivo sem apagar a versão anterior antes (auditoria S17-14/15)."""
import json
import subprocess
from types import SimpleNamespace

import pytest

from tronqueira import guarda


def _r(code=0, out=b'', err=b''):
    return SimpleNamespace(returncode=code, stdout=out, stderr=err)


def test_release_404_e_none_e_outro_erro_para(monkeypatch):
    g = guarda.GuardaRelease('EP-9999', repo='x/y')
    monkeypatch.setattr(subprocess, 'run', lambda *a, **k: _r(1, err=b'gh: Not Found (HTTP 404)'))
    assert g._release() is None
    monkeypatch.setattr(subprocess, 'run', lambda *a, **k: _r(1, err=b'error connecting to api.github.com'))
    monkeypatch.setattr('time.sleep', lambda s: None)
    with pytest.raises(RuntimeError, match='não é 404'):
        g._release()


def test_guardar_sobe_temporario_antes_de_apagar_o_antigo(tmp_path, monkeypatch):
    (tmp_path / 'voz').mkdir()
    (tmp_path / 'voz' / 'ato1.wav').write_bytes(b'12345')
    chamadas = []
    rel = {'id': 7, 'assets': [{'name': 'voz__ato1.wav', 'id': 11}]}

    def api(self, *args, **k):
        chamadas.append(args)
        if args[0].startswith('repos/') and args[0].endswith('tags/midia-EP-9999'):
            return _r(0, json.dumps(rel).encode())
        if 'POST' in args:
            return _r(0, json.dumps({'id': 99, 'size': 5}).encode())
        return _r(0, b'{}')
    monkeypatch.setattr(guarda.GuardaRelease, '_api', api)
    guarda.GuardaRelease('EP-9999', repo='x/y').guardar(tmp_path, ['voz/ato1.wav'])
    ordem = [a[1] if a[0] == '-X' else 'GET' for a in chamadas]
    assert ordem == ['GET', 'POST', 'DELETE', 'PATCH']
    assert 'name=voz__ato1.wav.enviando' in chamadas[1][-3]
    assert chamadas[2][-1].endswith('/assets/11') and chamadas[3][-1] == 'name=voz__ato1.wav'


def test_guardar_tamanho_errado_mantem_o_antigo(tmp_path, monkeypatch):
    (tmp_path / 'a.png').write_bytes(b'123')
    chamadas = []

    def api(self, *args, **k):
        chamadas.append(args)
        if 'POST' in args:
            return _r(0, json.dumps({'id': 99, 'size': 1}).encode())
        return _r(0, json.dumps({'id': 7, 'assets': [{'name': 'a.png', 'id': 11}]}).encode())
    monkeypatch.setattr(guarda.GuardaRelease, '_api', api)
    with pytest.raises(RuntimeError, match='versão anterior foi mantida'):
        guarda.GuardaRelease('EP-9999', repo='x/y').guardar(tmp_path, ['a.png'])
    assert not any('DELETE' in a for a in chamadas)


def test_baixar_ignora_sobra_de_troca(tmp_path, monkeypatch):
    rel = {'assets': [{'name': 'a.png', 'id': 1}, {'name': 'b.png.enviando', 'id': 2}]}
    monkeypatch.setattr(guarda.GuardaRelease, '_release', lambda self: rel)
    monkeypatch.setattr(guarda.GuardaRelease, '_api', lambda self, *a, saida=None, **k: saida.write_bytes(b'x'))
    assert guarda.GuardaRelease('EP-9999', repo='x/y').baixar(tmp_path) == ['a.png']
