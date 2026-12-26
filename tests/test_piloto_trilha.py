"""Piloto da trilha: plano coerente, sorteio às cegas e apuração que não inventa nota."""
import json
import re
import sys

from tronqueira.montagem import RAIZ

sys.path.insert(0, str(RAIZ / 'scripts'))
import piloto_trilha as P  # noqa: E402

PLANO = json.loads(P.PLANO.read_text(encoding='utf-8'))


def _resposta(chave, r, notas=lambda v: 9, preferida='A', veto=None, nivel='20'):
    cenas = {}
    for c in PLANO['cenas']:
        o = chave[r][c['id']]
        cenas[c['id']] = {str(i + 1): {'notas': {k: notas(v) for k in P.PESOS}, 'veto': [veto] if veto and v == 'A' and c['id'] == 'C01' else []}
                          for i, v in enumerate(o)} | {'preferida': preferida if preferida == 'empate' else str(o.index(preferida) + 1)}
    for c in PLANO['cenas_de_nivel']:
        o = chave[r][c['id']]
        cenas[c['id']] = {'preferida': str(o.index(nivel) + 1), str(o.index('14') + 1): {'notas': {}, 'veto': ['cobre a voz']}}
    return {'revisor': r, 'cenas': cenas}


def test_plano_cumpre_o_contrato_do_piloto():
    cs = PLANO['cenas']
    assert len(cs) == len({c['id'] for c in cs}) == 12 and len({c['emocao'] for c in cs}) >= 3
    assert {c['intensidade'] for c in cs} == {'alta', 'baixa'} and sum(c['sensivel'] for c in cs) >= 3
    for c in cs:      # toda cena avaliada está num trecho da folha: fora dela A e B seriam o mesmo som
        assert any(t['de'] <= c['foco'] <= t['ate'] for t in PLANO['folhas'][c['episodio']]), c['id']
    assert abs(sum(P.PESOS.values()) - 1) < 1e-9


def test_so_adota_com_dois_revisores_nota_e_sem_veto():
    chave = {r: P.sortear(PLANO) for r in ('R1', 'R2')}
    um, dois = _resposta(chave, 'R1'), _resposta(chave, 'R2')
    assert P.apurar(PLANO, chave, [um])['decisao'] == 'PENDENTE' == P.apurar_nivel(PLANO, chave, [um])['nivel']
    assert P.apurar(PLANO, chave, [um, um])['decisao'] == 'PENDENTE'                    # o mesmo revisor não vale por dois
    r = P.apurar(PLANO, chave, [um, dois])
    assert r['decisao'] == 'ADOTAR' and r['mediana_A_menos_A0'] == 0 and r['acordo_na_preferida'] == 1
    assert P.apurar(PLANO, chave, [um, _resposta(chave, 'R2', veto='desrespeita a cena')])['decisao'] == 'MANTER A REGRA ATUAL'
    assert P.apurar(PLANO, chave, [um, _resposta(chave, 'R2', preferida='B')])['decisao'] == 'MANTER A REGRA ATUAL'
    assert P.apurar(PLANO, chave, [_resposta(chave, r, notas=lambda v: 7) for r in chave])['decisao'] == 'MANTER A REGRA ATUAL'
    del dois['cenas']['C07']['1']['notas']['clareza']
    assert P.apurar(PLANO, chave, [um, dois]) == {'decisao': 'PENDENTE', 'faltam': ['C07']}


def test_nivel_que_cobre_a_voz_nao_ganha():
    chave = {r: P.sortear(PLANO) for r in ('R1', 'R2')}
    assert P.apurar_nivel(PLANO, chave, [_resposta(chave, r) for r in chave])['nivel'] == '20'
    assert P.apurar_nivel(PLANO, chave, [_resposta(chave, r, nivel='14') for r in chave])['nivel'] != '14'


def test_pagina_do_revisor_nao_entrega_qual_versao_e_qual(tmp_path):
    (tmp_path / 'clipes').mkdir()
    ordem = P.sortear(PLANO)
    for c in PLANO['cenas'] + PLANO['cenas_de_nivel']:
        for n in [f"{c['id']}.mp4"] + [f"{c['id']}_{v}.m4a" for v in ordem[c['id']]]:
            (tmp_path / 'clipes' / n).write_bytes(b'x')
    P.pagina(PLANO, ordem, 'R1', tmp_path)
    html = next(tmp_path.glob('*.html')).read_text(encoding='utf-8')
    assert '__' not in re.sub(r'"[A-Za-z0-9+/=]*"', '', html) and not re.search(r'A0|misterio_|suspense_|melancolia_|EP-00|\bLU\b', html)
