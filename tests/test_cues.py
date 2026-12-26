"""Folha de trilha opcional (HT-FLOW-EDIT-001): sem ela nada muda; com ela, na dúvida vence o silêncio."""
import hashlib
import json
import shutil
import subprocess
import wave
from array import array

import pytest

from tronqueira import cues, licencas, montagem, render

FF = pytest.mark.skipif(not shutil.which('ffmpeg'), reason='ffmpeg ausente')
ROT = {'titulo_de_trabalho': 'X', 'escaleta': {'atos': [{'ato': 1, 'trilha': 'misterio'}, {'ato': 2, 'trilha': 'suspense'}]},
       'blocos': [{'ordem': i, 'ato': 1 if i < 4 else 2, 'narracao': 'a'} for i in range(1, 7)]}
T = montagem.TRILHAS


def _resolver(folha, **k):
    return cues.resolver(ROT, folha, montagem.trilhas_por_ato(ROT), **k)


def _cenas(cues_=None):
    um = {b['ordem']: 'x' for b in ROT['blocos']}
    return montagem.cenas_do_roteiro(ROT, um, um, **({'cues': cues_} if cues_ is not None else {}))[0]


# ---------------- escolha ----------------

def test_sem_folha_o_roteiro_monta_as_cenas_de_sempre():
    atos = montagem.trilhas_por_ato(ROT)
    cenas = _cenas()
    assert [c['trilha'] for c in cenas] == [atos[1]] * 3 + [atos[2]] * 3 and not any('silencio' in c for c in cenas)
    com_chave = {**ROT, 'cues': [{'de': 1, 'ate': 6, 'intencao': 'silencio'}]}     # o roteiro não liga a folha sozinho
    um = {b['ordem']: 'x' for b in ROT['blocos']}
    assert montagem.cenas_do_roteiro(com_chave, um, um)[0] == cenas


def test_cena_fora_da_folha_segue_a_regra_do_ato():
    cenas = _cenas([{'de': 2, 'ate': 2, 'intencao': 'revelacao', 'motivo': 'a porta abre'}])
    atos = montagem.trilhas_por_ato(ROT)
    assert cenas[0]['trilha'] == cenas[2]['trilha'] == atos[1] and cenas[3]['trilha'] == atos[2]
    assert cenas[1]['trilha'].name.startswith('suspense_') and cenas[1]['silencio'] is False


@pytest.mark.parametrize('cue', [
    {'intencao': 'silencio'}, {'intencao': 'suspense', 'sensibilidade': 'sagrado', 'faixa': 'suspense_1'},
    {'intencao': 'melancolia', 'sensibilidade': 'sofrimento'}, {'intencao': 'suspense', 'sensibilidade': 'inventada'},
    {'intencao': 'terror'}, {}, {'intencao': ['x']}, {'intencao': 'suspense', 'faixa': 'nao_existe'},
    {'intencao': 'suspense', 'faixa': '../sons/efeito/porta'}, {'intencao': 'suspense', 'faixa': ['suspense_1']}])
def test_veto_e_cue_com_defeito_viram_silencio(cue):
    r = _resolver([{'de': 2, 'ate': 3, **cue}])
    assert [r['cenas'][o]['trilha'] for o in (2, 3)] == [None, None] and r['cenas'][2]['silencio'] and r['cenas'][3]['motivo']
    assert r['cenas'][1]['trilha'] is not None


def test_duas_cues_na_mesma_cena_viram_silencio_e_faixa_de_cenas_invalida_so_avisa():
    r = _resolver([{'de': 1, 'ate': 3, 'intencao': 'misterio'}, {'de': 3, 'ate': 4, 'intencao': 'suspense'}])
    assert r['cenas'][3]['trilha'] is None and r['cenas'][2]['trilha'] and r['cenas'][4]['trilha'] and r['avisos']
    for ruim in ([{'de': 5, 'ate': 2, 'intencao': 'silencio'}], [{'de': 9, 'ate': 9, 'intencao': 'silencio'}],
                 [{'de': 'a', 'ate': None}], ['texto'], 'texto', {'de': 1}, [{'de': True, 'ate': 2, 'intencao': 'suspense'}]):
        r = _resolver(ruim)
        assert r['avisos'] and all(c['trilha'] for c in r['cenas'].values()), ruim


# ---------------- direitos ----------------

def _candidata(tmp_path, monkeypatch, conteudo=b'audio', **k):
    (tmp_path / 'nova.mp3').write_bytes(b'audio')
    man = tmp_path / 'candidatas.json'
    man.write_text(json.dumps({'HT-X': {'arquivo': 'nova.mp3', 'sha256': hashlib.sha256(conteudo).hexdigest(),
                                        'intencoes': ['transicao'], **k}}), encoding='utf-8')
    monkeypatch.setattr(cues, 'CANDIDATAS', man)
    return [{'de': 1, 'ate': 1, 'intencao': 'transicao', 'faixa': 'HT-X'}]


def test_faixa_candidata_nunca_toca_em_producao(tmp_path, monkeypatch):
    folha = _candidata(tmp_path, monkeypatch, direitos='homologado', revisao='aprovada')     # nem com o manifesto adulterado
    r = _resolver(folha, pasta_candidatas=tmp_path)
    assert r['cenas'][1]['trilha'] is None and 'candidata' in r['cenas'][1]['motivo']
    assert _resolver(folha, modo='teste', pasta_candidatas=tmp_path)['cenas'][1]['trilha'] == tmp_path / 'nova.mp3'
    fora = [{**folha[0], 'intencao': 'melancolia'}]
    assert _resolver(fora, modo='teste', pasta_candidatas=tmp_path)['cenas'][1]['trilha'] is None


def test_candidata_trocada_ou_ausente_vira_silencio(tmp_path, monkeypatch):
    folha = _candidata(tmp_path, monkeypatch, conteudo=b'outro')
    assert 'sha256' in _resolver(folha, modo='teste', pasta_candidatas=tmp_path)['cenas'][1]['motivo']
    assert _resolver(folha, modo='teste', pasta_candidatas=tmp_path / 'x')['cenas'][1]['trilha'] is None


def test_faixa_aprovada_com_hash_diferente_do_registro_vira_silencio(tmp_path, monkeypatch):
    reg = json.loads(licencas.REGISTRO.read_text(encoding='utf-8'))
    reg['assets/trilhas/suspense_1.mp3']['sha256'] = '0' * 64
    arq = tmp_path / 'r.json'
    arq.write_text(json.dumps(reg), encoding='utf-8')
    monkeypatch.setattr(licencas, 'REGISTRO', arq)
    r = _resolver([{'de': 1, 'ate': 1, 'intencao': 'suspense', 'faixa': 'suspense_1'}])
    assert r['cenas'][1]['trilha'] is None


def test_candidata_copiada_para_a_biblioteca_quebra_a_conferencia_de_licencas(tmp_path, monkeypatch):
    reg = json.loads(licencas.REGISTRO.read_text(encoding='utf-8'))
    man = tmp_path / 'c.json'
    man.write_text(json.dumps({'HT-X': {'sha256': reg['assets/trilhas/misterio_1.mp3']['sha256']}}), encoding='utf-8')
    monkeypatch.setattr(licencas, 'CANDIDATAS', man)
    assert any('misterio_1' in e and 'candidata' in e for e in licencas.verificar(reg))


# ---------------- áudio ----------------

def _faixa(tmp_path, cenas, duracoes):
    t, itens = 0.0, []
    for d in duracoes:
        itens.append({'inicio': t, 'fim': t + d, 'duracao_s': d})
        t += d
    tmp = tmp_path / f'w{len(list(tmp_path.iterdir()))}'
    tmp.mkdir()
    ok = render._faixa_de_trilha(cenas, {'cenas': itens, 'total_s': t}, tmp / 't.wav', tmp)
    if not ok:
        return None
    with wave.open(str(tmp / 't.wav')) as w:
        assert w.getnframes() == pytest.approx(t * 48000, abs=2)
        return array('h', w.readframes(w.getnframes()))


def _pico(x, de, ate):
    return max(map(abs, x[int(de * 48000) * 2:int(ate * 48000) * 2]))


A, B = {'trilha': T / 'misterio_1.mp3', 'silencio': False}, {'trilha': T / 'suspense_1.mp3', 'silencio': False}
S = {'trilha': None, 'silencio': True}


@FF
def test_silencio_e_zero_do_primeiro_ao_ultimo_instante(tmp_path):
    x = _faixa(tmp_path, [A, S, B], [8, 6, 8])
    assert _pico(x, 8, 14) == 0
    assert _pico(x, 3, 5) > 50 and _pico(x, 16, 18) > 50
    assert _pico(x, 7.9, 8) < _pico(x, 3, 5) / 5             # sai em fade antes do silêncio, sem corte


@FF
def test_troca_de_musica_soa_como_a_regra_atual(tmp_path):
    legado = [{'trilha': c['trilha']} for c in (A, A, B)]
    a, b = _faixa(tmp_path, legado, [5, 4, 8]), _faixa(tmp_path, [A, A, B], [5, 4, 8])
    assert max(abs(p - q) for p, q in zip(a, b)) <= 3 and _pico(b, 4, 8) > 50


@FF
def test_a_mesma_folha_da_sempre_o_mesmo_audio(tmp_path):
    # 26/12/2026: numa chamada só, o ffmpeg do servidor errava 1 em cada 4 vezes depois do fim da primeira música
    assert len({_faixa(tmp_path, [A, B], [9, 8]).tobytes() for _ in range(6)}) == 1


@FF
def test_cena_curta_entre_silencios_nao_vaza_e_tudo_em_silencio_dispensa_trilha(tmp_path):
    x = _faixa(tmp_path, [S, A, S, A, B, S], [4, 1, 4, 4, 1, 4])
    assert [_pico(x, *j) for j in ((0, 4), (5, 9), (14, 18))] == [0, 0, 0] and _pico(x, 4, 5) > 0
    assert _faixa(tmp_path, [S, S], [3, 3]) is None
